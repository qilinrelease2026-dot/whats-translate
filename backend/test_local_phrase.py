"""Safety checks and opt-in real offline voice benchmark. No network/model downloads."""
import argparse
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from local_phrase import LocalPhraseMT, LocalVoskEngine


class LocalPhraseTests(unittest.TestCase):
    def test_disabled_without_explicit_model_roots(self):
        with patch.dict(os.environ, {"LOCAL_VOSK_ROOT": "", "LOCAL_MT_ROOT": ""}):
            self.assertFalse(LocalVoskEngine().available())
            self.assertFalse(LocalVoskEngine().transcribe(b"", lang="en").ok)
            self.assertFalse(LocalPhraseMT().translate("hello", "en", "zh").ok)

    def test_unsupported_lang_and_pair(self):
        with patch.dict(os.environ, {"LOCAL_VOSK_ROOT": "/not-installed", "LOCAL_MT_ROOT": "/not-installed"}):
            self.assertFalse(LocalVoskEngine().transcribe(b"x", lang="../../en").ok)
            self.assertFalse(LocalPhraseMT().translate("hello", "auto", "zh").ok)
            self.assertFalse(LocalPhraseMT().translate("hello", "en", "de").ok)
            self.assertFalse(LocalPhraseMT().translate("x" * 501, "en", "zh").ok)

    def test_missing_models_fail_closed(self):
        with patch.dict(os.environ, {"LOCAL_VOSK_ROOT": "/not-installed", "LOCAL_MT_ROOT": "/not-installed"}):
            self.assertFalse(LocalVoskEngine().available())
            self.assertFalse(LocalPhraseMT().supported("en", "zh"))
            self.assertEqual(LocalPhraseMT().translate("hello", "en", "zh").text, "")

    def test_audio_cap(self):
        with patch.dict(os.environ, {"LOCAL_VOSK_ROOT": "/not-installed"}):
            self.assertEqual(LocalVoskEngine().transcribe(bytes(970001), lang="en").error, "audio too long")


def real_benchmark(espeak, data_path="", repetitions=2):
    """Generate synthetic bilingual WAVs, infer actual ASR and MT, render output with eSpeak.
    Measurements are per phrase after capture and include first-load delays where applicable.
    Recorded outputs are explicitly not human/WhatsApp calls.
    """
    import vosk
    vosk.SetLogLevel(-1)
    engine, translator = LocalVoskEngine(), LocalPhraseMT()
    if not engine.available() or not all(translator.supported(a, b) for a, b in [("en", "zh"), ("zh", "en")]):
        raise SystemExit("Set LOCAL_VOSK_ROOT and LOCAL_MT_ROOT to preinstalled model directories")
    voice = {"zh": "cmn", "en": "en-us"}
    cases = [
        ("en", "zh", "Hello. How much does this product cost?"),
        ("zh", "en", "您好，请问这个产品多少钱？"),
        ("en", "zh", "Thank you very much."),
        ("zh", "en", "非常感谢您的帮助。"),
    ]
    result = []
    with tempfile.TemporaryDirectory(prefix="wt-local-test-") as tmp:
        for rep in range(repetitions):
            for index, (source, target, sentence) in enumerate(cases):
                directory = Path(tmp)
                raw, wav, output = (directory / f"{key}-{index}.wav" for key in ("raw", "input", "translated"))
                cmd = [espeak]
                if data_path:
                    cmd.append("--path=" + data_path)
                subprocess.run(cmd + ["-v", voice[source], "-s", "150", "-w", str(raw), sentence],
                               check=True, timeout=15, capture_output=True)
                subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw),
                                "-ac", "1", "-ar", "16000", str(wav)], check=True, timeout=15)
                with wave.open(str(wav), "rb") as stream:
                    duration = stream.getnframes() / stream.getframerate()
                start = time.perf_counter()
                recognized = engine.transcribe(wav.read_bytes(), lang=source)
                asr_seconds = time.perf_counter() - start
                start = time.perf_counter()
                translate = translator.translate(recognized.text, source, target)
                mt_seconds = time.perf_counter() - start
                exact_input = translator.translate(sentence, source, target)
                if not (recognized.ok and translate.ok and exact_input.ok):
                    raise RuntimeError(f"Actual inference failed for fixture {index}")
                start = time.perf_counter()
                subprocess.run(cmd + ["-v", voice[target], "-s", "150", "-w", str(output), translate.text],
                               check=True, timeout=15, capture_output=True)
                tts_seconds = time.perf_counter() - start
                with wave.open(str(output), "rb") as stream:
                    samples = stream.getnframes()
                assert samples > 0
                row = dict(repetition=rep, source=source, target=target, expected_source=sentence,
                           recognized=recognized.text, translated=translate.text,
                           text_only_translation=exact_input.text, input_seconds=round(duration, 3),
                           asr_seconds=round(asr_seconds, 3), mt_seconds=round(mt_seconds, 3),
                           tts_seconds=round(tts_seconds, 3), output_samples=samples)
                print(json.dumps(row, ensure_ascii=False), flush=True)
                result.append(row)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--real-voice-benchmark", action="store_true")
    parser.add_argument("--espeak", default="espeak-ng")
    parser.add_argument("--espeak-data", default="")
    parser.add_argument("--repetitions", type=int, default=2)
    args = parser.parse_args()
    if args.real_voice_benchmark:
        real_benchmark(args.espeak, args.espeak_data, max(1, min(args.repetitions, 3)))
    else:
        unittest.main(argv=[__file__])
