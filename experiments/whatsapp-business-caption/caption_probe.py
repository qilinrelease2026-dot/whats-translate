"""Incoming-only WebRTC caption tap for a *local* official-business-leg fixture.

No signaling endpoints, no real Meta account, no voice output or audio injection.
The owner of the existing business media track retains its ordinary call path.
"""
from __future__ import annotations

import asyncio
from av import AudioResampler
from aiortc.contrib.media import MediaRelay
from media_bridge import RATE, FRAME_BYTES, MAX_PENDING, StreamDirection, CLOSE_TIMEOUT, MAX_DURATION


class IncomingCaptionTap:
    """Only incoming caller audio -> single provider -> authorized local captions.

    Source subscriber can be tapped without replacing the regular agent audio.
    A caller never receives provider audio or captions. The business service must
    verify viewer authorization, call/consent, privacy notice and provider scope
    before creating the tap. Here explicit bools are isolated fixture assertions,
    not a production authentication or consent mechanism.
    """
    def __init__(self, *, relay: MediaRelay, caller_audio, provider: StreamDirection,
                 viewer_authorized: bool, processing_authorized: bool):
        if viewer_authorized is not True or processing_authorized is not True:
            raise PermissionError("Caption viewer and audio processing require authorization")
        if caller_audio.kind != "audio":
            raise ValueError("Only incoming caller audio supported")
        self._track = relay.subscribe(caller_audio, buffered=False)
        self._provider = provider
        self._queue = asyncio.Queue(maxsize=32)
        self._resampler = AudioResampler(format="s16", layout="mono", rate=RATE)
        self._pcm = bytearray()
        self._tasks = []
        self._close_task = None
        self.closed = False
        self.close_event = asyncio.Event()
        self.cleanup_failed = False
        self.caption_count = 0
        self.audio_bytes = 0
        self._failure = False

    @property
    def failed(self):
        return self._failure

    def start(self):
        if self.closed or self._tasks:
            raise RuntimeError("Caption tap already used")
        self._tasks = [asyncio.create_task(self._feed()), asyncio.create_task(self._captions()),
                       asyncio.create_task(asyncio.sleep(MAX_DURATION))]
        for t in self._tasks:
            t.add_done_callback(self._ended)

    def _ended(self, task):
        if not task.cancelled():
            task.exception()  # never log upstream audio or error body
        if not self.closed:
            self._failure = True
            asyncio.create_task(self.close())

    async def _feed(self):
        while not self.closed:
            frame = await self._track.recv()
            if self.closed:
                return
            for f in self._resampler.resample(frame):
                self._pcm.extend(f.to_ndarray().astype("<i2", copy=False).tobytes())
                if len(self._pcm) > MAX_PENDING:
                    raise RuntimeError("Incoming caption PCM overflow")
                while len(self._pcm) >= FRAME_BYTES:
                    pcm = bytes(self._pcm[:FRAME_BYTES])
                    del self._pcm[:FRAME_BYTES]
                    await asyncio.wait_for(self._provider.append(pcm), timeout=3)
                    self.audio_bytes += len(pcm)

    async def _captions(self):
        async for e in self._provider.events():
            if self.closed:
                return
            if e.get("type") != "translated_text":
                # No path from provider audio back into the existing call.
                continue
            value = e.get("delta")
            if not isinstance(value, str) or len(value) > 8192:
                raise ValueError("Invalid caption delta")
            if not value:
                continue
            # A slow viewer terminates the tap, rather than growing memory.
            self._queue.put_nowait(value)
            self.caption_count += 1
        raise RuntimeError("Caption provider ended")

    async def next_caption(self):
        if self.closed:
            raise RuntimeError("Caption channel closed")
        value = await self._queue.get()
        if value is None or self.closed:
            # Wake future waiters as well.
            self._queue.put_nowait(None)
            raise RuntimeError("Caption channel closed")
        return value

    async def _bounded(self, tasks):
        tasks = set(tasks)
        if not tasks:
            return
        done, pending = await asyncio.wait(tasks, timeout=CLOSE_TIMEOUT)
        for t in done:
            if not t.cancelled() and t.exception() is not None:
                self.cleanup_failed = True
        for t in pending:
            self.cleanup_failed = True
            t.cancel()
            t.add_done_callback(lambda x: x.exception() if not x.cancelled() else None)

    async def _cleanup(self):
        try:
            # Stops only the tap subscriber, not the caller's normal audio.
            self._track.stop()
            self._pcm.clear()
            while not self._queue.empty():
                self._queue.get_nowait()
            self._queue.put_nowait(None)
            for task in self._tasks:
                task.cancel()
            await self._bounded(self._tasks)
            await self._bounded([asyncio.create_task(self._provider.abort())])
        finally:
            self.close_event.set()

    async def close(self):
        if self._close_task is None:
            self.closed = True
            self._close_task = asyncio.create_task(self._cleanup())
        await asyncio.shield(self._close_task)
