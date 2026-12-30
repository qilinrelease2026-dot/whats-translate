"""Single-listener security and HTTP tests using synthetic WAV and stub engines."""
import io, wave, unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import app as gateway
from asr import ASRResult
from engines import TranslationResult

TOKEN="fixture-listen-token"
ORIGIN="http://127.0.0.1:8765"
HEADERS={"Authorization":"Bearer "+TOKEN,"Origin":ORIGIN,"Content-Type":"audio/wav"}
def wave_fixture():
    out=io.BytesIO()
    with wave.open(out,"wb") as w:
        w.setparams((1,2,16000,0,"NONE","not compressed"));w.writeframes(b"\x01\x00"*8000)
    return out.getvalue()
class ListenTests(unittest.TestCase):
    def setUp(self):
        self.patchers=[patch.object(gateway,"TOKEN",TOKEN),patch.object(gateway.asr_router,"allow_cloud",False),patch.object(gateway.router,"allow_cloud",False),patch.object(gateway.asr_router,"configured",return_value=["fixture"]),patch.object(gateway.router.local_phrase,"supported",return_value=True),patch.object(gateway.asr_router,"transcribe",return_value=ASRResult("Hello","fixture",True)),patch.object(gateway.router,"translate",return_value=TranslationResult("你好","fixture",True))]
        for p in self.patchers:p.start()
        self.client=TestClient(gateway.app,base_url=ORIGIN,client=("127.0.0.1",40000))
        self.url="/api/listen/phrase?source=en&target=zh"
    def tearDown(self):
        self.client.close()
        for p in reversed(self.patchers):p.stop()
    def test_status_only(self):
        r=self.client.get("/api/listen/status")
        self.assertEqual(r.json(),{"configured":True,"gateway_token_required":True,"cloud_blocked":False})
        self.assertNotIn(TOKEN,r.text)
        self.assertEqual(r.headers.get("Cache-Control"),"no-store")
    def test_success(self):
        r=self.client.post(self.url,headers=HEADERS,content=wave_fixture());self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json(),{"ok":True,"text":"Hello","translated":"你好","translate_ok":True,"speech_language":{"status":"selected","code":"en","confidence":None}})
    def test_auth_and_origin(self):
        for change,status in [({"Authorization":""},401),({"Origin":"http://evil.invalid"},403),({"Content-Type":"application/octet-stream"},415)]:
            r=self.client.post(self.url,headers={**HEADERS,**change},content=wave_fixture());self.assertEqual(r.status_code,status,r.text)
        gateway.asr_router.transcribe.assert_not_called()
    def test_cloud_rejects_even_configured(self):
        gateway.asr_router.allow_cloud=True
        self.assertEqual(self.client.post(self.url,headers=HEADERS,content=wave_fixture()).status_code,503)
        gateway.asr_router.transcribe.assert_not_called()
    def test_invalid_audio_and_large(self):
        self.assertEqual(self.client.post(self.url,headers=HEADERS,content=b"x").status_code,400)
        self.assertEqual(self.client.post(self.url,headers=HEADERS,content=b"x"*(gateway.MAX_WAV+1)).status_code,413)
    def test_demo_not_shown(self):
        gateway.asr_router.transcribe.return_value=ASRResult("demo","demo",True)
        self.assertFalse(self.client.post(self.url,headers=HEADERS,content=wave_fixture()).json()["ok"])
        gateway.router.translate.assert_not_called()
    def test_failed_translation_keeps_original(self):
        gateway.router.translate.return_value=TranslationResult("Hello","fixture",False)
        self.assertEqual(self.client.post(self.url,headers=HEADERS,content=wave_fixture()).json(),{"ok":True,"text":"Hello","translated":"","translate_ok":False,"speech_language":{"status":"selected","code":"en","confidence":None}})
    def test_auto_language_reported_or_unknown(self):
        gateway.asr_router.configured.return_value=["local"]
        gateway.asr_router.transcribe.return_value=ASRResult("Hello","local",True,"","en",0.95)
        url="/api/listen/phrase?source=&target=zh"
        r=self.client.post(url,headers=HEADERS,content=wave_fixture())
        self.assertEqual(r.json()["speech_language"],{"status":"detected","code":"en","confidence":0.95})
        gateway.router.translate.assert_called_once_with("Hello","en","zh")
        gateway.router.translate.reset_mock()
        gateway.asr_router.transcribe.return_value=ASRResult("Hello","local",True,"","en",0.2)
        r=self.client.post(url,headers=HEADERS,content=wave_fixture())
        self.assertEqual(r.json()["speech_language"],{"status":"unknown","code":None,"confidence":0.2})
        self.assertFalse(r.json()["translate_ok"])
        self.assertEqual(r.json()["text"],"Hello")
        gateway.router.translate.assert_not_called()
if __name__=="__main__":unittest.main()
