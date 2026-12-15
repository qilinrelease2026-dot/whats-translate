"""翻译引擎抽象层 —— 主流 API 保质量 + 自托管降级兜底。

策略（可在 .env 配置，不写死）：
1. 主引擎 GLM（glm-4-flash 等）：外贸主流语种质量高，复用智谱 Key。
2. 降级引擎 LibreTranslate：自托管（数据不出本地）或公共实例，覆盖冷门语种、
   隐私敏感场景，以及主引擎失败/限流时的兜底。
3. 都不行则原样返回 + ok=False，由调用方决定提示，绝不假装翻译成功。

语种支持由引擎自己声明（supported_languages()），路由层不硬编码哪几种语言——
新增语种只要在 languages.py 加一行，引擎提示词与接口自动跟上。
"""
import logging
import os
import re
import time
from dataclasses import dataclass

import httpx

from languages import BY_CODE, lang_name

logger = logging.getLogger(__name__)


@dataclass
class TranslationResult:
    text: str          # 译文（失败时为原文）
    engine: str        # 实际使用的引擎名
    ok: bool           # 是否真的翻译了
    error: str = ""    # 失败原因（只记类型/状态码，不记 Key/正文）


class BaseEngine:
    name = "base"

    def translate(self, text: str, source: str, target: str) -> TranslationResult:
        raise NotImplementedError

    def supported(self, source: str, target: str) -> bool:
        return True


# ---------------- 字符脚本检测（无 Key 也能用，零依赖）----------------
_SCRIPTS = [
    ("han", re.compile(r"[\u4e00-\u9fff]")),
    ("cyrillic", re.compile(r"[\u0400-\u052f]")),
    ("arabic", re.compile(r"[\u0600-\u06ff]")),
    ("hebrew", re.compile(r"[\u0590-\u05ff]")),
    ("devanagari", re.compile(r"[\u0900-\u097f]")),
    ("bengali", re.compile(r"[\u0980-\u09ff]")),
    ("thai", re.compile(r"[\u0e00-\u0e7f]")),
    ("japanese", re.compile(r"[\u3040-\u30ff]")),  # 假名（汉字另算）
    ("korean", re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")),
    ("greek", re.compile(r"[\u0370-\u03ff]")),
    ("latin", re.compile(r"[A-Za-z\u00c0-\u024f]")),
]


def detect_by_script(text: str) -> str:
    """按字符脚本猜语种，返回语言码或空串（拉丁语系无法细分时返回空）。"""
    s = text or ""
    counts = []
    for script, pattern in _SCRIPTS:
        n = len(pattern.findall(s))
        if n:
            counts.append((n, script))
    if not counts:
        return ""
    counts.sort(reverse=True)
    script = counts[0][1]
    if script == "han":
        return "zh"
    if script == "cyrillic":
        return "ru"
    if script == "arabic":
        return "ar"
    if script == "hebrew":
        return "he"
    if script == "devanagari":
        return "hi"
    if script == "bengali":
        return "bn"
    if script == "thai":
        return "th"
    if script == "japanese":
        return "ja"
    if script == "korean":
        return "ko"
    if script == "greek":
        return "el"
    # 拉丁语系细分不了，返回空，交给 GLM 或让调用方指定
    return ""


# ---------------- GLM 引擎 ----------------
class GLMEngine(BaseEngine):
    name = "glm"

    def __init__(self):
        self.api_key = os.getenv("ZHIPUAI_API_KEY", "")
        self.base = os.getenv("GLM_API_BASE", "https://open.bigmodel.cn/api/paas/v4")
        self.model = os.getenv("LLM_MODEL", "glm-4-flash")
        self.min_interval = float(os.getenv("GLM_MIN_INTERVAL", "0.25"))
        self._last = 0.0

    def _throttle(self):
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    def translate(self, text: str, source: str, target: str) -> TranslationResult:
        if not text or not text.strip():
            return TranslationResult(text, self.name, False, "empty")
        if not self.api_key:
            return TranslationResult(text, self.name, False, "no_key")
        src = source or "auto"
        tgt_name = lang_name(target, english=True) or target
        system = (
            "You are a professional translator for cross-border e-commerce customer service. "
            f"Translate the user's message into {tgt_name}. "
            "Rules: output ONLY the translation, no explanation, no quotes, no pinyin. "
            "Keep order numbers, tracking numbers, prices, currencies, URLs, product SKUs and "
            "people's names EXACTLY as written. Use natural, polite business tone. "
            "Preserve line breaks."
        )
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": text},
            ],
            "temperature": 0.1,
        }
        try:
            with httpx.Client(timeout=20) as client:
                for attempt in range(3):
                    self._throttle()
                    try:
                        resp = client.post(
                            f"{self.base}/chat/completions",
                            headers={"Authorization": f"Bearer {self.api_key}"},
                            json=payload,
                        )
                        resp.raise_for_status()
                        out = resp.json()["choices"][0]["message"]["content"].strip()
                        if len(out) >= 2 and out[0] == out[-1] and out[0] in ('"', "'", "«"):
                            out = out[1:-1].strip()
                        return TranslationResult(out or text, self.name, bool(out))
                    except httpx.HTTPStatusError as exc:
                        code = exc.response.status_code
                        if code in (429, 500, 502, 503, 504) and attempt < 2:
                            time.sleep(0.6 * (attempt + 1))
                            continue
                        return TranslationResult(text, self.name, False, f"HTTP {code}")
                    except (httpx.TimeoutException, httpx.NetworkError) as exc:
                        if attempt < 2:
                            time.sleep(0.4 * (attempt + 1))
                            continue
                        return TranslationResult(text, self.name, False, type(exc).__name__)
        except Exception as exc:  # pragma: no cover
            return TranslationResult(text, self.name, False, type(exc).__name__)

    def detect(self, text: str) -> str:
        """用 GLM 检测语种，返回语言码或空串。"""
        if not self.api_key or not text or not text.strip():
            return ""
        system = (
            "Identify the language of the user's text. Reply with ONLY an ISO 639-1 "
            "language code (e.g. en, zh, ru, es, ar). No explanation."
        )
        try:
            with httpx.Client(timeout=15) as client:
                self._throttle()
                resp = client.post(
                    f"{self.base}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={"model": self.model, "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": text[:500]},
                    ], "temperature": 0},
                )
                resp.raise_for_status()
                code = resp.json()["choices"][0]["message"]["content"].strip().lower()
                code = re.sub(r"[^a-z-]", "", code).split("-")[0]
                return code if code in BY_CODE else ""
        except Exception as exc:
            logger.warning("GLM detect failed: %s", type(exc).__name__)
            return ""


# ---------------- LibreTranslate 引擎（自托管 / 公共实例）----------------
class LibreEngine(BaseEngine):
    name = "libretranslate"

    def __init__(self):
        self.base = os.getenv("LIBRETRANSLATE_URL", "").rstrip("/")
        self.key = os.getenv("LIBRETRANSLATE_KEY", "")

    def translate(self, text: str, source: str, target: str) -> TranslationResult:
        if not text or not text.strip():
            return TranslationResult(text, self.name, False, "empty")
        if not self.base:
            return TranslationResult(text, self.name, False, "not_configured")
        body = {"q": text, "source": source or "auto", "target": target, "format": "text"}
        if self.key:
            body["api_key"] = self.key
        try:
            with httpx.Client(timeout=30) as client:
                resp = client.post(f"{self.base}/translate", json=body)
                resp.raise_for_status()
                out = resp.json().get("translatedText", "")
                return TranslationResult(out or text, self.name, bool(out))
        except httpx.HTTPStatusError as exc:
            return TranslationResult(text, self.name, False, f"HTTP {exc.response.status_code}")
        except Exception as exc:
            return TranslationResult(text, self.name, False, type(exc).__name__)

    def languages(self):
        if not self.base:
            return []
        try:
            with httpx.Client(timeout=10) as client:
                resp = client.get(f"{self.base}/languages")
                resp.raise_for_status()
                return [x.get("code") for x in resp.json()]
        except Exception:
            return []


class MyMemoryEngine(BaseEngine):
    """免费无 key 的在线兜底：MyMemory 公共翻译接口。

    匿名可用（约 5000 字符/天/IP），无需注册。默认启用，让线上部署在没有
    任何 key 时也能翻译。文本会发往 MyMemory——隐私敏感场景请用自托管
    LibreTranslate 或把 TRANSLATE_FREE=0 关闭本引擎。
    """
    name = "mymemory"

    # 项目语种码 -> MyMemory langpair 码
    _PAIR = {
        "zh": "zh-CN", "en": "en", "ru": "ru", "es": "es", "fr": "fr",
        "de": "de", "ja": "ja", "ko": "ko", "ar": "ar", "pt": "pt",
        "it": "it", "nl": "nl", "pl": "pl", "tr": "tr", "vi": "vi",
        "th": "th", "id": "id", "hi": "hi", "he": "he", "uk": "uk",
        "cs": "cs", "sv": "sv", "da": "da", "fi": "fi", "no": "no",
        "ro": "ro", "el": "el", "hu": "hu", "bg": "bg", "fa": "fa",
        "ur": "ur", "bn": "bn", "ta": "ta", "te": "te", "ms": "ms",
    }

    def __init__(self):
        self.enabled = os.getenv("TRANSLATE_FREE", "1") != "0"
        self.endpoint = os.getenv(
            "MYMEMORY_URL", "https://api.mymemory.translated.net/get")
        # 用一个邮箱做额度标识：MyMemory 匿名额度按出口 IP 算（共享 IP 易 429），
        # 带 de=邮箱 后额度按邮箱算，更高且不受共享 IP 影响。可用 | 分隔多个轮换。
        _default_email = "whatstranslate.opensource@proton.me"  # 内置额度标识，可被 .env 覆盖
        raw = os.getenv("MYMEMORY_EMAIL", _default_email)
        self.emails = [e.strip() for e in raw.split("|")
                       if e.strip() and "@" in e]
        self._email_idx = 0

    def translate(self, text: str, source: str, target: str) -> TranslationResult:
        if not text or not text.strip():
            return TranslationResult(text, self.name, False, "empty")
        if not self.enabled:
            return TranslationResult(text, self.name, False, "disabled")
        src = self._PAIR.get(source or "", "auto")
        tgt = self._PAIR.get(target, target)
        if src == tgt:
            return TranslationResult(text, self.name, False, "noop")
        pair = f"{src}|{tgt}"
        # 有邮箱就从当前游标开始轮换，逐个试到成功；没有邮箱就匿名试一次
        candidates = []
        if self.emails:
            n = len(self.emails)
            candidates = [self.emails[(self._email_idx + i) % n] for i in range(n)]
        else:
            candidates = [""]
        last_err = "quota"
        try:
            with httpx.Client(timeout=30) as client:
                for email in candidates:
                    params = {"q": text, "langpair": pair}
                    if email:
                        params["de"] = email
                    try:
                        resp = client.get(self.endpoint, params=params)
                        resp.raise_for_status()
                    except httpx.HTTPStatusError as exc:
                        last_err = f"HTTP {exc.response.status_code}"
                        continue
                    data = resp.json()
                    if data.get("quotaFinished"):
                        last_err = "quota"
                        continue
                    out = (data.get("responseData") or {}).get("translatedText", "")
                    if not out or out.strip().lower() == text.strip().lower():
                        last_err = str(data.get("responseDetails") or "empty")[:80]
                        continue
                    if email:
                        self._email_idx = self.emails.index(email)
                    return TranslationResult(out, self.name, True)
            return TranslationResult(text, self.name, False, last_err)
        except Exception as exc:
            return TranslationResult(text, self.name, False, type(exc).__name__)


# ---------------- 路由：主引擎 + 自动降级 ----------------
class TranslationRouter:
    def __init__(self):
        self.primary = GLMEngine()
        self.fallback = LibreEngine()
        self.free = MyMemoryEngine()
        # 策略：api_first = 主API优先；privacy_first = 自托管优先（隐私场景）
        self.mode = os.getenv("TRANSLATE_MODE", "api_first")

    def translate(self, text: str, source: str, target: str) -> TranslationResult:
        if not text or not text.strip() or source == target:
            return TranslationResult(text, "noop", False, "noop")
        base = [self.primary, self.fallback] if self.mode == "api_first" \
            else [self.fallback, self.primary]
        order = base + [self.free]   # 免费在线兜底垫底，前面都失败才用
        errors = []
        last = None
        for engine in order:
            result = engine.translate(text, source, target)
            if result.ok:
                return result
            last = result
            if result.error not in ("empty", "noop"):
                errors.append(f"{engine.name}:{result.error}")
        return TranslationResult(text, "failed", False, "; ".join(errors))

    def detect(self, text: str) -> str:
        # 先字符脚本快判（覆盖中日俄阿韩泰等非拉丁），拉丁语系再用 GLM 细分
        code = detect_by_script(text)
        if code:
            return code
        return self.primary.detect(text) or "en"   # 猜不出默认 en，不报错
