import unittest
from types import SimpleNamespace
from language_region import (SpeechLanguage, asr_result_language, speech_language,
    region_from_authorized_caller_id, region_from_calling_code, provider_asr_metadata)
try:
    import phonenumbers
except ImportError:
    phonenumbers = None

class MetadataTests(unittest.TestCase):
    def test_auto_actual_language(self):
        for code in ("zh","en"):
            result=SimpleNamespace(ok=True,engine="local",reported_language=code,language_confidence=.9)
            self.assertEqual(asr_result_language(result).as_json(),{"status":"detected","code":code,"confidence":.9})
    def test_manual_is_not_detection(self):
        result=SimpleNamespace(ok=True,engine="local",reported_language="zh",language_confidence=.999)
        self.assertEqual(asr_result_language(result,"en").as_json(),{"status":"selected","code":"en","confidence":None})
        self.assertEqual(provider_asr_metadata({"language":"zh","language_probability":1},"en"),(None,None))
    def test_missing_metadata_and_failed_or_demo(self):
        self.assertEqual(asr_result_language(SimpleNamespace(ok=True,engine="local",text="Hello")).status,"unknown")
        for engine,ok in (("demo",True),("failed",False),("local",False),("",True)):
            self.assertEqual(asr_result_language(SimpleNamespace(ok=ok,engine=engine,reported_language="en",language_confidence=.99)).as_json(),SpeechLanguage().as_json())
    def test_low_confidence_fails_closed(self):
        for p in (0,.49):
            self.assertEqual(speech_language(reported="en", confidence=p,engine="local").as_json(),{"status":"unknown","code":None,"confidence":p})
    def test_provider_real_metadata_only(self):
        self.assertEqual(provider_asr_metadata({"language":"English","language_probability":.8}),( "en",.8))
        self.assertEqual(provider_asr_metadata({"language":"zh-Hans-CN","language_confidence":.88}),("zh",.88))
        self.assertEqual(provider_asr_metadata({"text":"中文", "confidence":.99}), (None,None))
        self.assertEqual(provider_asr_metadata({"language":"en","confidence":.99}),("en",None))
        self.assertEqual(provider_asr_metadata({"language":"not a language"}),(None,None))
    def test_bad_confidence_is_not_displayed(self):
        for value in (-1,2,float("nan"),float("inf"),True,"100",None):
            self.assertIsNone(speech_language(reported="en", confidence=value,engine="local").confidence)
    def test_single_region(self):
        self.assertEqual(region_from_calling_code("+86").as_json(),{"status":"single","calling_code":"+86","region_codes":["CN"]})
        self.assertEqual(region_from_calling_code("+81").region_codes,("JP",))
    def test_shared_country_codes(self):
        for code in ("+1","+7","+44","+61"):
            r=region_from_calling_code(code); self.assertEqual(r.status,"shared"); self.assertGreater(len(r.region_codes),1)
        self.assertEqual(set(region_from_calling_code("+7").region_codes),{"RU","KZ"})
        self.assertIn("US",region_from_calling_code("+1").region_codes); self.assertIn("CA",region_from_calling_code("+1").region_codes)
    def test_unknown_and_invalid(self):
        self.assertEqual(region_from_calling_code("").status,"unknown")
        for code in ("+0","+999","+1234","+１２","86","  +86 ","+1-202","<script>"):
            self.assertEqual(region_from_calling_code(code).status,"invalid",code)
    def test_non_geo_prefix(self):
        self.assertEqual(region_from_calling_code("+800").as_json(),{"status":"non_geographic","calling_code":"+800","region_codes":[]})
    @unittest.skipIf(phonenumbers is None, 'optional authorized E.164 parser dependency not installed')
    def test_authorized_caller_only_and_shared_stays_shared(self):
        # libphonenumber synthetic NANP examples in reserved fictional 555-01xx range only.
        synthetic = phonenumbers.example_number("US")
        self.assertTrue(str(synthetic.national_number)[3:8] == "55501")
        example = phonenumbers.format_number(synthetic,phonenumbers.PhoneNumberFormat.E164)
        self.assertEqual(region_from_authorized_caller_id(example).status,"unknown")
        result = region_from_authorized_caller_id(example,authorized=True)
        self.assertEqual(result.status,"shared")
        self.assertEqual(result.calling_code,"+1")
        self.assertNotIn(example,str(result))
        self.assertEqual(region_from_authorized_caller_id(example[1:],authorized=True),result)
        self.assertEqual(region_from_authorized_caller_id("+123",authorized=True).status,"invalid")
        self.assertEqual(region_from_authorized_caller_id("+999123456789",authorized=True).status,"invalid")
if __name__ == "__main__":
    unittest.main()
