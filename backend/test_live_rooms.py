"""Integration and abuse regression checks for private-room entry points.

Mock engines here validate routing and cancellation only. They are not a
benchmark of real recognition/translation quality.
"""
import io
import os
import threading
import unittest
import wave
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from asr import ASRResult
from engines import TranslationResult
import app
from live_rooms import MAX_WAV, RoomHub, validate_wav

ORIGIN = {"Origin": "https://testserver"}
ADMIN = dict(ORIGIN, Authorization="Bearer room-fixture-token")


def pcm_wav(seconds=0.25, rate=16000):
    f = io.BytesIO()
    with wave.open(f, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(b"\0\0" * int(seconds * rate))
    return f.getvalue()


class RoomTests(unittest.TestCase):
    def setUp(self):
        self.stack = [
            patch.dict(os.environ, {"LIVE_PUBLIC_ORIGIN": "https://testserver"}),
            patch.object(app, "TOKEN", "room-fixture-token"),
            patch.object(app.asr_router, "allow_cloud", False),
            patch.object(app.router, "allow_cloud", False),
        ]
        for p in self.stack:
            p.start()
            self.addCleanup(p.stop)
        self.client = self.enterContext(TestClient(app.app, base_url="https://testserver"))

    def room(self):
        res = self.client.post("/api/live/rooms", json={"language": "zh", "peer_language": "en"}, headers=ADMIN)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.headers.get("cache-control"), "no-store")
        return res.json()

    def join(self, room, role):
        token = room["room_token" if role == "host" else "peer_token"]
        res = self.client.post("/api/live/rooms/" + room["room_id"] + "/join",
                               json={"token": token, "language": "zh" if role == "host" else "en"},
                               headers=ORIGIN)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.headers.get("cache-control"), "no-store")
        self.assertEqual(res.json()["role"], role)
        return res.json()["session_token"]

    def connect(self, room):
        return self.client.websocket_connect("wss://testserver/api/live/rooms/" + room["room_id"] + "/ws", headers=ORIGIN)

    def auth(self, ws, token, role):
        ws.send_json({"type": "auth", "token": token})
        msg = ws.receive_json()
        self.assertEqual(msg["type"], "ready")
        self.assertEqual(msg["role"], role)

    def phrase(self, ws, data=None):
        ws.send_json({"type": "audio_start", "mime": "audio/wav"})
        ws.send_bytes(data if data is not None else pcm_wav())
        ws.send_json({"type": "audio_end"})

    def check_presence(self, ws, count):
        msg = ws.receive_json()
        self.assertEqual(msg, {"type": "presence", "connected": count})

    def test_create_and_join_guards(self):
        body = {"language": "zh", "peer_language": "en"}
        self.assertEqual(self.client.post("/api/live/rooms", json=body, headers=ORIGIN).status_code, 401)
        self.assertEqual(self.client.post("/api/live/rooms", json=body, headers=dict(ADMIN, Origin="https://evil.invalid")).status_code, 403)
        self.assertEqual(self.client.post("/api/live/rooms", json={"language":"en","peer_language":"en"}, headers=ADMIN).status_code, 400)
        self.assertEqual(self.client.post("/api/live/rooms", content="x"*5000, headers=ADMIN).status_code, 413)
        with patch.object(app.asr_router, "allow_cloud", True):
            self.assertEqual(self.client.post("/api/live/rooms", json=body, headers=ADMIN).status_code, 503)
        room = self.room()
        path = "/api/live/rooms/" + room["room_id"] + "/join"
        self.assertEqual(self.client.post(path, json={"token": room["peer_token"], "language": "en"}, headers={"Origin": "https://evil.invalid"}).status_code, 403)
        self.assertEqual(self.client.post(path, json={"token": "x"*43, "language": "en"}, headers=ORIGIN).status_code, 403)
        self.assertEqual(self.client.post(path, json={"token": room["peer_token"], "language": "zh"}, headers=ORIGIN).status_code, 400)
        self.assertEqual(self.client.post(path, content="x"*5000, headers=ORIGIN).status_code, 413)
        self.join(room, "peer")  # invited guest does not need the administrator secret

    def test_remote_plain_http_and_ws_rejected(self):
        with TestClient(app.app, base_url="http://testserver") as insecure:
            self.assertEqual(insecure.post("/api/live/rooms", json={"language":"zh","peer_language":"en"}, headers=ADMIN).status_code,403)
            room=self.room()
            with self.assertRaises(WebSocketDisconnect):
                with insecure.websocket_connect("/api/live/rooms/"+room["room_id"]+"/ws",headers=ORIGIN):
                    pass

    def test_websocket_origin_and_single_use(self):
        room = self.room()
        token = self.join(room, "host")
        path = "/api/live/rooms/" + room["room_id"] + "/ws"
        for suffix, headers in [("", {"Origin":"https://evil.invalid"}), ("?token=not-permitted", ORIGIN), ("", {})]:
            with self.assertRaises(WebSocketDisconnect):
                with self.client.websocket_connect("wss://testserver"+path+suffix, headers=headers):
                    pass
        with self.connect(room) as ws:
            self.auth(ws, token, "host")
            self.check_presence(ws, 1)
            with self.connect(room) as duplicate:
                duplicate.send_json({"type":"auth","token":token})
                with self.assertRaises(WebSocketDisconnect):
                    duplicate.receive_json()
            self.assertEqual(self.client.post(path.replace("/ws","/join"), json={"token":room["room_token"],"language":"zh"},headers=ORIGIN).status_code,409)
            # Without a peer, do not even start recording/processing at server.
            with patch.object(app.asr_router, "transcribe", side_effect=AssertionError("unexpected ASR")) as asr:
                ws.send_json({"type":"audio_start","mime":"audio/wav"})
                self.assertEqual(ws.receive_json()["type"],"error")
                self.assertEqual(ws.receive_json()["type"],"idle")
                asr.assert_not_called()
        with self.connect(room) as stale:
            stale.send_json({"type":"auth","token":token})
            with self.assertRaises(WebSocketDisconnect):
                stale.receive_json()

    def test_two_directions_and_isolated_room(self):
        room = self.room()
        other = self.room()
        host_token, peer_token = self.join(room, "host"), self.join(room, "peer")
        stranger = self.join(other, "host")

        def asr(audio, filename, mime, lang):
            self.assertEqual(audio, pcm_wav())
            self.assertEqual((filename,mime),("phrase.wav","audio/wav"))
            return ASRResult("中文测试" if lang=="zh" else "English test","fixture",True)
        def translate(text, source, target):
            self.assertIn((source,target), [("zh","en"),("en","zh")])
            return TranslationResult("English translation" if target=="en" else "中文译文","fixture",True)

        with patch.object(app.asr_router, "transcribe", side_effect=asr), patch.object(app.router, "translate", side_effect=translate):
            with self.connect(other) as alien, self.connect(room) as host, self.connect(room) as peer:
                self.auth(alien, stranger, "host")
                self.check_presence(alien,1)
                self.auth(host,host_token,"host")
                self.check_presence(host,1)
                self.auth(peer,peer_token,"peer")
                self.check_presence(host,2)
                self.check_presence(peer,2)
                # Both directions may be submitted before either has completed.
                self.phrase(host)
                self.phrase(peer)
                results = {}
                for ws, role in [(host,"host"),(peer,"peer")]:
                    events = [ws.receive_json() for _ in range(4)]
                    self.assertCountEqual([e["type"] for e in events],["processing","translation","translation","idle"])
                    results[role] = {e["direction"]:e for e in events if e["type"]=="translation"}
                self.assertEqual(results["host"]["outgoing"]["translated_text"],"English translation")
                self.assertEqual(results["peer"]["incoming"]["source_language"],"zh")
                self.assertEqual(results["host"]["incoming"]["translated_text"],"中文译文")
                self.assertEqual(results["peer"]["outgoing"]["language"],"zh")
                alien.send_json({"type":"ping"})
                self.assertEqual(alien.receive_json(),{"type":"pong"})

    def test_reject_bad_audio_and_demo(self):
        room=self.room()
        host_token,peer_token=self.join(room,"host"),self.join(room,"peer")
        with self.connect(room) as host,self.connect(room) as peer:
            self.auth(host,host_token,"host")
            self.check_presence(host,1)
            self.auth(peer,peer_token,"peer")
            self.check_presence(host,2)
            self.check_presence(peer,2)
            with patch.object(app.asr_router,"transcribe",side_effect=AssertionError("invalid audio reached ASR")) as asr:
                self.phrase(host,b"not wav")
                self.assertEqual(host.receive_json()["type"],"error")
                self.assertEqual(host.receive_json()["type"],"idle")
                asr.assert_not_called()
            # A fresh phrase may be sent after the rate guard interval.
            threading.Event().wait(0.22)
            with patch.object(app.asr_router,"transcribe",return_value=ASRResult("don't relay","demo",True)),patch.object(app.router,"translate",side_effect=AssertionError("demo reached translation")) as tr:
                self.phrase(host)
                self.assertEqual(host.receive_json()["type"],"processing")
                self.assertEqual(host.receive_json()["type"],"error")
                self.assertEqual(host.receive_json()["type"],"idle")
                tr.assert_not_called()
                peer.send_json({"type":"ping"})
                self.assertEqual(peer.receive_json(),{"type":"pong"})

    def test_cancel_drops_late_translation(self):
        room=self.room()
        host_token,peer_token=self.join(room,"host"),self.join(room,"peer")
        started,release=threading.Event(),threading.Event()
        def blocked(*args):
            started.set()
            release.wait(3)
            return ASRResult("private fixture", "fixture", True)
        with patch.object(app.asr_router,"transcribe",side_effect=blocked),patch.object(app.router,"translate",side_effect=AssertionError("cancelled speech reached translation")) as translator:
            with self.connect(room) as host,self.connect(room) as peer:
                self.auth(host,host_token,"host")
                self.check_presence(host,1)
                self.auth(peer,peer_token,"peer")
                self.check_presence(host,2)
                self.check_presence(peer,2)
                self.phrase(host)
                self.assertEqual(host.receive_json()["type"],"processing")
                self.assertTrue(started.wait(2))
                host.send_json({"type":"cancel"})
                host.send_json({"type":"ping"})
                self.assertEqual(host.receive_json(),{"type":"pong"})
                release.set()
                self.assertEqual(host.receive_json()["type"],"idle")
                peer.send_json({"type":"ping"})
                self.assertEqual(peer.receive_json(),{"type":"pong"})
                translator.assert_not_called()

    def test_optional_local_engine_precedes_network_fallback(self):
        from asr import ASRRouter
        from engines import TranslationRouter
        with patch.dict(os.environ, {"ASR_MODE":"local_only","TRANSLATE_MODE":"local_only"},clear=True):
            ar, tr = ASRRouter(), TranslationRouter()
            with patch.object(ar.vosk,"available",return_value=True), patch.object(ar.vosk,"transcribe",return_value=ASRResult("fixture", "vosk", True)), patch.object(ar.groq,"transcribe",side_effect=AssertionError("unexpected cloud")):
                self.assertEqual(ar.transcribe(pcm_wav(),"phrase.wav","audio/wav","en").engine,"vosk")
            with patch.object(tr.local_phrase,"supported",return_value=True), patch.object(tr.local_phrase,"translate",return_value=TranslationResult("fixture","local_argos",True)), patch.object(tr.primary,"translate",side_effect=AssertionError("unexpected cloud")):
                self.assertEqual(tr.translate("fixture","en","zh").engine,"local_argos")

    def test_wav_limits_and_room_expiry(self):
        self.assertEqual(validate_wav(pcm_wav()),pcm_wav())
        for data in [b"", b"broken", pcm_wav(9), pcm_wav(rate=44100), pcm_wav()[:-1], b"x"*(MAX_WAV+1)]:
            with self.assertRaises(ValueError):
                validate_wav(data)
        hub=RoomHub(lambda:None,lambda:None)
        new=hub.create("zh","en")
        hub.rooms[new["room_id"]].expires=0
        self.assertIsNone(hub.room(new["room_id"]))


if __name__ == "__main__":
    unittest.main()
