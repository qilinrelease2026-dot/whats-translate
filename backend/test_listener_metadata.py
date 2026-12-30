"""ASGI listener integration fixture: metadata and no-fallback semantics."""
import io,os,wave,unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
from fastapi.testclient import TestClient
import app
from asr import ASRResult

b=io.BytesIO()
with wave.open(b,"wb") as w:
    w.setparams((1,2,16000,0,"NONE","not compressed"))
    w.writeframes(b"\x10\x00"*1000)
wav=b.getvalue()
def config(pairs):
    return NS(allow_cloud=False,local_phrase=NS(supported=lambda a,b:(a,b) in pairs),fallback=NS(base=""),translate=lambda text,a,b:NS(text="mapped:"+a+"→"+b,ok=True))
class ListenerMetadata(unittest.TestCase):
    def call(self,result,source="",target="zh",engines=("local",),pairs=(("en","zh"),("zh","en")),origin="http://127.0.0.1"):
        with patch.dict(os.environ, {"LIVE_PUBLIC_ORIGIN":"","PORT":"","HOST":"127.0.0.1"}), patch.object(app,"TOKEN",""), patch.object(app, "asr_router",NS(allow_cloud=False, configured=lambda:list(engines),transcribe=lambda *args:result)),patch.object(app,"router",config(pairs)):
            with TestClient(app.app,base_url="http://127.0.0.1",client=("127.0.0.1",12345)) as c:
                return c.post("/api/listen/phrase",params={"source":source,"target":target},headers={"origin":origin,"content-type":"audio/wav"},content=wav)
    def test_auto_english(self):
        r=self.call(ASRResult("hello","local",True,"","en",.94))
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["speech_language"],{"status":"detected","code":"en","confidence":.94})
        self.assertEqual(r.json()["translated"],"mapped:en→zh")
    def test_auto_chinese(self):
        r=self.call(ASRResult("你好","local",True,"","zh",.92),target="en")
        self.assertEqual(r.json()["speech_language"]["code"],"zh")
        self.assertEqual(r.json()["translated"],"mapped:zh→en")
    def test_unknown_original_only(self):
        for result in (ASRResult("text","selfhost",True),ASRResult("text","local",True,"","en",.1)):
            r=self.call(result)
            self.assertEqual(r.json()["speech_language"]["status"],"unknown")
            self.assertEqual(r.json()["text"],"text")
            self.assertFalse(r.json()["translate_ok"])
    def test_manual_selected(self):
        r=self.call(ASRResult("hello","local",True,"","zh",1),source="en")
        self.assertEqual(r.json()["speech_language"],{"status":"selected","code":"en","confidence":None})
        self.assertEqual(r.json()["translated"],"mapped:en→zh")
    def test_unsupported_detected_no_translation(self):
        r=self.call(ASRResult("hola","local",True,"","es",.9))
        self.assertEqual(r.json()["speech_language"]["code"],"es")
        self.assertFalse(r.json()["translate_ok"])
    def test_vosk_not_auto(self):
        r=self.call(ASRResult("hello","vosk",True),engines=("vosk",))
        self.assertEqual(r.status_code,503)
    def test_cross_origin(self):
        r=self.call(ASRResult("hello","local",True,"","en",.94),origin="https://example.invalid")
        self.assertEqual(r.status_code,403)
if __name__=="__main__":
    unittest.main()
