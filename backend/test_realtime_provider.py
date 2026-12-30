"""Offline protocol conformance tests. No live OpenAI requests, no customer data."""
import asyncio
import base64
import json
import os
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

from websockets.asyncio.server import serve

import realtime_provider as rp


@asynccontextmanager
async def fixture(handler):
    async with serve(handler, "127.0.0.1", 0, compression=None) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1/realtime/translations?model={rp.MODEL}"
        with patch.object(rp, "_URL", url):
            yield


def session(language=None, transcription=None):
    return {"id": "sess_fixture", "type": "translation", "model": rp.MODEL,
            "audio": {"output": {"language": language}, "input": {"transcription": transcription}}}


async def handshake(ws, *, language_override=None):
    await ws.send(json.dumps({"type": "session.created", "session": session()}))
    update = json.loads(await ws.recv())
    assert update["type"] == "session.update"
    audio = update["session"]["audio"]
    language = audio["output"]["language"]
    await ws.send(json.dumps({"type": "session.updated",
                              "session": session(language_override or language, audio["input"]["transcription"])}))
    return language, audio


ENV = {
    "REALTIME_PROVIDER": "openai",
    "ALLOW_CLOUD_REALTIME": "1",
    "REALTIME_OPENAI_API_KEY": "test-fixture-only",
    "ALLOW_REALTIME_SOURCE_TRANSCRIPT": "0",
}


class RealtimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, ENV)
        self.env.start()
        self.addCleanup(self.env.stop)

    async def test_disabled_and_consent_and_validation_do_not_connect(self):
        with patch.object(rp, "_connect") as connect:
            with patch.dict(os.environ, {"ALLOW_CLOUD_REALTIME": "0"}):
                self.assertFalse(rp.configured())
                with self.assertRaisesRegex(rp.RealtimeProviderError, "disabled"):
                    await rp.open_direction("en", consent=True, participant_id="one")
            with self.assertRaisesRegex(rp.RealtimeProviderError, "Both participants"):
                await rp.open_direction("en", consent=False, participant_id="one")
            with self.assertRaisesRegex(rp.RealtimeProviderError, "Unsupported"):
                await rp.open_direction("th", consent=True, participant_id="one")
            with self.assertRaisesRegex(rp.RealtimeProviderError, "transcription disabled"):
                await rp.open_direction("en", consent=True, participant_id="one", source_transcript=True)
            connect.assert_not_called()

    async def test_two_continuous_directions_with_actual_ws_and_final_drain(self):
        received = []
        secret_ids = set()

        async def upstream(ws):
            self.assertEqual(ws.request.headers["Authorization"], "Bearer test-fixture-only")
            safety_id = ws.request.headers["OpenAI-Safety-Identifier"]
            self.assertRegex(safety_id, r"^[0-9a-f]{64}$")
            secret_ids.add(safety_id)
            language, audio = await handshake(ws)
            self.assertIsNone(audio["input"]["transcription"])
            count = 0
            while True:
                data = json.loads(await ws.recv())
                if data["type"] == "session.close":
                    await ws.send(json.dumps({"type": "session.output_transcript.delta", "delta": "✓"}))
                    await ws.send(json.dumps({"type": "session.closed"}))
                    return
                self.assertEqual(data["type"], "session.input_audio_buffer.append")
                pcm = base64.b64decode(data["audio"], validate=True)
                received.append((language, pcm))
                count += 1
                # Emit before close and before the next input frame: true streaming protocol.
                await ws.send(json.dumps({"type": "session.output_audio.delta",
                                          "delta": base64.b64encode(b"\x01\x00" if language == "en" else b"\x02\x00").decode(),
                                          "sample_rate": 24000, "channels": 1, "format": "pcm16"}))
                await ws.send(json.dumps({"type": "session.output_transcript.delta", "delta": language + str(count), "elapsed_ms": 200}))

        async def run_direction(language, identity, pcm):
            direction = await rp.open_direction(language, consent=True, participant_id=identity)
            iterator = direction.events()
            try:
                for count in (1, 2):
                    await direction.append(pcm)
                    self.assertEqual((await asyncio.wait_for(anext(iterator), 2))["type"], "audio")
                    self.assertEqual((await asyncio.wait_for(anext(iterator), 2))["delta"], language + str(count))
                await direction.finish()
                with self.assertRaisesRegex(rp.RealtimeProviderError, "closed"):
                    await direction.append(pcm)
                self.assertEqual((await anext(iterator))["delta"], "✓")
                with self.assertRaises(StopAsyncIteration):
                    await anext(iterator)
            finally:
                await iterator.aclose()
                await direction.abort()

        async with fixture(upstream):
            await asyncio.gather(run_direction("en", "speaker-A", b"\x11\x00"),
                                 run_direction("zh", "speaker-B", b"\x22\x00"))
        self.assertEqual(len(secret_ids), 2)
        self.assertEqual(received.count(("en", b"\x11\x00")), 2)
        self.assertEqual(received.count(("zh", b"\x22\x00")), 2)
        self.assertEqual(rp._leases, 0)

    async def test_failed_handshake_and_bad_audio_never_releases_data(self):
        async def wrong_language(ws):
            await handshake(ws, language_override="es")
            await ws.wait_closed()
        async with fixture(wrong_language):
            with self.assertRaisesRegex(rp.RealtimeProviderError, "incorrect language"):
                await rp.open_direction("en", consent=True, participant_id="one")
        self.assertEqual(rp._leases, 0)

        async def wrong_pcm(ws):
            await handshake(ws)
            await ws.recv()
            await ws.send(json.dumps({"type": "session.output_audio.delta", "delta": "AQ=="}))
            await ws.wait_closed()
        async with fixture(wrong_pcm):
            direction = await rp.open_direction("zh", consent=True, participant_id="one")
            with self.assertRaisesRegex(rp.RealtimeProviderError, "Invalid PCM16"):
                await direction.append(b"x")
            await direction.append(b"\x00\x00")
            with self.assertRaisesRegex(rp.RealtimeProviderError, "Invalid translated audio"):
                await anext(direction.events())
        self.assertEqual(rp._leases, 0)

    async def test_cancel_terminates_transport_and_capacity_fails_closed(self):
        closed = asyncio.Event()
        async def upstream(ws):
            await handshake(ws)
            await ws.wait_closed()
            closed.set()
        async with fixture(upstream):
            with patch.object(rp, "MAX_ACTIVE_DIRECTIONS", 1):
                direction = await rp.open_direction("en", consent=True, participant_id="a")
                with self.assertRaisesRegex(rp.RealtimeProviderError, "capacity"):
                    await rp.open_direction("zh", consent=True, participant_id="b")
                await direction.abort()
                await asyncio.wait_for(closed.wait(), 2)
                with self.assertRaises(rp.RealtimeProviderError):
                    await direction.append(b"\0\0")
        self.assertEqual(rp._leases, 0)

    async def test_provider_error_body_is_not_echoed(self):
        async def reject(ws):
            await ws.send(json.dumps({
                "type": "error", "error": {"message": "SECRET AUDIO OR API KEY"}
            }))
        async with fixture(reject):
            with self.assertRaisesRegex(rp.RealtimeProviderError, "^Realtime provider rejected the session$"):
                await rp.open_direction("zh", consent=True, participant_id="one")
        self.assertEqual(rp._leases, 0)

    async def test_provider_redirect_is_not_followed_with_credential(self):
        hits = []
        async def redirected(ws):
            hits.append(ws.request.headers.get("Authorization"))
        async with serve(redirected, "127.0.0.1", 0) as destination:
            target = f"ws://127.0.0.1:{destination.sockets[0].getsockname()[1]}/other"
            def redirect(connection, request):
                response = connection.respond(307, "redirect")
                response.headers["Location"] = target
                return response
            async def unused(ws):
                self.fail("redirect response was incorrectly upgraded")
            async with serve(unused, "127.0.0.1", 0, process_request=redirect) as server:
                url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/original"
                with patch.object(rp, "_URL", url):
                    with self.assertRaisesRegex(rp.RealtimeProviderError, "connection failed"):
                        await rp.open_direction("en", consent=True, participant_id="one")
        self.assertEqual(hits, [])
        self.assertEqual(rp._leases, 0)

    async def test_drain_timeout_and_expiry(self):
        async def ignore_close(ws):
            await handshake(ws)
            await ws.wait_closed()
        async with fixture(ignore_close):
            with patch.object(rp, "_DRAIN_TIMEOUT", 0.03):
                direction = await rp.open_direction("en", consent=True, participant_id="one")
                await direction.finish()
                with self.assertRaisesRegex(rp.RealtimeProviderError, "timed out"):
                    await anext(direction.events())
            with patch.object(rp, "MAX_DURATION", 0.03):
                direction = await rp.open_direction("en", consent=True, participant_id="one")
                await asyncio.sleep(0.1)
                self.assertTrue(direction._closed)
        self.assertEqual(rp._leases, 0)


if __name__ == "__main__":
    unittest.main()
