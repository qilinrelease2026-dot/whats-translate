"""语音转写引擎 —— OpenAI 兼容转录接口，多后端自动降级。

设计原则（与翻译引擎一致）：
- 音频只发往用户自己配置的转写服务，项目本身不锁死任何一家。
- Groq / OpenAI / 自托管 faster-whisper 都兼容 /v1/audio/transcriptions，
  只是 base_url 与 model 不同，所以用一套 OpenAI 兼容引擎覆盖。
- 没有任何可用服务时返回 ok=False，由界面引导"改发文字或转人工"，绝不假装听懂。
- ASR_DEMO=1 时启用演示引擎：把音频字节当文本读出，仅用于本地演示 UI 链路，
  返回 engine="demo" 明确标注，生产环境不应开启。

流水线：语音 -> ASR 出原文 -> 现有 TranslationRouter 译成目标语言。
不要用 Whisper 自带 translate（只出英文，且 turbo 不支持）。
"""
import os
import base64
import threading
from dataclasses import dataclass

import httpx

from local_phrase import LocalVoskEngine
from language_region import provider_asr_metadata


@dataclass
class ASRResult:
    text: str
    engine: str
    ok: bool
    error: str = ""
    reported_language: str | None = None
    language_confidence: float | None = None


class BaseASREngine:
    name = "base"

    def available(self) -> bool:
        return False

    def transcribe(self, audio: bytes, filename: str = "voice.ogg",
                   mime: str = "audio/ogg", lang: str = "") -> ASRResult:
        return ASRResult("", self.name, False, "not implemented")


class OpenAICompatEngine(BaseASREngine):
    """OpenAI /v1/audio/transcriptions 兼容接口。

    Groq:            base=https://api.groq.com/openai/v1  model=whisper-large-v3-turbo
    OpenAI:          base=https://api.openai.com/v1        model=gpt-4o-mini-transcribe
    自托管 faster-whisper-server: base=http://127.0.0.1:8000/v1  model=large-v3-turbo
    """

    def __init__(self, name: str, base_env: str, key_env: str,
                 model_env: str, default_base: str = "", default_model: str = ""):
        self.name = name
        self.base = os.getenv(base_env, default_base).rstrip("/")
        self.api_key = os.getenv(key_env, "")
        self.model = os.getenv(model_env, default_model)

    def available(self) -> bool:
        return bool(self.base and self.api_key and self.model)

    def transcribe(self, audio: bytes, filename: str = "voice.ogg",
                   mime: str = "audio/ogg", lang: str = "") -> ASRResult:
        if not self.available():
            return ASRResult("", self.name, False, "not configured")
        url = self.base + "/audio/transcriptions"
        files = {"file": (filename, audio, mime)}
        data = {"model": self.model}
        if lang:
            data["language"] = lang
        try:
            with httpx.Client(timeout=60) as client:
                resp = client.post(
                    url,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    files=files,
                    data=data,
                )
            if resp.status_code != 200:
                return ASRResult("", self.name, False, f"HTTP {resp.status_code}")
            payload = resp.json()
            text = (payload.get("text") or "").strip()
            if not text:
                return ASRResult("", self.name, False, "empty transcript")
            reported, confidence = provider_asr_metadata(payload, lang)
            return ASRResult(text, self.name, True, "", reported, confidence)
        except Exception as exc:  # 网络/格式错误都当失败，不假装成功
            return ASRResult("", self.name, False, type(exc).__name__)


class DemoEngine(BaseASREngine):
    """本地演示引擎：把音频字节直接当 UTF-8 文本读出。

    仅供 ASR_DEMO=1 时用演示页模拟"语音内容"，engine 明确返回 "demo"，
    界面会标注"演示转写"，不与真实识别混淆。生产环境不应开启。
    """

    name = "demo"

    def __init__(self):
        self.enabled = os.getenv("ASR_DEMO", "") == "1"

    def available(self) -> bool:
        return self.enabled

    def transcribe(self, audio: bytes, filename: str = "voice.ogg",
                   mime: str = "audio/ogg", lang: str = "") -> ASRResult:
        if not self.enabled:
            return ASRResult("", self.name, False, "not configured")
        try:
            text = audio.decode("utf-8").strip()
        except UnicodeDecodeError:
            return ASRResult("", self.name, False, "demo:non-text-audio")
        if not text:
            return ASRResult("", self.name, False, "empty transcript")
        return ASRResult(text, self.name, True, "")


class LocalWhisperEngine(BaseASREngine):
    """本地免费转写：faster-whisper，无需任何付费 key。

    ASR_LOCAL=1 启用；模型默认 tiny（约 75MB，首次自动下载），
    也可设 ASR_LOCAL_MODEL=base/small/medium 换取更高精度。
    自己用 av 解码成 16k 单声道数组，绕开 faster-whisper 与新版 av 的兼容问题。
    """

    name = "local"

    def __init__(self):
        self.enabled = os.getenv("ASR_LOCAL", "") == "1"
        self.model_name = os.getenv("ASR_LOCAL_MODEL", "tiny")
        self._model = None
        self._load_lock = threading.Lock()

    def available(self) -> bool:
        return self.enabled

    def _load(self):
        with self._load_lock:
            if self._model is None:
                from faster_whisper import WhisperModel
                self._model = WhisperModel(self.model_name, device="cpu",
                                           compute_type="int8")
            return self._model

    @staticmethod
    def _decode(audio: bytes):
        import av
        import numpy as np
        import io
        container = av.open(io.BytesIO(audio))
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        chunks = []
        for frame in container.decode(audio=0):
            for r in resampler.resample(frame):
                chunks.append(r.to_ndarray().reshape(-1))
        if not chunks:
            return None
        return np.concatenate(chunks).astype(np.float32) / 32768.0

    def transcribe(self, audio: bytes, filename: str = "voice.ogg",
                   mime: str = "audio/ogg", lang: str = "") -> ASRResult:
        if not self.enabled:
            return ASRResult("", self.name, False, "not configured")
        try:
            samples = self._decode(audio)
            if samples is None:
                return ASRResult("", self.name, False, "no audio stream")
            segments, _info = self._load().transcribe(
                samples, beam_size=5, language=lang or None)
            text = "".join(s.text for s in segments).strip()
            if not text:
                return ASRResult("", self.name, False, "empty transcript")
            reported, confidence = provider_asr_metadata({"language": getattr(_info, "language", None), "language_probability": getattr(_info, "language_probability", None)}, lang)
            return ASRResult(text, self.name, True, "", reported, confidence)
        except ImportError:
            return ASRResult("", self.name, False,
                             "faster-whisper not installed")
        except Exception as exc:
            return ASRResult("", self.name, False, type(exc).__name__)


class ASRRouter:
    def __init__(self):
        self.groq = OpenAICompatEngine(
            "groq", "GROQ_API_BASE", "GROQ_API_KEY", "GROQ_ASR_MODEL",
            "https://api.groq.com/openai/v1", "whisper-large-v3-turbo")
        self.openai = OpenAICompatEngine(
            "openai", "OPENAI_API_BASE", "OPENAI_API_KEY", "OPENAI_ASR_MODEL",
            "https://api.openai.com/v1", "gpt-4o-mini-transcribe")
        self.selfhost = OpenAICompatEngine(
            "selfhost", "ASR_BASE_URL", "ASR_KEY", "ASR_MODEL", "", "")
        self.vosk = LocalVoskEngine()  # optional preinstalled zh/en PCM WAV models
        self.local = LocalWhisperEngine()  # 免费本地，ASR_LOCAL=1 启用
        self.demo = DemoEngine()
        self.mode = os.getenv("ASR_MODE", "local_only")
        self.allow_cloud = self.mode == "api_first" and os.getenv("ALLOW_CLOUD_ASR") == "1"

    def engines(self):
        trusted = [self.selfhost] if os.getenv("TRUST_ASR_SELFHOST") == "1" else []
        offline = [self.local] + ([self.vosk] if self.vosk.available() else [])
        real = [self.groq, self.openai, self.selfhost] + offline if self.allow_cloud else offline + trusted
        return real + ([self.demo] if self.demo.enabled else [])

    def configured(self):
        """返回已配置的真实引擎名（不含 demo），供 /api/health 展示。"""
        return [e.name for e in self.engines() if e.name != "demo" and e.available()]

    def transcribe(self, audio: bytes, filename: str = "voice.ogg",
                   mime: str = "audio/ogg", lang: str = "") -> ASRResult:
        errors = []
        for engine in self.engines():
            if not engine.available():
                continue
            result = engine.transcribe(audio, filename, mime, lang)
            if result.ok:
                return result
            if result.error != "not configured":
                errors.append(f"{engine.name}:{result.error}")
        return ASRResult("", "failed", False,
                         "; ".join(errors) if errors else "no ASR engine configured")


def decode_audio(audio_b64: str) -> bytes:
    """把插件传来的 base64 音频解码；格式错误返回空串由调用方拒绝。"""
    if not audio_b64:
        return b""
    try:
        return base64.b64decode(audio_b64, validate=True)
    except Exception:
        return b""
