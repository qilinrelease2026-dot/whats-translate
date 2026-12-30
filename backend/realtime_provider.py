"""Optional server-side continuous streaming translation transport, one speaker per direction.

No audio, tokens, transcript, API key, or provider error body is logged/stored by
this adapter. This module does not authenticate a room or obtain consent itself:
the caller must enforce both participants' informed consent and room ownership.
It is never used as a fallback for local-only translation.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time
from contextlib import suppress
from typing import AsyncIterator

MODEL = "gpt-realtime-translate"
_URL = "wss://api.openai.com/v1/realtime/translations?model=" + MODEL
SAMPLE_RATE = 24000
BYTES_PER_SECOND = SAMPLE_RATE * 2
SUPPORTED_TARGETS = frozenset(("zh", "en", "es", "pt", "fr", "ja", "ru", "de", "ko", "hi", "id", "vi", "it"))
MAX_CHUNK = BYTES_PER_SECOND // 2  # 500 ms input; typical 20–100 ms
MAX_MESSAGE = 128 * 1024
MAX_DURATION = 600  # seconds per direction, including waiting; no auto restart
MAX_ACTIVE_DIRECTIONS = 4  # process-local; deploy a single worker or enforce global quota
_MAX_AHEAD = BYTES_PER_SECOND * 2  # 2 s of initial buffering, then real-time pacing
_OPEN_TIMEOUT = 8
_SEND_TIMEOUT = 3
_DRAIN_TIMEOUT = 15
_lease_lock = threading.Lock()
_leases = 0

# Prevent WebSocket protocol debug logs from writing credentials or conversation payloads.
_log = logging.Logger("whats_translate.realtime_transport", level=logging.CRITICAL + 1)
_log.disabled = True


class RealtimeProviderError(RuntimeError):
    """Safe static errors suitable for reporting without echoing user data."""


def configured() -> bool:
    """Dedicated admin opt-ins and an explicit server-only API key, disabled by default."""
    return (
        os.getenv("REALTIME_PROVIDER") == "openai"
        and os.getenv("ALLOW_CLOUD_REALTIME") == "1"
        and bool(os.getenv("REALTIME_OPENAI_API_KEY", "").strip())
    )


def _reserve() -> None:
    global _leases
    with _lease_lock:
        if _leases >= MAX_ACTIVE_DIRECTIONS:
            raise RealtimeProviderError("Realtime provider capacity reached")
        _leases += 1


def _release() -> None:
    global _leases
    with _lease_lock:
        _leases -= 1


async def _connect(key: str, safety_id: str):
    """Connect only to the dedicated official endpoint; never follow a redirect."""
    try:
        from websockets.asyncio.client import connect
    except ImportError:
        raise RealtimeProviderError("Install requirements-realtime.txt first") from None

    class DirectConnect(connect):
        def process_redirect(self, exc):
            # Do not forward the provider credential to another location.
            return exc

    return await DirectConnect(
        _URL,
        additional_headers={
            "Authorization": "Bearer " + key,
            "OpenAI-Safety-Identifier": safety_id,
        },
        proxy=None,
        open_timeout=_OPEN_TIMEOUT,
        close_timeout=1,
        ping_interval=10,
        ping_timeout=10,
        max_size=MAX_MESSAGE,
        max_queue=8,
        write_limit=32 * 1024,
        compression=None,
        logger=_log,
    )


def _safe_parse(raw) -> dict:
    if not isinstance(raw, str) or len(raw) > MAX_MESSAGE:
        raise RealtimeProviderError("Invalid realtime provider message")
    try:
        event = json.loads(raw)
    except (ValueError, RecursionError):
        raise RealtimeProviderError("Invalid realtime provider message") from None
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        raise RealtimeProviderError("Invalid realtime provider event")
    if event["type"] == "error":
        # Provider errors can contain user audio/text, so never surface the body.
        raise RealtimeProviderError("Realtime provider rejected the session")
    return event


def _validate_session(event: dict, event_type: str, *, target: str | None = None,
                      session_id: str | None = None, source_transcript: bool = False) -> str:
    session = event.get("session")
    if (event.get("type") != event_type or not isinstance(session, dict)
            or session.get("type") != "translation" or session.get("model") != MODEL
            or not isinstance(session.get("id"), str) or not session["id"]
            or (session_id is not None and session["id"] != session_id)):
        raise RealtimeProviderError("Unexpected realtime provider handshake")
    if target is not None:
        audio = session.get("audio") or {}
        if not isinstance(audio, dict):
            raise RealtimeProviderError("Invalid realtime provider audio configuration")
        output = audio.get("output") or {}
        inp = audio.get("input") or {}
        if (not isinstance(output, dict) or output.get("language") != target
                or not isinstance(inp, dict)):
            raise RealtimeProviderError("Realtime provider returned incorrect language")
        transcription = inp.get("transcription")
        if source_transcript:
            if not isinstance(transcription, dict) or transcription.get("model") != "gpt-realtime-whisper":
                raise RealtimeProviderError("Realtime transcription setting not confirmed")
        elif transcription is not None:
            raise RealtimeProviderError("Unexpected realtime transcription setting")
    return session["id"]


class RealtimeDirection:
    """Single source speaker → target language; consume events concurrently with append().

    finish() sends the close event and allows trailing output to drain through
    events(); abort() instead discards pending output and terminates immediately.
    Always call abort() from a finally block if the room or either participant exits.
    """
    def __init__(self, ws, target_language: str, *, source_transcript: bool):
        self._ws = ws
        self._target = target_language
        self._source_transcript = source_transcript
        self._started = time.monotonic()
        self._sent = 0
        self._closing = False
        self._closed = False
        self._reader = False
        self._drain_until = None
        self._lock = asyncio.Lock()
        self._deadline_task = asyncio.create_task(self._expire())

    async def _expire(self):
        try:
            await asyncio.sleep(MAX_DURATION)
            await self.abort()
        except asyncio.CancelledError:
            return

    async def _send(self, event: dict):
        try:
            await asyncio.wait_for(self._ws.send(json.dumps(event, separators=(",", ":"))), _SEND_TIMEOUT)
        except (Exception, asyncio.CancelledError) as exc:
            await self.abort()
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise RealtimeProviderError("Realtime provider send failed") from None

    async def append(self, pcm: bytes) -> None:
        """Append raw signed little-endian PCM16 mono, 24 kHz; include silence while live."""
        if not isinstance(pcm, bytes) or not 0 < len(pcm) <= MAX_CHUNK or len(pcm) % 2:
            raise RealtimeProviderError("Invalid PCM16 audio chunk")
        async with self._lock:
            if self._closed or self._closing:
                raise RealtimeProviderError("Realtime session is closed")
            if not configured():
                await self.abort()
                raise RealtimeProviderError("Realtime provider disabled")
            elapsed = time.monotonic() - self._started
            if self._sent + len(pcm) > min(BYTES_PER_SECOND * MAX_DURATION,
                                            elapsed * BYTES_PER_SECOND + _MAX_AHEAD):
                raise RealtimeProviderError("Realtime audio rate or duration exceeded")
            await self._send({
                "type": "session.input_audio_buffer.append",
                "audio": base64.b64encode(pcm).decode("ascii"),
            })
            self._sent += len(pcm)

    async def finish(self) -> None:
        """Stop accepting audio and initiate graceful close; continue consuming events()."""
        async with self._lock:
            if self._closed or self._closing:
                return
            self._closing = True
            self._drain_until = time.monotonic() + _DRAIN_TIMEOUT
            await self._send({"type": "session.close"})

    async def events(self) -> AsyncIterator[dict]:
        """Yield only normalized safe content and optional alignment timestamps."""
        if self._reader or self._closed:
            raise RealtimeProviderError("Realtime session unavailable")
        self._reader = True
        try:
            while not self._closed:
                # A bounded receive timeout plus monotonic close deadline; caller must
                # consume this iterator throughout the session so output cannot queue indefinitely.
                timeout = MAX_DURATION - (time.monotonic() - self._started)
                if self._drain_until is not None:
                    timeout = min(timeout, self._drain_until - time.monotonic())
                if timeout <= 0:
                    raise RealtimeProviderError("Realtime provider session timed out")
                try:
                    raw = await asyncio.wait_for(self._ws.recv(), min(timeout, 1))
                except asyncio.TimeoutError:
                    continue
                event = _safe_parse(raw)
                if self._closed:
                    break
                typ = event["type"]
                if typ == "session.closed":
                    if not self._closing:
                        raise RealtimeProviderError("Realtime provider ended unexpectedly")
                    return
                result = None
                if typ == "session.output_audio.delta":
                    delta = event.get("delta")
                    if (not isinstance(delta, str) or event.get("sample_rate", SAMPLE_RATE) != SAMPLE_RATE
                            or event.get("channels", 1) != 1 or event.get("format", "pcm16") != "pcm16"):
                        raise RealtimeProviderError("Invalid translated audio")
                    try:
                        pcm = base64.b64decode(delta, validate=True)
                    except (ValueError, UnicodeEncodeError):
                        raise RealtimeProviderError("Invalid translated audio") from None
                    if not pcm or len(pcm) % 2 or len(pcm) > MAX_MESSAGE:
                        raise RealtimeProviderError("Invalid translated audio")
                    result = {"type": "audio", "pcm": pcm}
                elif typ in {"session.output_transcript.delta", "session.input_transcript.delta"}:
                    if typ == "session.input_transcript.delta" and not self._source_transcript:
                        # Do not surface unexpected source transcription if it wasn't requested.
                        raise RealtimeProviderError("Unrequested source transcription")
                    delta = event.get("delta")
                    if not isinstance(delta, str) or len(delta) > 8192:
                        raise RealtimeProviderError("Invalid transcript delta")
                    result = {"type": "translated_text" if typ == "session.output_transcript.delta"
                              else "source_text", "delta": delta}
                if result is not None:
                    elapsed = event.get("elapsed_ms")
                    if type(elapsed) is int and 0 <= elapsed <= (MAX_DURATION + 60) * 1000:
                        result["elapsed_ms"] = elapsed
                    yield result
        except RealtimeProviderError:
            raise
        except asyncio.CancelledError:
            raise
        except Exception:
            if not self._closed:
                raise RealtimeProviderError("Realtime provider disconnected") from None
        finally:
            await self.abort()

    async def abort(self) -> None:
        """Stop immediately on cancellation/consent withdrawal; no draining or retry."""
        if self._closed:
            return
        self._closed = True
        task = self._deadline_task
        if task is not asyncio.current_task():
            task.cancel()
        try:
            with suppress(Exception):
                await asyncio.wait_for(self._ws.close(), 2)
        finally:
            # Even if the graceful WS close stalls, release the socket immediately.
            transport = getattr(self._ws, "transport", None)
            if transport is not None:
                transport.abort()
            _release()


async def open_direction(target_language: str, *, consent: bool,
                         participant_id: str, source_transcript: bool = False) -> RealtimeDirection:
    """Open one continuous translation stream using a room-authenticated opaque speaker ID.

    consent MUST mean both speaker and listener explicitly agreed to this provider
    after being told that live audio is sent to OpenAI and paid API usage applies.
    """
    if not configured():
        raise RealtimeProviderError("Realtime provider disabled")
    if consent is not True:
        raise RealtimeProviderError("Both participants must authorize cloud translation")
    if not isinstance(target_language, str) or target_language not in SUPPORTED_TARGETS:
        raise RealtimeProviderError("Unsupported realtime target language")
    if (not isinstance(participant_id, str) or not participant_id
            or len(participant_id) > 256):
        raise RealtimeProviderError("Invalid authenticated participant")
    if source_transcript is not False and (source_transcript is not True
            or os.getenv("ALLOW_REALTIME_SOURCE_TRANSCRIPT") != "1"):
        raise RealtimeProviderError("Optional paid source transcription disabled")
    key = os.environ["REALTIME_OPENAI_API_KEY"].strip()
    # Stable, keyed hash of a server-bound ID; do not send participant names or phone numbers.
    try:
        safety_id = hmac.new(key.encode(), participant_id.encode(), hashlib.sha256).hexdigest()
    except UnicodeEncodeError:
        raise RealtimeProviderError("Invalid realtime provider configuration") from None
    _reserve()
    ws = None
    try:
        ws = await asyncio.wait_for(_connect(key, safety_id), _OPEN_TIMEOUT + 1)
        created = _safe_parse(await asyncio.wait_for(ws.recv(), _OPEN_TIMEOUT))
        session_id = _validate_session(created, "session.created")
        config = {
            "type": "session.update",
            "session": {"audio": {
                "output": {"language": target_language},
                "input": {"transcription": {"model": "gpt-realtime-whisper"} if source_transcript else None}
            }},
        }
        await asyncio.wait_for(ws.send(json.dumps(config)), _SEND_TIMEOUT)
        updated = _safe_parse(await asyncio.wait_for(ws.recv(), _OPEN_TIMEOUT))
        _validate_session(updated, "session.updated", target=target_language,
                          session_id=session_id, source_transcript=source_transcript)
        return RealtimeDirection(ws, target_language, source_transcript=source_transcript)
    except (Exception, asyncio.CancelledError) as exc:
        try:
            if ws is not None:
                with suppress(Exception):
                    await asyncio.wait_for(ws.close(), 2)
        finally:
            transport = getattr(ws, "transport", None)
            if transport is not None:
                transport.abort()
            _release()
        if isinstance(exc, (RealtimeProviderError, asyncio.CancelledError)):
            raise
        raise RealtimeProviderError("Realtime provider connection failed") from None
