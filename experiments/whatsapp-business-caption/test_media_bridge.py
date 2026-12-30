"""Deterministic two-way Opus test, no internet call or external provider."""
import asyncio
import fractions
import json
import time

import numpy as np
from unittest.mock import patch
import media_bridge
from av import AudioFrame, AudioResampler
from aiortc import AudioStreamTrack, RTCSessionDescription
from media_bridge import TwoLegBridge, peer, opus_only, RATE, SAMPLES, FRAME_BYTES, PCMOutputTrack

def tone(freq, samples, index=0, rate=RATE):
    t = (np.arange(samples) + index) / rate
    return (10000 * np.sin(2 * np.pi * freq * t)).astype("<i2")

def peak(pcm, rate=RATE):
    raw = np.asarray(pcm, dtype=float).ravel()
    if np.max(np.abs(raw)) < 300:
        return 0
    spectrum = np.abs(np.fft.rfft(raw * np.hanning(len(raw))))
    spectrum[0] = 0
    return np.argmax(spectrum) * rate / len(raw)

class SourceTone(AudioStreamTrack):
    def __init__(self, hz):
        super().__init__()
        self.hz = hz
        self._pts = 0
        self._started = None

    async def recv(self):
        if self._started is None:
            self._started = time.monotonic()
        await asyncio.sleep(max(0, self._started + self._pts / RATE - time.monotonic()))
        frame = AudioFrame.from_ndarray(tone(self.hz, SAMPLES, self._pts).reshape(1, -1),
                                        format="s16", layout="mono")
        frame.sample_rate = RATE
        frame.pts = self._pts
        frame.time_base = fractions.Fraction(1, RATE)
        self._pts += SAMPLES
        return frame

class ToneFixture:
    """Recognizes a synthetic marker frequency and generates different marker.
    This is not actual speech translation and gives zero semantic evidence.
    """
    def __init__(self, expect, output):
        self.expect, self.output = expect, output
        self.queue = asyncio.Queue(maxsize=16)
        self.received = []
        self.count = 0
        self.pos = 0
        self.closed = False
        self.first_input = None
        self.first_output = None

    async def append(self, pcm):
        assert len(pcm) == FRAME_BYTES
        hz = peak(np.frombuffer(pcm, "<i2"))
        if abs(hz - self.expect) <= 50:
            self.received.append(float(hz))
            if self.first_input is None:
                self.first_input = time.monotonic()
            # Marker only if incoming decoded audio matches the intended speaker.
            data = tone(self.output, SAMPLES, self.pos).tobytes()
            self.pos += SAMPLES
            self.count += 1
            await self.queue.put({"type": "audio", "pcm": data})

    async def events(self):
        while not self.closed:
            event = await self.queue.get()
            if self.first_output is None:
                self.first_output = time.monotonic()
            if event is None:
                return
            yield event

    async def abort(self):
        self.closed = True
        while not self.queue.empty():
            self.queue.get_nowait()
        self.queue.put_nowait(None)

async def negotiate(client, bridge, side, source):
    received = asyncio.Future()
    @client.on("track")
    def track(t):
        if not received.done():
            received.set_result(t)
    client.addTrack(source)
    opus_only(client)
    await client.setLocalDescription(await client.createOffer())
    answer = await bridge.answer(side, client.localDescription)
    assert "opus/48000" in answer.sdp.lower()
    await client.setRemoteDescription(answer)
    return await asyncio.wait_for(received, 5)

async def decode_marker(track, expect, reject):
    resampler = AudioResampler(format="s16", layout="mono", rate=RATE)
    found = []
    start = time.monotonic()
    while len(found) < 8:
        frame = await asyncio.wait_for(track.recv(), timeout=5)
        for item in resampler.resample(frame):
            hz = peak(item.to_ndarray())
            if hz == 0:
                continue
            assert all(abs(hz - f) > 50 for f in reject), f"unexpected source or other-leg tone {hz}"
            if abs(hz - expect) <= 50:
                found.append(float(hz))
        if time.monotonic() - start > 10:
            raise RuntimeError("Translated marker not received")
    return found, time.monotonic()

async def integration():
    ab, ba = ToneFixture(400, 800), ToneFixture(600, 1000)
    try:
        TwoLegBridge(ab, ba, consent_a=True, consent_b=False)
    except PermissionError:
        pass
    else:
        raise AssertionError("consent gate failed")
    try:
        TwoLegBridge(ab, ab, consent_a=True, consent_b=True)
    except ValueError:
        pass
    else:
        raise AssertionError("duplicate provider allowed")
    bridge = TwoLegBridge(ab, ba, consent_a=True, consent_b=True)
    a, b = peer(), peer()
    begin = time.monotonic()
    try:
        ra, rb = await asyncio.gather(
            negotiate(a, bridge, 0, SourceTone(400)),
            negotiate(b, bridge, 1, SourceTone(600)))
        (rx_a, done_a), (rx_b, done_b) = await asyncio.wait_for(asyncio.gather(
            decode_marker(ra, 1000, [400, 600, 800]),
            decode_marker(rb, 800, [400, 600, 1000])), 15)
        assert a.connectionState == b.connectionState == "connected"
        assert all(pc.connectionState == "connected" for pc in bridge.pcs)
        assert ab.count >= 8 and ba.count >= 8
        assert all(p.bytes_in > 0 and p.bytes_out > 0 for p in bridge.pipes)
        stats = []
        for index, pc in enumerate(bridge.pcs):
            report = await pc.getStats()
            for item in report.values():
                if item.type == "transport":
                    assert item.dtlsState == "connected"
                    assert item.packetsSent > 0 and item.packetsReceived > 0
                    stats.append({"leg": index, "DTLS": item.dtlsState,
                                  "packets_sent": item.packetsSent, "packets_received": item.packetsReceived})
        assert len(stats) == 2
        print(json.dumps({"kind": "synthetic-tone-fixture", "codec": "Opus/48000",
            "a_input_Hz": ab.received[:8], "b_input_Hz": ba.received[:8],
            "a_received_Hz": rx_a, "b_received_Hz": rx_b,
            "a_receive_8_frames_elapsed_ms": round((done_a - begin)*1000),
            "b_receive_8_frames_elapsed_ms": round((done_b - begin)*1000),
            "webrtc_stats": stats, "direction_buffers": [
                {"bytes_in": p.bytes_in, "bytes_out": p.bytes_out} for p in bridge.pipes]}))
    finally:
        await bridge.close()
        await a.close()
        await b.close()
    assert ab.closed and ba.closed
    assert all(p.connectionState == "closed" for p in bridge.pcs)
    assert all(not t.pending and t.readyState == "ended" for t in bridge.outputs)
    assert not bridge.tasks
    t = PCMOutputTrack()
    try:
        t.enqueue(b"\x00" * (FRAME_BYTES * 60))
    except RuntimeError:
        pass
    else:
        raise AssertionError("unbounded output accepted")
    finally:
        t.stop()
    print("PASS: real bidirectional RTP/DTLS/SRTP Opus route; directional isolation; consent, separate sessions, buffer bound, shutdown")

class BadFixture(ToneFixture):
    async def append(self, pcm):
        # Fail while actually consuming a decoded inbound media frame.
        await self.queue.put({"type": "audio", "pcm": b"\x01"})

async def failure_regression():
    ab, ba = BadFixture(400, 800), ToneFixture(600, 1000)
    bridge = TwoLegBridge(ab, ba, consent_a=True, consent_b=True)
    a, b = peer(), peer()
    try:
        a.addTrack(SourceTone(400))
        opus_only(a)
        await a.setLocalDescription(await a.createOffer())
        offer = a.localDescription
        bad_offer = RTCSessionDescription(sdp=offer.sdp.replace("127.0.0.1", "192.0.2.10"), type="offer")
        try:
            await bridge.answer(0, bad_offer)
        except ValueError:
            pass
        else:
            raise AssertionError("External ICE candidate accepted")
        bad_connection = RTCSessionDescription(
            sdp=offer.sdp.replace("c=IN IP4 127.0.0.1", "c=IN IP4 192.0.2.10"), type="offer")
        try:
            await bridge.answer(0, bad_connection)
        except ValueError:
            pass
        else:
            raise AssertionError("External SDP connection accepted")
        answer = await bridge.answer(0, offer)
        try:
            await bridge.answer(0, offer)
        except RuntimeError:
            pass
        else:
            raise AssertionError("Duplicate offer accepted")
        await a.setRemoteDescription(answer)
        await negotiate(b, bridge, 1, SourceTone(600))
        await asyncio.wait_for(bridge.closed_event.wait(), 10)
        assert bridge.failure == "Media/provider task ended"
        assert ab.closed and ba.closed
        assert all(pc.connectionState == "closed" for pc in bridge.pcs)
        assert all(not t.pending for t in bridge.outputs)
    finally:
        await bridge.close()
        await a.close()
        await b.close()
    print("PASS: non-loopback/duplicate SDP denied; corrupt provider output aborts both legs and clears PCM")

async def admission_regression():
    ab, ba = ToneFixture(400, 800), ToneFixture(600, 1000)
    bridge = TwoLegBridge(ab, ba, consent_a=True, consent_b=True)
    a, b = peer(), peer()
    try:
        # Both answer SDPs, but leg B never sets its remote answer and never connects.
        # Test timeout is shortened, production default is 15 seconds.
        with patch.object(media_bridge, "ADMISSION_TIMEOUT", 3):
            await negotiate(a, bridge, 0, SourceTone(400))
            b.addTrack(SourceTone(600))
            opus_only(b)
            await b.setLocalDescription(await b.createOffer())
            await bridge.answer(1, b.localDescription)
            assert len(bridge._answered) == 2
            assert bridge.pcs[1].connectionState != "connected"
            await asyncio.sleep(.3)
            assert ab.count == ba.count == 0
            assert not bridge.ready.is_set()
            await asyncio.wait_for(bridge.closed_event.wait(), 5)
            assert bridge.failure == "Second leg did not connect"
            assert ab.closed and ba.closed and not bridge.tasks
    finally:
        await bridge.close()
        await a.close()
        await b.close()
    print("PASS: both SDP answered but one peer not connected; no media submitted, timeout closes")

class StalledAbortFixture(ToneFixture):
    async def abort(self):
        await asyncio.Event().wait()

async def cleanup_regression():
    ab, ba = StalledAbortFixture(400, 800), ToneFixture(600, 1000)
    bridge = TwoLegBridge(ab, ba, consent_a=True, consent_b=True)
    with patch.object(media_bridge, "CLOSE_TIMEOUT", .3):
        await asyncio.wait_for(bridge.close(), 1.5)
    assert bridge.closed_event.is_set()
    assert bridge.cleanup_timeouts == 1 and ba.closed
    assert all(pc.connectionState == "closed" for pc in bridge.pcs)
    print("PASS: stalled provider abort bounded and flagged; other provider/PCs closed")

async def cancellation_regression():
    ab, ba = ToneFixture(400, 800), ToneFixture(600, 1000)
    bridge = TwoLegBridge(ab, ba, consent_a=True, consent_b=True)
    a = peer()
    try:
        a.addTrack(SourceTone(400))
        opus_only(a)
        await a.setLocalDescription(await a.createOffer())
        waiting = asyncio.Event()
        async def stall(desc):
            waiting.set()
            await asyncio.Event().wait()
        with patch.object(bridge.pcs[0], "setRemoteDescription", stall):
            task = asyncio.create_task(bridge.answer(0, a.localDescription))
            await waiting.wait()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            else:
                raise AssertionError("Cancelled answer returned")
        await asyncio.wait_for(bridge.closed_event.wait(), 3)
        assert ab.closed and ba.closed and all(pc.connectionState == "closed" for pc in bridge.pcs)
    finally:
        await bridge.close()
        await a.close()
    print("PASS: cancelled SDP answer does not abandon cleanup")

async def main():
    await integration()
    await failure_regression()
    await admission_regression()
    await cleanup_regression()
    await cancellation_regression()

if __name__ == "__main__":
    asyncio.run(main())
