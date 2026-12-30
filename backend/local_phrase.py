"""Optional, network-free phrase engines; only preinstalled, operator-selected model files.

Vosk: presegmented PCM WAV input; not a continuously connected recognizer here.
Argos 1.9 bilingual model format: direct CTranslate2 + SentencePiece inference.
No automatic model download, no provider fallback, no external API.
"""
import io
import json
import os
import threading
import wave
from pathlib import Path

ASR_MODELS = {"en": "vosk-model-small-en-us-0.15", "zh": "vosk-model-small-cn-0.22"}
MT_MODELS = {("en", "zh"): "translate-en_zh-1_9", ("zh", "en"): "translate-zh_en-1_9"}


class LocalVoskEngine:
    name = "vosk"

    def __init__(self):
        self.root = os.getenv("LOCAL_VOSK_ROOT", "").strip()
        self._models = {}
        self._load_lock = threading.Lock()

    def available(self):
        return bool(self.root and any((Path(self.root) / p / "am" / "final.mdl").is_file()
                                      for p in ASR_MODELS.values()))

    def _model(self, lang):
        with self._load_lock:
            if lang not in self._models:
                import vosk
                path = Path(self.root) / ASR_MODELS[lang]
                if not (path / "am" / "final.mdl").is_file():
                    raise FileNotFoundError("model missing")
                self._models[lang] = vosk.Model(model_path=str(path))
            return self._models[lang]

    def transcribe(self, audio, filename="phrase.wav", mime="audio/wav", lang=""):
        from asr import ASRResult
        if not self.root or lang not in ASR_MODELS:
            return ASRResult("", self.name, False, "not configured or unsupported source")
        if len(audio) > 32_000 * 30 + 10_000:
            return ASRResult("", self.name, False, "audio too long")
        try:
            import vosk
            with wave.open(io.BytesIO(audio), "rb") as wav:
                if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, 16000, "NONE"):
                    return ASRResult("", self.name, False, "requires 16kHz mono PCM16 WAV")
                if not 0 < wav.getnframes() <= 16000 * 30:
                    return ASRResult("", self.name, False, "invalid audio duration")
                rec = vosk.KaldiRecognizer(self._model(lang), 16000)
                parts = []
                while chunk := wav.readframes(1600):
                    if rec.AcceptWaveform(chunk):
                        parts.append(json.loads(rec.Result()).get("text", ""))
                parts.append(json.loads(rec.FinalResult()).get("text", ""))
            result = " ".join(part for part in parts if part).strip()
            if lang == "zh":
                # Vosk separates Han words with spaces. Keep spaces only around
                # non-Han tokens (e.g. English model names and order numbers).
                import re
                result = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", result)
            return ASRResult(result, self.name, bool(result), "" if result else "empty transcript")
        except Exception as exc:
            return ASRResult("", self.name, False, type(exc).__name__)


class LocalPhraseMT:
    name = "local_argos"

    def __init__(self):
        self.root = os.getenv("LOCAL_MT_ROOT", "").strip()
        self._models = {}
        self._lock = threading.Lock()

    def supported(self, source, target):
        model = MT_MODELS.get((source, target))
        if not (self.root and model):
            return False
        path = Path(self.root) / model
        return (path / "model" / "model.bin").is_file() and (path / "sentencepiece.model").is_file()

    def _model(self, source, target):
        pair = (source, target)
        with self._lock:
            if pair not in self._models:
                import ctranslate2
                import sentencepiece
                path = Path(self.root) / MT_MODELS[pair]
                token = sentencepiece.SentencePieceProcessor(model_file=str(path / "sentencepiece.model"))
                translator = ctranslate2.Translator(str(path / "model"), device="cpu",
                                                    compute_type="int8", inter_threads=1, intra_threads=2)
                self._models[pair] = token, translator
            return self._models[pair]

    def translate(self, text, source, target):
        from engines import TranslationResult
        if not text or not text.strip():
            return TranslationResult("", self.name, False, "empty")
        if len(text) > 500 or not self.supported(source, target):
            return TranslationResult("", self.name, False, "unavailable pair or phrase too long")
        try:
            token, translator = self._model(source, target)
            tokens = token.encode(text.strip(), out_type=str)
            if not tokens or len(tokens) > 256:
                return TranslationResult("", self.name, False, "phrase too long")
            translated = translator.translate_batch([tokens], beam_size=4, replace_unknowns=True,
                                                    max_decoding_length=256, length_penalty=.2)
            out = token.decode(translated[0].hypotheses[0]).replace("▁", " ").strip()
            return TranslationResult(out, self.name, bool(out), "" if out else "empty translation")
        except Exception as exc:
            return TranslationResult("", self.name, False, type(exc).__name__)
