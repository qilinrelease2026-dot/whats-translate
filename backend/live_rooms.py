"""Private two-person, phrase-level speech-to-speech rooms.

Audio goes only through the application's configured ASR/translation routers.
The recipient's browser speaks the translated text; no WhatsApp call interception,
no persistent storage and no claim of word-by-word streaming.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import time
import wave
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, WebSocket
from starlette.websockets import WebSocketDisconnect

from languages import BY_CODE

MAX_ROOMS = 32
ROOM_LIFETIME = 2 * 60 * 60
SESSION_LIFETIME = 120
AUTH_TIMEOUT = 5
MAX_WORKERS = 4
MAX_AUTH_PENDING = 64
MAX_JSON = 4096
MAX_SECONDS = 8
SAMPLE_RATE = 16000
MAX_WAV = MAX_SECONDS * SAMPLE_RATE * 2 + 4096
CLIP_TIMEOUT = 20


def valid_token(token) -> bool:
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is not None


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def strict_origin(headers, scheme: str, client_host: str) -> bool:
    """No credentials in URLs; only same-origin browsers may open room APIs.

    A remote HTTPS origin must be explicitly configured, with the reverse proxy
    preserving Host. Loopback development requires the same localhost origin.
    This is a browser CSRF/WS hijacking guard, not a substitute for TLS.
    """
    origin = headers.get("origin", "")
    host = headers.get("host", "")
    configured = os.getenv("LIVE_PUBLIC_ORIGIN", "")
    try:
        url = urlsplit(origin)
        if not origin or len(origin) > 512 or url.scheme not in {"http", "https"}:
            return False
        if url.path or url.query or url.fragment or url.username is not None:
            return False
        if url.netloc.lower() != host.lower() or not url.hostname:
            return False
        _ = url.port
        # ASGI scheme must describe direct TLS or a strictly trusted loopback
        # TLS-terminating proxy, never an untrusted Origin alone.
        if url.scheme != ("https" if scheme in {"https", "wss"} else "http"):
            return False
        if configured:
            return url.scheme == "https" and origin == configured
        return (client_host in {"127.0.0.1", "::1"}
                and url.hostname in {"127.0.0.1", "localhost", "::1"})
    except ValueError:
        return False


async def small_json(request: Request) -> dict:
    if not strict_origin(request.headers, request.url.scheme, request.client.host if request.client else ""):
        raise HTTPException(403, "Room origin not allowed")
    parts = bytearray()
    async for part in request.stream():
        if len(parts) + len(part) > MAX_JSON:
            raise HTTPException(413, "Room request too large")
        parts.extend(part)
    try:
        value = json.loads(parts)
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(400, "Invalid room request")
    if not isinstance(value, dict):
        raise HTTPException(400, "Invalid room request")
    return value


def validate_wav(data: bytes) -> bytes:
    if not data or len(data) > MAX_WAV:
        raise ValueError("Audio exceeds limit")
    try:
        # Validate the same uncompressed codec/size passed to the recognition
        # engine: no unbounded decompression, no arbitrary input containers.
        with wave.open(io.BytesIO(data), "rb") as wav:
            frames = wav.getnframes()
            if (wav.getnchannels() != 1 or wav.getsampwidth() != 2
                    or wav.getframerate() != SAMPLE_RATE
                    or wav.getcomptype() != "NONE"
                    or not 0 < frames <= MAX_SECONDS * SAMPLE_RATE):
                raise ValueError("Unsupported audio format")
            samples = wav.readframes(frames)
            if len(samples) != frames * 2:
                raise ValueError("Truncated audio")
        # Canonicalize before handing to a decoder. Do not relay sender-
        # supplied metadata or additional RIFF chunks to the ASR engine.
        output = io.BytesIO()
        with wave.open(output, "wb") as clean:
            clean.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            clean.writeframes(samples)
        return output.getvalue()
    except (wave.Error, EOFError, OverflowError, OSError) as exc:
        raise ValueError("Invalid WAV") from exc


@dataclass
class Connection:
    ws: WebSocket
    role: str
    language: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    ready: bool = False
    alive: bool = True
    clip: bytearray | None = None
    clip_since: float = 0
    clip_peer: Connection | None = None
    job: asyncio.Task | None = None
    cancelled: bool = False
    last_start: float = 0

    async def send(self, event: dict, permitted=None) -> bool:
        if not self.alive:
            return False
        try:
            async with self.lock:
                if not self.alive or (permitted is not None and not permitted()):
                    return False
                await asyncio.wait_for(self.ws.send_json(event), 4)
            return True
        except Exception:
            self.alive = False
            return False


@dataclass
class Member:
    language: str
    token_hash: bytes
    session_hash: bytes | None = None
    session_until: float = 0
    conn: Connection | None = None


@dataclass
class Room:
    room_id: str
    expires: float
    members: dict[str, Member]

    def peer(self, role: str) -> Member:
        return self.members["peer" if role == "host" else "host"]

    def active(self, role: str) -> Connection | None:
        conn = self.members[role].conn
        return conn if conn and conn.alive and conn.ready else None

    def live(self) -> bool:
        return self.expires > time.monotonic()


class RoomHub:
    def __init__(self, get_asr, get_translation):
        self.rooms: dict[str, Room] = {}
        self.inflight = 0
        self.auth_pending = 0
        self.get_asr = get_asr
        self.get_translation = get_translation

    def prune(self):
        now = time.monotonic()
        for code, room in list(self.rooms.items()):
            if room.expires <= now:
                del self.rooms[code]

    def room(self, room_id: str) -> Room | None:
        self.prune()
        return self.rooms.get(room_id)

    def create(self, language: str, peer_language: str):
        self.prune()
        if len(self.rooms) >= MAX_ROOMS:
            raise HTTPException(503, "Room capacity reached")
        room_id = secrets.token_urlsafe(16)
        host_token, peer_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        room = Room(room_id, time.monotonic() + ROOM_LIFETIME, {
            "host": Member(language, digest(host_token)),
            "peer": Member(peer_language, digest(peer_token)),
        })
        self.rooms[room_id] = room
        return {"room_id": room_id, "room_token": host_token, "peer_token": peer_token,
                "expires_in": ROOM_LIFETIME}

    def join(self, room_id, token, language):
        room = self.room(room_id)
        if not room or not valid_token(token):
            raise HTTPException(403, "Invalid or expired room invitation")
        token_hash = digest(token)
        role = next((role for role, member in room.members.items()
                     if hmac.compare_digest(token_hash, member.token_hash)), None)
        if role is None:
            raise HTTPException(403, "Invalid or expired room invitation")
        member = room.members[role]
        if member.language != language:
            raise HTTPException(400, "Invitation language mismatch")
        if member.conn is not None and member.conn.alive:
            raise HTTPException(409, "Participant already connected")
        session = secrets.token_urlsafe(32)
        member.session_hash = digest(session)
        member.session_until = time.monotonic() + SESSION_LIFETIME
        return {"session_token": session, "role": role, "language": member.language,
                "peer_language": room.peer(role).language, "expires_in": SESSION_LIFETIME}

    def bind(self, room_id: str, token) -> tuple[Room, str] | None:
        room = self.room(room_id)
        if not room or not valid_token(token):
            return None
        token_hash = digest(token)
        for role, member in room.members.items():
            if (member.session_hash is not None and member.session_until > time.monotonic()
                    and hmac.compare_digest(token_hash, member.session_hash)):
                if member.conn is not None and member.conn.alive:
                    return None
                member.session_hash = None  # session is one-time even on disconnect
                member.session_until = 0
                return room, role
        return None

    async def presence(self, room: Room):
        connected = [room.active(role) for role in room.members]
        active = [conn for conn in connected if conn]
        for conn in active:
            await conn.send({"type": "presence", "connected": len(active)})

    def local_engines_only(self) -> bool:
        return not (self.get_asr().allow_cloud or self.get_translation().allow_cloud)

    def transcribe(self, audio: bytes, source: str) -> tuple[str, str]:
        if not self.local_engines_only():
            raise ValueError("Cloud processing is disabled for private phrase rooms")
        asr = self.get_asr().transcribe(audio, "phrase.wav", "audio/wav", source)
        if not asr.ok or not asr.text or asr.engine == "demo":
            raise ValueError("Speech recognition unavailable")
        if len(asr.text) > 4096:
            raise ValueError("Speech recognition result too long")
        return asr.text, asr.engine

    def translate(self, text: str, source: str, target: str) -> tuple[str, str]:
        if not self.local_engines_only():
            raise ValueError("Cloud processing is disabled for private phrase rooms")
        tr = self.get_translation().translate(text, source, target)
        if not tr.ok or not tr.text or len(tr.text) > 8192:
            raise ValueError("Translation unavailable")
        return tr.text, tr.engine

    def recognize(self, audio: bytes, source: str, target: str):
        original, _ = self.transcribe(audio, source)
        translated, _ = self.translate(original, source, target)
        return original, translated

    async def work(self, room, conn, peer, audio):
        started = time.monotonic()

        def can_relay():
            return (room.live() and not conn.cancelled and conn.alive
                    and room.active(conn.role) is conn
                    and room.active(peer.role) is peer)

        async def verify_peer():
            if can_relay():
                return True
            if conn.alive and not conn.cancelled:
                await conn.send({"type": "error", "message": "Peer disconnected; phrase not delivered"})
            return False

        try:
            if not await conn.send({"type": "processing"}) or not await verify_peer():
                return
            try:
                original, asr_engine = await asyncio.to_thread(self.transcribe, audio, conn.language)
                # Cancel or peer disconnect during recognition stops the next
                # stage. Processing already handed to a synchronous engine cannot
                # reliably be interrupted; its late results are discarded.
                if not await verify_peer():
                    return
                translated, translate_engine = await asyncio.to_thread(
                    self.translate, original, conn.language, peer.language)
            except Exception:
                if conn.alive and not conn.cancelled:
                    await conn.send({"type": "error", "message": "Speech recognition or translation unavailable"})
                return
            if not await verify_peer():
                return
            event = {"type": "translation", "source_text": original,
                     "translated_text": translated, "source_language": conn.language,
                     "language": peer.language, "asr_engine": asr_engine,
                     "translate_engine": translate_engine, "elapsed_ms": round((time.monotonic() - started) * 1000)}
            # Recheck after acquiring the peer's send lock. An in-flight
            # websocket send may already be displayed when cancel arrives;
            # cancellation never attempts to retract delivered speech.
            delivered = await peer.send(dict(event, direction="incoming"), permitted=can_relay)
            if not conn.cancelled and conn.alive:
                if delivered:
                    await conn.send(dict(event, direction="outgoing"))
                else:
                    await conn.send({"type": "error", "message": "Peer disconnected; phrase not delivered"})
        finally:
            self.inflight -= 1
            conn.job = None
            conn.cancelled = False
            if conn.alive:
                await conn.send({"type": "idle"})

    async def error(self, conn, message, idle=False):
        await conn.send({"type": "error", "message": message})
        if idle and conn.job is None:
            await conn.send({"type": "idle"})

    async def receive(self, room, conn):
        # The transport has a frame-size cap; this rate cap also bounds control
        # messages and tiny binary chunks from hostile authenticated clients.
        budget, last_message = 60.0, time.monotonic()
        while conn.alive and room.live():
            timeout = room.expires - time.monotonic()
            if conn.clip is not None:
                timeout = min(timeout, conn.clip_since + CLIP_TIMEOUT - time.monotonic())
            try:
                message = await asyncio.wait_for(conn.ws.receive(), max(0.001, timeout))
            except asyncio.TimeoutError:
                if not room.live():
                    return
                conn.clip = None
                conn.clip_peer = None
                await self.error(conn, "Audio phrase timed out", idle=True)
                continue
            now = time.monotonic()
            budget = min(60.0, budget + (now - last_message) * 20) - 1
            last_message = now
            if budget < 0:
                return
            if message["type"] == "websocket.disconnect":
                return
            binary = message.get("bytes")
            raw = message.get("text")
            if binary is not None:
                if conn.clip is None or conn.job is not None:
                    await self.error(conn, "Unexpected audio")
                    continue
                if len(conn.clip) + len(binary) > MAX_WAV:
                    conn.clip = None
                    conn.clip_peer = None
                    await self.error(conn, "Audio exceeds limit", idle=True)
                    continue
                conn.clip.extend(binary)
                continue
            if not isinstance(raw, str) or len(raw) > MAX_JSON:
                return
            try:
                data = json.loads(raw)
                event = data["type"]
            except (ValueError, TypeError, KeyError, RecursionError):
                return
            if event == "audio_start":
                if conn.job is not None or conn.clip is not None:
                    await self.error(conn, "Previous phrase still active")
                    continue
                if data.get("mime") != "audio/wav":
                    await self.error(conn, "Only PCM WAV audio accepted", idle=True)
                    continue
                peer = room.active("peer" if conn.role == "host" else "host")
                if not peer:
                    await self.error(conn, "Wait for the other participant", idle=True)
                    continue
                if time.monotonic() - conn.last_start < 0.20:
                    await self.error(conn, "Please slow down", idle=True)
                    continue
                conn.last_start = conn.clip_since = time.monotonic()
                conn.clip = bytearray()
                conn.clip_peer = peer
            elif event == "audio_end":
                if conn.clip is None or conn.job is not None:
                    await self.error(conn, "No active audio phrase", idle=True)
                    continue
                audio = bytes(conn.clip)
                conn.clip = None
                original_peer, conn.clip_peer = conn.clip_peer, None
                try:
                    audio = validate_wav(audio)
                except ValueError:
                    await self.error(conn, "Invalid PCM WAV or phrase exceeds eight seconds", idle=True)
                    continue
                peer = room.active("peer" if conn.role == "host" else "host")
                if peer is None or peer is not original_peer:
                    await self.error(conn, "Peer disconnected", idle=True)
                    continue
                if self.inflight >= MAX_WORKERS:
                    await self.error(conn, "Server busy; please retry", idle=True)
                    continue
                conn.cancelled = False
                self.inflight += 1
                conn.job = asyncio.create_task(self.work(room, conn, peer, audio))
            elif event == "cancel":
                conn.clip = None
                conn.clip_peer = None
                if conn.job is not None:
                    conn.cancelled = True
                else:
                    await conn.send({"type": "idle"})
            elif event == "ping":
                await conn.send({"type": "pong"})
            elif event == "leave":
                return
            else:
                return

    async def socket(self, ws: WebSocket, room_id: str):
        if not strict_origin(ws.headers, ws.url.scheme, ws.client.host if ws.client else "") or ws.scope.get("query_string"):
            await ws.close(code=1008)
            return
        if self.auth_pending >= MAX_AUTH_PENDING:
            await ws.close(code=1013)
            return
        self.auth_pending += 1
        pending = True
        room = conn = None
        try:
            await ws.accept()
            first = await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT)
            if len(first) > MAX_JSON:
                return
            payload = json.loads(first)
            if not isinstance(payload, dict) or payload.get("type") != "auth":
                return
            bound = self.bind(room_id, payload.get("token"))
            if not bound:
                return
            room, role = bound
            self.auth_pending -= 1
            pending = False
            member = room.members[role]
            conn = Connection(ws, role, member.language)
            member.conn = conn
            if not await conn.send({"type": "ready", "role": role, "language": conn.language,
                                    "peer_language": room.peer(role).language}):
                return
            conn.ready = True
            await self.presence(room)
            await self.receive(room, conn)
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, TypeError, KeyError, RecursionError):
            pass
        finally:
            if pending:
                self.auth_pending -= 1
            if conn is not None:
                conn.alive = False
                conn.cancelled = True
                conn.clip = None
                conn.clip_peer = None
                if room.members[conn.role].conn is conn:
                    room.members[conn.role].conn = None
                await self.presence(room)
            try:
                await ws.close(code=1000 if conn else 1008)
            except (RuntimeError, WebSocketDisconnect):
                pass


def build_live_router(get_asr, get_translation):
    router = APIRouter()
    hub = RoomHub(get_asr, get_translation)

    @router.post("/api/live/rooms")
    async def create(request: Request):
        body = await small_json(request)
        source, target = body.get("language"), body.get("peer_language")
        if (not isinstance(source, str) or not isinstance(target, str)
                or source not in BY_CODE or target not in BY_CODE or source == target):
            raise HTTPException(400, "Choose two different supported languages")
        if not hub.local_engines_only():
            raise HTTPException(503, "Private rooms require local or trusted self-hosted engines; disable cloud fallback")
        return hub.create(source, target)

    @router.post("/api/live/rooms/{room_id}/join")
    async def join(room_id: str, request: Request):
        body = await small_json(request)
        return hub.join(room_id, body.get("token"), body.get("language"))

    @router.websocket("/api/live/rooms/{room_id}/ws")
    async def socket(ws: WebSocket, room_id: str):
        await hub.socket(ws, room_id)

    return router
