"""Opt-in WhatsApp Business Calling signalling probe; NOT a connected media bridge.

Run independently with uvicorn wa_calling:app. It validates official Meta webhook
requests and prepares inbound call action bodies offline. No Graph requests,
media capture/injection, auto-answer, outbound calling, recording or persistence.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
import re
import time
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

MAX_BODY = 512 * 1024
MAX_SDP = 32 * 1024
MAX_EVENTS = 1000
MAX_REPLAY = 4096
REPLAY_TTL = 300.0
ID = re.compile(r"[0-9]{1,32}\Z")
CALL_ID = re.compile(r"wacid\.[A-Za-z0-9._+/=-]{1,500}\Z")
SIG = re.compile(r"sha256=[0-9a-f]{64}\Z")
STATUS = {"RINGING", "ACCEPTED", "REJECTED"}
DIRECTION = {"USER_INITIATED", "BUSINESS_INITIATED"}


class InvalidWebhook(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    app_secret: str = field(default="", repr=False)
    verify_token: str = field(default="", repr=False)
    account_id: str = ""
    phone_number_id: str = ""

    def __post_init__(self):
        if self.enabled and (
            len(self.app_secret) < 16 or len(self.verify_token) < 16
            or self.app_secret == self.verify_token
            or not ID.fullmatch(self.account_id)
            or not ID.fullmatch(self.phone_number_id)
        ):
            raise ValueError("WA_CALLING probe needs distinct secrets and exact IDs")

    @classmethod
    def from_env(cls):
        enabled = os.getenv("WA_CALLING_PROBE") == "1"
        if not enabled:
            return cls()
        return cls(
            True, os.getenv("WA_APP_SECRET", ""), os.getenv("WA_VERIFY_TOKEN", ""),
            os.getenv("WA_ACCOUNT_ID", ""), os.getenv("WA_PHONE_NUMBER_ID", ""),
        )


@dataclass(frozen=True)
class CallEvent:
    call_id: str
    event: str
    direction: str
    timestamp: int
    sdp_type: str = ""
    sdp: str = field(default="", repr=False)  # Sensitive, transient; do not log or persist.


def verify_signature(body: bytes, signature: str, secret: str) -> bool:
    if not secret or not SIG.fullmatch(signature):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def _dict(value):
    if not isinstance(value, dict):
        raise InvalidWebhook("Invalid object")
    return value


def _list(value):
    if not isinstance(value, list) or len(value) > MAX_EVENTS:
        raise InvalidWebhook("Invalid event list")
    return value


def _unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise InvalidWebhook("Duplicate field")
        obj[key] = value
    return obj


def _invalid_constant(_):
    raise InvalidWebhook("Invalid number")


def _match(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def checked_sdp(value, expected_type: str) -> str:
    """Bounded WebRTC audio SDP structural gate, not RFC-complete SDP negotiation."""
    obj = _dict(value)
    if obj.get("sdp_type") != expected_type:
        raise InvalidWebhook("Unexpected SDP type")
    sdp = obj.get("sdp")
    if not isinstance(sdp, str) or len(sdp.encode("utf-8", errors="replace")) > MAX_SDP:
        raise InvalidWebhook("Invalid SDP size")
    normalized = sdp.replace("\r\n", "\n")
    if any(ord(c) < 32 and c != "\n" for c in normalized) or any(ord(c) > 126 for c in normalized):
        raise InvalidWebhook("Invalid SDP characters")
    lines = normalized.splitlines()
    if not lines or lines[0] != "v=0" or not all(re.match(r"^[a-z]=", line) for line in lines):
        raise InvalidWebhook("Invalid SDP structure")
    if not all(any(line.startswith(prefix) for line in lines) for prefix in ("o=", "s=", "t=")):
        raise InvalidWebhook("Incomplete SDP")
    media = [line for line in lines if line.startswith("m=")]
    if len(media) != 1:
        raise InvalidWebhook("Only one audio stream supported by probe")
    parts = media[0].split()
    if len(parts) < 4 or parts[0] != "m=audio" or parts[1] == "0" or parts[2] != "UDP/TLS/RTP/SAVPF":
        raise InvalidWebhook("Unsupported audio media")
    if not re.fullmatch(r"[0-9]{1,5}", parts[1]) or not 1 <= int(parts[1]) <= 65535:
        raise InvalidWebhook("Invalid media port")
    setup = ("active", "passive", "actpass") if expected_type == "offer" else ("active", "passive")
    if not (any(re.fullmatch(r"a=ice-ufrag:[A-Za-z0-9+/]{4,256}", x) for x in lines)
            and any(re.fullmatch(r"a=ice-pwd:[A-Za-z0-9+/]{22,256}", x) for x in lines)
            and any(re.fullmatch(r"a=fingerprint:sha-256 [0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){31}", x) for x in lines)
            and any(x == "a=setup:" + role for x in lines for role in setup)
            and "a=rtcp-mux" in lines and "a=sendrecv" in lines):
        raise InvalidWebhook("Missing WebRTC security negotiation")
    # Supports the Opus default and static G.711 payloads in Meta's docs.
    if not ({"0", "8"}.intersection(parts[3:]) or any(
        line.lower().startswith("a=rtpmap:") and (
            " opus/48000" in line.lower() or " pcma/8000" in line.lower() or " pcmu/8000" in line.lower()
        ) and line.split(":", 1)[1].split()[0] in parts[3:]
        for line in lines
    )):
        raise InvalidWebhook("No supported audio codec")
    return sdp  # Preserve exact SDP; never negotiate or dial candidates here.


def _timestamp(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,12}", value):
        raise InvalidWebhook("Invalid event timestamp")
    return int(value)


def _call_event(raw) -> CallEvent | None:
    c = _dict(raw)
    event = c.get("event")
    if event not in ("connect", "terminate"):
        return None  # Unknown official additions are ignored, not sent for processing.
    cid = c.get("id")
    if not _match(CALL_ID, cid):
        raise InvalidWebhook("Invalid call ID")
    timestamp = _timestamp(c.get("timestamp"))
    direction = c.get("direction")
    if event == "connect":
        session = _dict(c.get("session"))
        kind = session.get("sdp_type")
        expected_direction = {"offer": "USER_INITIATED", "answer": "BUSINESS_INITIATED"}.get(kind) if isinstance(kind, str) else None
        if not expected_direction or (direction is not None and direction != expected_direction):
            raise InvalidWebhook("Unexpected connect direction")
        return CallEvent(cid, event, expected_direction, timestamp, kind, checked_sdp(session, kind))
    if not isinstance(direction, str) or direction not in DIRECTION:
        raise InvalidWebhook("Invalid terminate direction")
    return CallEvent(cid, event, direction, timestamp)


def _status_event(raw) -> CallEvent | None:
    status = _dict(raw)
    name = status.get("status")
    if status.get("type") != "call" or not isinstance(name, str) or name not in STATUS:
        return None
    cid = status.get("id")
    if not _match(CALL_ID, cid):
        raise InvalidWebhook("Invalid status call ID")
    return CallEvent(cid, name, "BUSINESS_INITIATED", _timestamp(status.get("timestamp")))


def parse_events(body: bytes, settings: Settings) -> list[CallEvent]:
    """Parse all matching call events atomically; do not retain contact identifiers."""
    if len(body) > MAX_BODY:
        raise InvalidWebhook("Payload exceeds limit")
    try:
        root = _dict(json.loads(body.decode("utf-8"), object_pairs_hook=_unique_pairs,
                                parse_constant=_invalid_constant))
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise InvalidWebhook("Invalid webhook JSON") from exc
    if root.get("object") != "whatsapp_business_account":
        raise InvalidWebhook("Unexpected object")
    events = []
    count = 0
    for entry_raw in _list(root.get("entry")):
        entry = _dict(entry_raw)
        if entry.get("id") != settings.account_id:
            raise InvalidWebhook("Wrong account")
        for change_raw in _list(entry.get("changes")):
            change = _dict(change_raw)
            if change.get("field") != "calls":
                continue
            value = _dict(change.get("value"))
            if value.get("messaging_product") != "whatsapp" or _dict(value.get("metadata")).get("phone_number_id") != settings.phone_number_id:
                raise InvalidWebhook("Wrong phone number")
            for key, parser in (("calls", _call_event), ("statuses", _status_event)):
                for item in _list(value.get(key, [])):
                    count += 1
                    if count > MAX_EVENTS:
                        raise InvalidWebhook("Too many events")
                    event = parser(item)
                    if event is not None:
                        events.append(event)
    return events


def build_inbound_action(event: CallEvent, action: str, answer: str = "",
                         messaging_account_id: str = "") -> dict:
    """Build a Graph API payload, never send it.

    Only for a future authenticated, consent-gated inbound controller. Media
    negotiation, operator approval, freshness and lifecycle must be handled by
    that controller. No business-initiated connect action is exposed.
    """
    if (event.event != "connect" or event.direction != "USER_INITIATED" or event.sdp_type != "offer"
        or not _match(CALL_ID, event.call_id)):
        raise InvalidWebhook("Only inbound connect events allowed")
    if action not in ("pre_accept", "accept", "reject", "terminate"):
        raise InvalidWebhook("Unsupported action")
    body = {"messaging_product": "whatsapp", "call_id": event.call_id, "action": action}
    if action in ("pre_accept", "accept"):
        body["session"] = {"sdp_type": "answer", "sdp": checked_sdp(
            {"sdp_type": "answer", "sdp": answer}, "answer")}
    elif answer:
        raise InvalidWebhook("Unexpected answer")
    if messaging_account_id:
        if not _match(ID, messaging_account_id):
            raise InvalidWebhook("Invalid messaging account")
        body["messaging_account_id"] = messaging_account_id
    return body


class ReplayWindow:
    """Bounded in-memory digest deduplication; no call ID, SDP or contacts retained."""
    def __init__(self):
        self.seen = OrderedDict()

    def add(self, event: CallEvent, now: float) -> bool:
        while self.seen and next(iter(self.seen.values())) <= now - REPLAY_TTL:
            self.seen.popitem(last=False)
        digest = hashlib.sha256(
            f"{event.call_id}:{event.event}:{event.timestamp}:{event.direction}".encode()
        ).digest()
        if digest in self.seen:
            return False
        self.seen[digest] = now
        while len(self.seen) > MAX_REPLAY:
            self.seen.popitem(last=False)
        return True


def create_app(settings: Settings | None = None, clock: Callable[[], float] = time.time) -> FastAPI:
    settings = settings if settings is not None else Settings.from_env()
    app = FastAPI(title="WA Business Calling signalling probe (no call media)",
                  docs_url=None, redoc_url=None, openapi_url=None)
    replay = ReplayWindow()

    def response(code, detail):
        return JSONResponse({"detail": detail}, status_code=code, headers={"Cache-Control": "no-store"})

    @app.get("/webhooks/whatsapp/calls")
    async def verify(request: Request):
        if not settings.enabled:
            return response(404, "Probe disabled")
        query = request.query_params
        if (any(len(query.getlist(k)) != 1 for k in ("hub.mode", "hub.challenge", "hub.verify_token"))
            or query.get("hub.mode") != "subscribe"
            or not hmac.compare_digest(query.get("hub.verify_token", "").encode(), settings.verify_token.encode())):
            return response(403, "Verification failed")
        challenge = query.get("hub.challenge", "")
        if not challenge or len(challenge) > 256 or not challenge.isascii() or not challenge.isprintable():
            return response(400, "Invalid challenge")
        return PlainTextResponse(challenge, headers={"Cache-Control": "no-store"})

    @app.post("/webhooks/whatsapp/calls")
    async def receive(request: Request):
        if not settings.enabled:
            return response(404, "Probe disabled")
        signatures = request.headers.getlist("x-hub-signature-256")
        if len(signatures) != 1 or not SIG.fullmatch(signatures[0]):
            return response(401, "Signature required")
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return response(415, "JSON required")
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > MAX_BODY:
                return response(413, "Payload exceeds limit")
            body.extend(part)
        payload = bytes(body)
        if not verify_signature(payload, signatures[0], settings.app_secret):
            return response(401, "Invalid signature")
        try:
            events = parse_events(payload, settings)
        except InvalidWebhook:
            return response(400, "Invalid or unauthorized event")
        now = clock()
        valid = duplicates = stale = 0
        for event in events:
            age = now - event.timestamp
            if event.event == "connect" and not -30 <= age <= 60:
                stale += 1
                continue
            if replay.add(event, now):
                valid += 1
            else:
                duplicates += 1
        # HTTP acknowledgment only, explicitly not a call acceptance or media success.
        return JSONResponse({"mode": "signalling_probe", "validated": valid, "duplicates": duplicates,
                             "stale_connects": stale, "call_accepted": False, "media_connected": False},
                            headers={"Cache-Control": "no-store"})

    return app


app = create_app()
