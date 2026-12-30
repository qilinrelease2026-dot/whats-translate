"""Local caller's existing media unchanged; captions emitted only on business side."""
import asyncio
import json
import time

import numpy as np
from aiortc.contrib.media import MediaRelay
from av import AudioResampler

from media_bridge import peer, opus_only, FRAME_BYTES, RATE
from caption_probe import IncomingCaptionTap
from test_media_bridge import SourceTone, peak, tone, SAMPLES


class TextFixture:
    def __init__(self):
        self.queue = asyncio.Queue(maxsize=8)
        self.received = []
        self.closed = False
        self.emitted = False

    async def append(self, pcm):
        assert len(pcm) == FRAME_BYTES
        hz = peak(np.frombuffer(pcm, "<i2"))
        if not hz:
            return
        assert abs(hz-400) <= 50, "wrong speaker leaked to caption provider"
        self.received.append(float(hz))
        if len(self.received) >= 4 and not self.emitted:
            self.emitted = True
            # Deliberately emits a distinct audio marker; probe must discard it.
            await self.queue.put({"type":"audio", "pcm":tone(1000,SAMPLES).tobytes()})
            await self.queue.put({"type":"translated_text","delta":"测试：仅业务坐席可见的中文字幕"})

    async def events(self):
        while not self.closed:
            e = await self.queue.get()
            if e is None:
                break
            yield e

    async def abort(self):
        self.closed = True
        while not self.queue.empty():
            self.queue.get_nowait()
        self.queue.put_nowait(None)


async def check_audio(track, hz, wrong, count=12):
    resampler = AudioResampler(format="s16",layout="mono",rate=RATE)
    values=[]
    while len(values) < count:
        frame = await asyncio.wait_for(track.recv(), 3)
        for f in resampler.resample(frame):
            p = peak(f.to_ndarray())
            if p:
                assert all(abs(p-w)>50 for w in wrong), p
                assert abs(p-hz)<=50, p
                values.append(float(p))
    return values


async def main():
    caller,business = peer(),peer()
    remote = asyncio.Future()
    incoming = asyncio.Future()
    caller.on("track",lambda track: remote.set_result(track))
    business.on("track",lambda track: incoming.set_result(track))
    engine = TextFixture()
    tap = None
    normal = None
    try:
        caller.addTrack(SourceTone(400))
        opus_only(caller)
        await caller.setLocalDescription(await caller.createOffer())
        await business.setRemoteDescription(caller.localDescription)
        business.addTrack(SourceTone(700))  # existing local agent audio, not synthesized translation
        opus_only(business)
        await business.setLocalDescription(await business.createAnswer())
        await caller.setRemoteDescription(business.localDescription)
        raw_call_audio, agent_audio_at_caller = await asyncio.gather(incoming,remote)
        relay = MediaRelay()
        normal = relay.subscribe(raw_call_audio,buffered=False)
        try:
            IncomingCaptionTap(relay=relay,caller_audio=raw_call_audio,provider=engine,
                viewer_authorized=False,processing_authorized=True)
        except PermissionError:
            pass
        else:
            raise AssertionError("Unapproved viewer could tap the call")
        end = time.monotonic()+5
        while business.connectionState!="connected" or caller.connectionState!="connected":
            if time.monotonic()>end:
                raise RuntimeError("DTLS connection not established")
            await asyncio.sleep(.03)
        tap = IncomingCaptionTap(relay=relay,caller_audio=raw_call_audio,provider=engine,
                viewer_authorized=True,processing_authorized=True)
        start=time.monotonic()
        tap.start()
        caption, raw_at_agent, raw_at_caller = await asyncio.wait_for(asyncio.gather(
            tap.next_caption(), check_audio(normal,400,[700,1000]),
            check_audio(agent_audio_at_caller,700,[400,1000],count=30)),10)
        assert caption == "测试：仅业务坐席可见的中文字幕"
        assert engine.emitted and tap.audio_bytes > 0
        await tap.close()
        assert engine.closed and not tap.cleanup_failed
        # Caption viewing can stop without ending/injecting into original voice call.
        more_a, more_b = await asyncio.wait_for(asyncio.gather(
            check_audio(normal,400,[700,1000],count=5),
            check_audio(agent_audio_at_caller,700,[400,1000],count=5)),5)
        assert caller.connectionState==business.connectionState=="connected"
        print(json.dumps({"caption":caption,"caller_hz":raw_at_agent[:5],
            "agent_hz":raw_at_caller[:5],"provider_only_caller_hz":engine.received[:5],
            "caption_audio_bytes":tap.audio_bytes,"continued_original_media_after_stop":True,
            "fixture_end_to_end_elapsed_ms":round((time.monotonic()-start)*1000)},ensure_ascii=False))
        print("PASS: real Opus incoming-only caption; unauthorized viewer denied; provider audio NOT injected; original call remains after caption stop")
    finally:
        if tap:
            await tap.close()
        if normal:
            normal.stop()
        await asyncio.gather(caller.close(),business.close(),return_exceptions=True)

if __name__=="__main__":
    asyncio.run(main())
