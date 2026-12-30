"""Actual loopback ASGI/WebSocket route QA with a synthetic provider (not model QA)."""
import asyncio
import base64
import json
import os
import socket
import unittest
from unittest.mock import patch

import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus, ConnectionClosed

# Import app under test, but cloud provider is disabled unless fixture env is set.
from app import app
import cloud_live
import realtime_provider as rp
from test_realtime_provider import fixture, handshake, ENV


class LiveRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env = patch.dict(os.environ, {**ENV, "GATEWAY_TOKEN": "fixture-token",
                                           "REALTIME_PUBLIC_ORIGIN": ""})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.url = f"ws://127.0.0.1:{self.port}/live-cloud/ws"
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="critical", access_log=False,
                                                    proxy_headers=False, ws_max_size=128 * 1024))
        self.server_task = asyncio.create_task(self.server.serve(sockets=[self.sock]))
        for _ in range(100):
            if self.server.started:
                break
            await asyncio.sleep(.01)
        self.assertTrue(self.server.started)

    async def asyncTearDown(self):
        self.server.should_exit = True
        await asyncio.wait_for(self.server_task, 5)
        self.sock.close()
        self.assertEqual(len(cloud_live._rooms), 0)
        self.assertEqual(cloud_live._open_sockets, 0)
        self.assertEqual(rp._leases, 0)

    def ws(self, origin=None):
        return connect(self.url, origin=origin or self.origin, proxy=None)

    @staticmethod
    async def send(ws, payload):
        await ws.send(json.dumps(payload))

    @staticmethod
    async def read(ws):
        return json.loads(await asyncio.wait_for(ws.recv(), 3))

    async def test_two_remote_participants_receive_only_other_direction_and_stop(self):
        sessions = []
        audio_seen = []
        async def upstream(ws):
            language, _ = await handshake(ws)
            sessions.append(language)
            try:
                while True:
                    event = json.loads(await ws.recv())
                    self.assertEqual(event["type"], "session.input_audio_buffer.append")
                    pcm = base64.b64decode(event["audio"], validate=True)
                    audio_seen.append((language, pcm))
                    await ws.send(json.dumps({"type": "session.output_audio.delta",
                                              "delta": base64.b64encode(pcm[::-1]).decode()}))
                    await ws.send(json.dumps({"type": "session.output_transcript.delta",
                                              "delta": language}))
            except ConnectionClosed:
                pass

        async with fixture(upstream):
            async with self.ws() as a, self.ws() as b:
                await self.send(a, {"action":"create","token":"fixture-token","language":"zh","consent":True})
                waiting = await self.read(a)
                self.assertEqual(waiting["type"], "waiting")
                self.assertEqual(sessions, [])  # no provider connection before the second consent
                await self.send(b, {"action":"join","invite":waiting["invite"],"language":"en","consent":True})
                self.assertEqual((await self.read(b))["type"],"connecting")
                self.assertEqual(await self.read(a), {"type":"ready","target":"en"})
                self.assertEqual(await self.read(b), {"type":"ready","target":"zh"})
                self.assertCountEqual(sessions, ["en","zh"])
                # A third participant cannot reuse the invite.
                async with self.ws() as c:
                    await self.send(c, {"action":"join","invite":waiting["invite"],"language":"en","consent":True})
                    self.assertEqual((await self.read(c))["type"], "error")
                # Concurrent input is carried through disjoint provider sessions.
                await asyncio.gather(a.send(b"\x01\x02"), b.send(b"\x03\x04"))
                self.assertEqual(await asyncio.wait_for(a.recv(),3), b"\x04\x03")
                self.assertEqual((await self.read(a))["delta"], "zh")
                self.assertEqual(await asyncio.wait_for(b.recv(),3), b"\x02\x01")
                self.assertEqual((await self.read(b))["delta"], "en")
                # Continued input before stop, confirming a session is not restarted per phrase.
                await a.send(b"\x05\x06")
                self.assertEqual(await asyncio.wait_for(b.recv(),3), b"\x06\x05")
                self.assertEqual((await self.read(b))["delta"], "en")
                await a.send("stop")
                self.assertEqual((await self.read(b))["type"], "ended")
                await self.assert_closed(b)
                self.assertCountEqual(audio_seen, [("en",b"\x01\x02"),("zh",b"\x03\x04"),("en",b"\x05\x06")])
        await asyncio.sleep(.1)

    async def assert_closed(self, ws):
        with self.assertRaises(ConnectionClosed):
            await asyncio.wait_for(ws.recv(),3)

    async def test_origin_token_consent_disabled_and_provider_not_called(self):
        with patch.object(rp, "_connect") as upstream:
            with self.assertRaises(InvalidStatus):
                async with self.ws("https://other.invalid"):
                    pass
            with patch.dict(os.environ, {"ALLOW_CLOUD_REALTIME":"0"}):
                with self.assertRaises(InvalidStatus):
                    async with self.ws():
                        pass
            async with self.ws() as a:
                await self.send(a, {"action":"create","token":"wrong","language":"zh","consent":True})
                self.assertEqual((await self.read(a))["type"], "error")
            async with self.ws() as a:
                await self.send(a, {"action":"create","token":"fixture-token","language":"zh","consent":False})
                self.assertEqual((await self.read(a))["type"], "error")
            async with self.ws() as a:
                await self.send(a, {"action":"create","token":"fixture-token","language":"zh","consent":True})
                waiting = await self.read(a)
                async with self.ws() as b:
                    await self.send(b, {"action":"join","invite":waiting["invite"],"language":"en","consent":False})
                    self.assertEqual((await self.read(b))["type"], "error")
                await a.send("stop")
            await asyncio.sleep(.1)
            upstream.assert_not_called()

    async def test_waiting_room_disappears_on_close(self):
        async with self.ws() as a:
            await self.send(a, {"action":"create","token":"fixture-token","language":"zh","consent":True})
            invitation = (await self.read(a))["invite"]
        await asyncio.sleep(.1)
        async with self.ws() as b:
            await self.send(b, {"action":"join","invite":invitation,"language":"en","consent":True})
            self.assertEqual((await self.read(b))["type"], "error")


class ProxyOriginTests(unittest.IsolatedAsyncioTestCase):
    async def test_wss_proxy_headers_only_from_explicitly_trusted_loopback(self):
        from starlette.websockets import WebSocket
        from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

        scope = {
            "type": "websocket", "scheme": "ws", "path": "/live-cloud/ws",
            "server": ("127.0.0.1", 8765), "query_string": b"",
            "headers": [(b"host", b"translate.example.com"),
                        (b"origin", b"https://translate.example.com"),
                        (b"x-forwarded-proto", b"https"),
                        (b"x-forwarded-for", b"203.0.113.5")],
        }
        async def receive(): return {"type": "websocket.connect"}
        async def send(msg): return None
        accepted = []
        async def check(seen, receive, send):
            accepted.append(cloud_live._origin_allowed(WebSocket(seen, receive, send)))

        with patch.dict(os.environ, {"REALTIME_PUBLIC_ORIGIN":"https://translate.example.com"}):
            # Public TLS terminator with untrusted peer: spoofed header must not help.
            await ProxyHeadersMiddleware(check,trusted_hosts="127.0.0.1,::1")(
                dict(scope,client=("203.0.113.5",4000)),receive,send)
            # Disabled forwarded processing from local connection must not help.
            await check(dict(scope,client=("127.0.0.1",4000)),receive,send)
            # Trusted loopback reverse proxy after stripping/overwriting untrusted headers.
            await ProxyHeadersMiddleware(check,trusted_hosts="127.0.0.1,::1")(
                dict(scope,client=("127.0.0.1",4000)),receive,send)
            # Directly encrypted connection needs no forward headers.
            await check(dict(scope,scheme="wss",client=("203.0.113.5",4000)),receive,send)
        self.assertEqual(accepted,[False,False,True,True])


if __name__ == "__main__":
    unittest.main()
