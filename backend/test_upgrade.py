"""Offline regression checks, using synthetic inputs only."""
import os
import unittest
from unittest.mock import patch, Mock
from fastapi.testclient import TestClient
from engines import TranslationRouter, TranslationResult
from asr import ASRRouter, ASRResult
import app

class Tests(unittest.TestCase):
    def test_privacy_default_no_network(self):
        with patch.dict(os.environ, {"ZHIPUAI_API_KEY":"fake","GROQ_API_KEY":"fake","LIBRETRANSLATE_URL":"https://untrusted.invalid","TRANSLATE_MODE":"local_only","ASR_MODE":"privacy_first","ALLOW_CLOUD_TRANSLATION":"1","ALLOW_CLOUD_ASR":"1","TRUST_LIBRETRANSLATE":"0","TRUST_ASR_SELFHOST":"0","ASR_LOCAL":"0","ASR_DEMO":"0"},clear=True),patch("httpx.Client",side_effect=AssertionError("unexpected network")) as network:
            router=TranslationRouter()
            self.assertEqual(router.detect("hello"),"")
            self.assertFalse(router.translate("hello","en","zh").ok)
            self.assertFalse(ASRRouter().transcribe(b"x").ok)
            network.assert_not_called()
    def test_explicit_local_only_no_cloud_fallback(self):
        with patch.dict(os.environ, {"TRANSLATE_MODE":"privacy_first","TRUST_LIBRETRANSLATE":"1"},clear=True):
            r=TranslationRouter();r.fallback.translate=Mock(return_value=TranslationResult("","libre",False));r.primary.translate=Mock(side_effect=AssertionError)
            self.assertFalse(r.translate("hello","en","zh").ok);r.primary.translate.assert_not_called()
    def test_api_guards_and_shell(self):
        with patch.object(app,"TOKEN","test-token"),patch.object(app.router,"translate",return_value=TranslationResult("你好","mock",True)):
            client=TestClient(app.app);h={"Authorization":"Bearer test-token"}
            self.assertEqual(client.post("/api/translate",json={"text":"hi"}).status_code,401)
            self.assertEqual(client.post("/api/translate",json={"text":"hi"},headers=h).json()["text"],"你好")
            self.assertEqual(client.post("/api/translate",json={"text":"x"*10001},headers=h).status_code,422)
            self.assertEqual(client.get("/api/t?text=private",headers=h).status_code,410)
            self.assertEqual(client.post("/api/t",json={"text":"hi"},headers=h).text,"你好")
            self.assertEqual(client.get("/m").status_code,200)
            self.assertEqual(client.get("/manifest.webmanifest").json()["start_url"],"/m")
            for path in ["/sw.js","/mobile-assets/app.js","/mobile-assets/app.css","/mobile-assets/icon-192.png","/mobile-assets/icon-512.png"]:
                self.assertEqual(client.get(path).status_code,200,path)
    def test_dns_rebinding_and_cross_origin(self):
        with patch.object(app,"TOKEN",""),patch.dict(os.environ,{"HOST":"127.0.0.1","CORS_ORIGINS":""},clear=True):
            client=TestClient(app.app,base_url="http://127.0.0.1",client=("127.0.0.1",1234))
            for headers in [{"Host":"evil.invalid","Origin":"http://evil.invalid"},{"Origin":"https://evil.invalid"},{"Origin":"null"}]:
                response=client.post("/api/transcribe/upload",content=b"x",headers=headers)
                self.assertEqual(response.status_code,403)
    def test_bad_language_no_processing(self):
        with patch.object(app,"TOKEN","test-token"),patch.object(app.asr_router,"transcribe",side_effect=AssertionError),patch.object(app.router,"translate",side_effect=AssertionError):
            client=TestClient(app.app);h={"Authorization":"Bearer test-token"}
            self.assertEqual(client.post("/api/transcribe/upload?target=NOPE",content=b"x",headers=h).status_code,400)
            self.assertEqual(client.post("/api/phrases/translate",json={"text":"x","target":"NOPE"},headers=h).status_code,400)
            self.assertEqual(client.post("/api/translate",json={"text":"x"},headers={"Authorization":"Bearer café".encode("latin-1")}).status_code,401)
    def test_plain_failed_translation_no_echo(self):
        with patch.object(app,"TOKEN","test-token"),patch.object(app.asr_router,"transcribe",return_value=ASRResult("original","mock",True)),patch.object(app.router,"translate",return_value=TranslationResult("SYNTHETIC_UNTRANSLATED","failed",False)):
            r=TestClient(app.app).post("/api/transcribe/upload?plain=1",content=b"x",headers={"Authorization":"Bearer test-token"})
            self.assertEqual(r.status_code,503);self.assertNotIn("SYNTHETIC_UNTRANSLATED",r.text)
    def test_voice_failed_translation(self):
        with patch.object(app,"TOKEN","test-token"),patch.object(app.asr_router,"transcribe",return_value=ASRResult("source","mock",True)),patch.object(app.router,"translate",return_value=TranslationResult("","failed",False)):
            r=TestClient(app.app).post("/api/transcribe",json={"audio":"eA==","target":"zh"},headers={"Authorization":"Bearer test-token"}).json()
            self.assertFalse(r["translate_ok"]);self.assertEqual(r["translated"],"")

if __name__=="__main__":unittest.main()
