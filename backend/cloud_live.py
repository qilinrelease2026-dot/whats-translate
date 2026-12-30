"""Opt-in cloud live speech rooms. Separate from the local phrase-based translator."""
from __future__ import annotations
import asyncio
import hmac
import json
import os
import secrets
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket
from fastapi.responses import FileResponse, JSONResponse

import realtime_provider as provider

router = APIRouter()
MOBILE = Path(__file__).resolve().parents[1] / "mobile"
MAX_ROOMS = 2
MAX_SOCKETS = 12
WAIT_SECONDS = 120
# All room state is ephemeral and local to a single event loop/worker.
_rooms = {}
_open_sockets = 0
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Permissions-Policy": "microphone=(self)",
}


@router.get("/live-cloud")
async def cloud_page():
    return FileResponse(MOBILE / "cloud-live.html", headers=_HEADERS)


@router.get("/live-cloud/status")
async def cloud_status():
    return JSONResponse({"enabled": bool(provider.configured() and os.getenv("GATEWAY_TOKEN", ""))},
                        headers=_HEADERS)


@router.get("/live-cloud/client.js")
async def cloud_js():
    return FileResponse(MOBILE / "cloud-live.js", media_type="application/javascript", headers=_HEADERS)


@router.get("/live-cloud/worklet.js")
async def cloud_worklet():
    return FileResponse(MOBILE / "cloud-live-worklet.js", media_type="application/javascript", headers=_HEADERS)


@router.get("/live-cloud/style.css")
async def cloud_css():
    return FileResponse(MOBILE / "cloud-live.css", media_type="text/css", headers=_HEADERS)


def _origin_allowed(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin", "")
    host = ws.headers.get("host", "")
    public = os.getenv("REALTIME_PUBLIC_ORIGIN", "").rstrip("/")
    if public:
        try:
            url = urlsplit(public)
            return (url.scheme == "https" and not url.path and not url.query and not url.fragment
                    and url.netloc.lower() == host.lower() and origin == public
                    and ws.url.scheme == "wss")
        except ValueError:
            return False
    try:
        local_host = urlsplit("//" + host).hostname
    except ValueError:
        return False
    return (ws.client is not None and ws.client.host in {"127.0.0.1", "::1"}
            and local_host in {"localhost", "127.0.0.1", "::1"}
            and origin in {"http://" + host, "https://" + host})


@dataclass
class Participant:
    ws: WebSocket
    language: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send_json(self, data):
        async with self.lock:
            await asyncio.wait_for(self.ws.send_json(data), 3)

    async def send_audio(self, data):
        async with self.lock:
            await asyncio.wait_for(self.ws.send_bytes(data), 3)


class Room:
    def __init__(self, invite, host):
        self.invite = invite
        self.host = host
        self.guest = None
        self.directions = {}
        self.ready = False
        self.done = asyncio.Event()
        self.arrived = asyncio.Event()
        self.task = None

    async def relay(self, source, listener):
        direction = self.directions[id(source)]
        async for event in direction.events():
            if self.done.is_set():
                break
            if event["type"] == "audio":
                await listener.send_audio(event["pcm"])
            elif event["type"] == "translated_text":
                await listener.send_json({"type": "caption", "delta": event["delta"]})
        if not self.done.is_set():
            raise provider.RealtimeProviderError("Translation stream ended")

    async def run(self):
        reason = "ended"
        try:
            await asyncio.wait_for(self.arrived.wait(), WAIT_SECONDS)
            if self.done.is_set():
                return
            # Opening sequentially simplifies cancellation and guarantees the first
            # connection is released if the second fails. Neither accepts audio yet.
            self.directions[id(self.host)] = await provider.open_direction(
                self.guest.language, consent=True, participant_id=self.invite + ":host")
            self.directions[id(self.guest)] = await provider.open_direction(
                self.host.language, consent=True, participant_id=self.invite + ":guest")
            self.ready = True
            await asyncio.gather(
                self.host.send_json({"type": "ready", "target": self.guest.language}),
                self.guest.send_json({"type": "ready", "target": self.host.language}),
            )
            # Relay each direction only to the other authenticated participant.
            tasks = {asyncio.create_task(self.relay(self.host, self.guest)),
                     asyncio.create_task(self.relay(self.guest, self.host)),
                     asyncio.create_task(self.done.wait())}
            try:
                completed, _ = await asyncio.wait(tasks, timeout=provider.MAX_DURATION,
                                                   return_when=asyncio.FIRST_COMPLETED)
                for task in completed:
                    task.result()
                if not completed:
                    reason = "timeout"
            finally:
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.TimeoutError:
            reason = "timeout"
        except asyncio.CancelledError:
            pass
        except Exception:
            reason = "provider_error"
        finally:
            self.done.set()
            self.ready = False
            _rooms.pop(self.invite, None)
            # Abort before notifying browser peers; no late output after revocation.
            await asyncio.gather(*(d.abort() for d in self.directions.values()), return_exceptions=True)
            self.directions.clear()
            for participant in (self.host, self.guest):
                if participant is not None:
                    with suppress(Exception):
                        await participant.send_json({"type": "ended", "reason": reason})
                    with suppress(Exception):
                        await asyncio.wait_for(participant.ws.close(), 2)


async def _initial(ws):
    msg = await asyncio.wait_for(ws.receive(), 5)
    raw = msg.get("text")
    if not isinstance(raw, str) or len(raw) > 1024:
        raise ValueError("invalid handshake")
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get("consent") is not True
            or not isinstance(data.get("language"), str)
            or data["language"] not in provider.SUPPORTED_TARGETS):
        raise ValueError("invalid consent or language")
    return data


async def _error(ws, code):
    with suppress(Exception):
        await asyncio.wait_for(ws.send_json({"type": "error", "code": code}), 1)
    with suppress(Exception):
        await ws.close()


@router.websocket("/live-cloud/ws")
async def cloud_websocket(ws: WebSocket):
    global _open_sockets
    token = os.getenv("GATEWAY_TOKEN", "")
    if (not _origin_allowed(ws) or not token or not provider.configured()
            or _open_sockets >= MAX_SOCKETS):
        await ws.close(code=1008)
        return
    _open_sockets += 1
    room = participant = None
    try:
        await ws.accept()
        data = await _initial(ws)
        participant = Participant(ws, data["language"])
        action = data.get("action")
        if action == "create":
            supplied = data.get("token")
            if (not isinstance(supplied, str) or len(supplied) > 512
                    or not hmac.compare_digest(supplied.encode(), token.encode())):
                await _error(ws, "denied")
                return
            if len(_rooms) >= MAX_ROOMS:
                await _error(ws, "busy")
                return
            invite = secrets.token_urlsafe(32)
            room = Room(invite, participant)
            _rooms[invite] = room
            room.task = asyncio.create_task(room.run())
            await participant.send_json({"type": "waiting", "invite": invite})
        elif action == "join":
            invite = data.get("invite")
            if not isinstance(invite, str) or len(invite) > 64:
                await _error(ws, "denied")
                return
            candidate = _rooms.get(invite)
            if (candidate is None or candidate.done.is_set() or candidate.guest is not None
                    or candidate.host.language == participant.language):
                await _error(ws, "denied")
                return
            # No awaits between the claim and assigning it: one-time guest admission.
            candidate.guest = participant
            room = candidate
            room.arrived.set()
            await participant.send_json({"type": "connecting"})
        else:
            await _error(ws, "denied")
            return
        # max input limits must also be set in ASGI server and reverse proxy.
        while not room.done.is_set():
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            pcm = msg.get("bytes")
            if pcm is None:
                if msg.get("text") == "stop":
                    break
                raise ValueError("invalid message")
            if not room.ready:
                raise ValueError("audio before ready")
            direction = room.directions.get(id(participant))
            if direction is None:
                break
            await direction.append(pcm)
    except (Exception, asyncio.CancelledError):
        # Never echo messages, tokens or provider errors; the peer receives ended.
        if room is None:
            await _error(ws, "denied")
    finally:
        if room is not None and not room.done.is_set():
            room.done.set()
            # Only the first disconnect cancels; a second cancel could interrupt
            # room cleanup. Pop even if run() was cancelled before it ever started.
            try:
                if room.task and not room.task.done():
                    room.task.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await room.task
            finally:
                _rooms.pop(room.invite, None)
        with suppress(Exception):
            await ws.close()
        _open_sockets -= 1
