"""Local isolated WebRTC media prototype: no HTTP, credentials or external dialing."""
from __future__ import annotations

import asyncio
import fractions
from types import MethodType
import time
from typing import AsyncIterator, Protocol

import numpy as np
from aiortc import (
    AudioStreamTrack, RTCPeerConnection, RTCConfiguration, RTCSessionDescription,
    RTCRtpSender,
)
from aiortc.mediastreams import MediaStreamError
from av import AudioFrame, AudioResampler

RATE = 24_000
SAMPLES = 480
FRAME_BYTES = SAMPLES * 2
FRAME_SECONDS = SAMPLES / RATE
MAX_PENDING = FRAME_BYTES * 50  # <=1 second of audio
MAX_DELTA = 128 * 1024
MAX_DURATION = 600
ADMISSION_TIMEOUT = 15
CLOSE_TIMEOUT = 2


class StreamDirection(Protocol):
    """Compatible with candidate backend.realtime_provider.RealtimeDirection."""
    async def append(self, pcm: bytes) -> None: ...
    def events(self) -> AsyncIterator[dict]: ...
    async def abort(self) -> None: ...


def validate_local_sdp(desc):
    """Only complete host-only loopback SDP; no external media addresses."""
    if desc.type not in ("offer", "answer") or len(desc.sdp.encode()) > 32768:
        raise ValueError("Invalid local SDP")
    lines = desc.sdp.replace("\r\n", "\n").splitlines()
    media = [x for x in lines if x.startswith("m=")]
    if len(media) != 1 or not media[0].startswith("m=audio "):
        raise ValueError("Only one audio leg is supported")
    connection = [x.split() for x in lines if x.startswith("c=")]
    if not connection or any(x != ["c=IN", "IP4", "127.0.0.1"] for x in connection):
        raise ValueError("Non-loopback media connection denied")
    for line in lines:
        if line.startswith("a=rtcp:") and len(line.split()) > 1:
            fields = line.split()
            if fields[1:] != ["IN", "IP4", "127.0.0.1"] and not (
                fields == ["a=rtcp:9", "IN", "IP4", "0.0.0.0"] and "a=rtcp-mux" in lines
            ):
                raise ValueError("Non-loopback RTCP denied")
    candidates = [x.split() for x in lines if x.startswith("a=candidate:")]
    if not candidates or any(len(x) < 8 or x[4] != "127.0.0.1" or x[2].lower() != "udp"
                             or x[6:8] != ["typ", "host"] or "raddr" in x
                             for x in candidates):
        raise ValueError("Only local UDP host candidates supported")


class LoopbackPeer(RTCPeerConnection):
    """Fixture-only peer, per-instance forced localhost ICE gather.

    aiortc 1.18/aioice 0.15.1 private gather hook used because their public
    interfaces have no host-address filter. Never use for production.
    """
    def __init__(self):
        super().__init__(RTCConfiguration(iceServers=[]))

    def _restrict_gatherers(self):
        # We do not replace ICE connectivity, packet transport, or codec.
        for tx in self.getTransceivers():
            c = tx.receiver.transport.transport.iceGatherer._connection
            if getattr(c, "_fixture_loopback", False):
                continue
            if c._local_candidates_start or c.stun_server or c.turn_server:
                raise RuntimeError("Unrestricted gathering is forbidden")
            async def gather_local(connection):
                if not connection._local_candidates_start:
                    connection._local_candidates_start = True
                    groups = await asyncio.gather(*(
                        connection.get_component_candidates(component=comp,
                            addresses=["127.0.0.1"])
                        for comp in connection._components
                    ))
                    for candidates in groups:
                        if any(x.host != "127.0.0.1" or x.type != "host" for x in candidates):
                            raise RuntimeError("Non-loopback candidate")
                        connection._local_candidates += candidates
                    connection._local_candidates_end = True
            c.gather_candidates = MethodType(gather_local, c)
            c._fixture_loopback = True

    async def setLocalDescription(self, sessionDescription=None):
        self._restrict_gatherers()
        await super().setLocalDescription(sessionDescription)
        validate_local_sdp(self.localDescription)

    async def setRemoteDescription(self, sessionDescription):
        validate_local_sdp(sessionDescription)
        await super().setRemoteDescription(sessionDescription)
        self._restrict_gatherers()

    async def addIceCandidate(self, candidate):
        raise ValueError("Trickle ICE is disabled in the fixture")


def peer():
    # Explicit localhost only; no external ICE servers and no interface enumeration.
    return LoopbackPeer()


def opus_only(pc: RTCPeerConnection):
    codecs = [c for c in RTCRtpSender.getCapabilities("audio").codecs
              if c.mimeType.lower() == "audio/opus"]
    if not codecs:
        raise RuntimeError("Opus unavailable")
    for tx in pc.getTransceivers():
        if tx.kind == "audio":
            tx.setCodecPreferences(codecs)


class PCMOutputTrack(AudioStreamTrack):
    """Paced translated PCM, never unbounded, silence before output is ready."""
    def __init__(self):
        super().__init__()
        self.pending = bytearray()
        self._pts = 0
        self._started = None
        self.delivered = 0
        self.underruns = 0

    def enqueue(self, pcm: bytes):
        if self.readyState != "live":
            raise MediaStreamError
        if not isinstance(pcm, bytes) or not pcm or len(pcm) % 2 or len(pcm) > MAX_DELTA:
            raise ValueError("Invalid provider audio")
        if len(pcm) + len(self.pending) > MAX_PENDING:
            raise RuntimeError("Provider output exceeded bounded buffer")
        self.pending.extend(pcm)

    async def recv(self):
        if self.readyState != "live":
            raise MediaStreamError
        now = time.monotonic()
        if self._started is None:
            self._started = now
        await asyncio.sleep(max(0, self._started + self._pts / RATE - now))
        if self.readyState != "live":
            raise MediaStreamError
        if len(self.pending) >= FRAME_BYTES:
            data = bytes(self.pending[:FRAME_BYTES])
            del self.pending[:FRAME_BYTES]
            self.delivered += 1
        else:
            data = bytes(FRAME_BYTES)
            self.underruns += 1
        frame = AudioFrame.from_ndarray(np.frombuffer(data, dtype="<i2").reshape(1, -1),
                                        format="s16", layout="mono")
        frame.sample_rate = RATE
        frame.pts = self._pts
        frame.time_base = fractions.Fraction(1, RATE)
        self._pts += SAMPLES
        return frame

    def stop(self):
        self.pending.clear()
        super().stop()


class DirectionPipe:
    """One inbound WebRTC source -> provider -> opposite translated track."""
    def __init__(self, provider: StreamDirection, output: PCMOutputTrack):
        self.provider = provider
        self.output = output
        self.resampler = AudioResampler(format="s16", layout="mono", rate=RATE)
        self.pending = bytearray()
        self.frames_in = 0
        self.bytes_in = 0
        self.bytes_out = 0

    async def push(self, track):
        while True:
            frame = await track.recv()
            for resampled in self.resampler.resample(frame):
                pcm = resampled.to_ndarray().astype("<i2", copy=False).tobytes()
                self.pending.extend(pcm)
                if len(self.pending) > MAX_PENDING:
                    raise RuntimeError("Input buffer exceeded")
                while len(self.pending) >= FRAME_BYTES:
                    chunk = bytes(self.pending[:FRAME_BYTES])
                    del self.pending[:FRAME_BYTES]
                    await asyncio.wait_for(self.provider.append(chunk), timeout=3)
                    self.frames_in += 1
                    self.bytes_in += len(chunk)

    async def pull(self):
        async for event in self.provider.events():
            if event.get("type") == "audio":
                pcm = event.get("pcm")
                self.output.enqueue(pcm)
                self.bytes_out += len(pcm)
        # Unexpected upstream termination: no silent indefinite connection.
        raise RuntimeError("Provider ended")


class TwoLegBridge:
    """One business call + agent call, represented by two isolated WebRTC legs.

    Admission/consent is deliberately local-only; no API or network signaller.
    Both provider objects must be independently supplied, and approved before
    negotiation. Failure/termination aborts both and clears buffers.
    """
    def __init__(self, a_to_b: StreamDirection, b_to_a: StreamDirection, *,
                 consent_a: bool, consent_b: bool):
        if consent_a is not True or consent_b is not True:
            raise PermissionError("Both call participants must consent")
        if a_to_b is b_to_a:
            raise ValueError("Independent direction sessions required")
        self.pcs = [peer(), peer()]
        self.outputs = [PCMOutputTrack(), PCMOutputTrack()]
        self.pipes = [DirectionPipe(a_to_b, self.outputs[1]),
                      DirectionPipe(b_to_a, self.outputs[0])]
        self.tasks: set[asyncio.Task] = set()
        self.closed = False
        self.closed_event = asyncio.Event()
        self.ready = asyncio.Event()
        self._accepted = set()
        self._answered = set()
        self._tracks = set()
        self._abort_task = None
        self._close_task = None
        self.cleanup_timeouts = 0
        self.failure = None
        for side, pc in enumerate(self.pcs):
            @pc.on("track")
            def on_track(track, side=side):
                if self.closed or track.kind != "audio" or side in self._tracks:
                    track.stop()
                    self.fail("Unexpected inbound track")
                    return
                self._tracks.add(side)
                self.spawn(self._push_when_ready(side, track))
            @pc.on("connectionstatechange")
            async def on_state(pc=pc):
                if pc.connectionState in {"failed", "closed", "disconnected"} and not self.closed:
                    self.fail("Peer disconnected")
                else:
                    self._maybe_ready()

    def _maybe_ready(self):
        if (not self.closed and not self.ready.is_set() and len(self._answered) == 2
                and all(pc.connectionState == "connected" for pc in self.pcs)):
            for p in self.pipes:
                self.spawn(p.pull())
            self.ready.set()

    async def _push_when_ready(self, side, track):
        # Drain and discard pre-admission media, never submit it to a provider.
        while not self.ready.is_set() and not self.closed:
            await track.recv()
        if not self.closed:
            await self.pipes[side].push(track)

    async def _admission(self):
        try:
            await asyncio.wait_for(self.ready.wait(), timeout=ADMISSION_TIMEOUT)
        except asyncio.TimeoutError:
            self.fail("Second leg did not connect")
        # Keep task running until call expiry; task completion is a fail-closed signal.
        await asyncio.sleep(MAX_DURATION)
        self.fail("Call expired")

    def fail(self, reason):
        if not self.closed and self._abort_task is None:
            self.failure = reason
            self._abort_task = asyncio.create_task(self.close())

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        def done(t):
            self.tasks.discard(t)
            if not t.cancelled():
                t.exception()  # retrieve safely, never print provider contents
            if not self.closed and not t.cancelled():
                # Do not export exception contents, which may include audio.
                self.fail("Media/provider task ended")
        task.add_done_callback(done)

    async def answer(self, side, offer):
        if self.closed or side not in (0, 1) or side in self._accepted:
            raise RuntimeError("Invalid or duplicate local offer")
        if offer.type != "offer":
            raise ValueError("Invalid offer")
        validate_local_sdp(offer)
        if not self._accepted:
            self.spawn(self._admission())
        self._accepted.add(side)
        pc = self.pcs[side]
        try:
            await pc.setRemoteDescription(offer)
            pc.addTrack(self.outputs[side])
            opus_only(pc)
            await asyncio.wait_for(pc.setLocalDescription(await pc.createAnswer()), 10)
            self._answered.add(side)
            self._maybe_ready()
            return pc.localDescription
        except (Exception, asyncio.CancelledError):
            await self.close()
            raise

    async def _bounded_cleanup(self, awaitables):
        # asyncio.wait, unlike wait_for, does not wait forever for cancellation
        # cooperation from a defective provider. Any survivor is a failed cleanup,
        # not a successful release of that provider's remote resources.
        tasks = {asyncio.ensure_future(a) for a in awaitables}
        if not tasks:
            return
        done, pending = await asyncio.wait(tasks, timeout=CLOSE_TIMEOUT)
        for t in done:
            if not t.cancelled():
                t.exception()
        self.cleanup_timeouts += len(pending)
        for t in pending:
            t.cancel()
            t.add_done_callback(lambda x: x.exception() if not x.cancelled() else None)

    async def _close(self):
        try:
            for p in self.pipes:
                p.pending.clear()
            for output in self.outputs:
                output.stop()
            tasks = list(self.tasks)
            for task in tasks:
                task.cancel()
            await self._bounded_cleanup(tasks)
            await self._bounded_cleanup([
                *(p.provider.abort() for p in self.pipes),
                *(pc.close() for pc in self.pcs)
            ])
        finally:
            self.closed_event.set()

    async def close(self):
        if self._close_task is None:
            self.closed = True
            self.ready.set()
            self._close_task = asyncio.create_task(self._close())
        # A caller cancelling answer()/close() cannot cancel the cleanup worker.
        await asyncio.shield(self._close_task)
