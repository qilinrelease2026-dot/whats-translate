"""Ephemeral language + calling-code metadata. Never derives nationality/location.
No external lookups. Accept only user-chosen dialing prefix or specifically authorized
official inbound caller ID. Keep the resulting prefix/regions only, not subscriber digits.
"""
from __future__ import annotations

import json
import re
import math
from pathlib import Path
from dataclasses import dataclass, asdict
from typing import Any, Mapping

# 2-letter ISO language codes plus a few multilingual ASR language IDs.
# A code is a language identity, not country, speaker identity or speaker location.
_LANGUAGE_CODES = frozenset("""
aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br bs ca ce ch co cr cs cu cv cy
da de dv dz ee el en eo es et eu fa ff fi fj fo fr fy ga gd gl gn gu gv ha he hi ho hr ht hu hy hz
ia id ie ig ii ik io is it iu ja jv ka kg ki kj kk kl km kn ko kr ks ku kv kw ky la lb lg li ln lo lt lu lv
mg mh mi mk ml mn mr ms mt my na nb nd ne ng nl nn no nr nv ny oc oj om or os pa pi pl ps pt qu rm rn ro ru rw
sa sc sd se sg si sk sl sm sn so sq sr ss st su sv sw ta te tg th ti tk tl tn to tr ts tt tw ty ug uk ur uz
ve vi vo wa wo xh yi yo za zh zu haw yue
""".split())
_ALIASES = {
    "chinese": "zh", "mandarin": "zh", "mandarin chinese": "zh", "cmn":"zh",
    "english": "en", "eng": "en", "zho": "zh", "chi":"zh",
    "cantonese": "yue", "jw":"jv", "iw":"he", "in":"id", "ji":"yi",
}
try:
    # Known translator language labels (not a region-to-language guess).
    from languages import BY_CODE
except ImportError:
    BY_CODE = {}
for _code, _details in BY_CODE.items():
    if _code in _LANGUAGE_CODES:
        for _label in (_details.get("en"), _details.get("name")):
            if isinstance(_label, str):
                _ALIASES[_label.casefold()] = _code


def normalize_language(value: Any) -> str | None:
    if not isinstance(value, str) or not 0 < len(value) <= 60:
        return None
    code = value.strip().casefold()
    code = _ALIASES.get(code, code)
    # ASR providers may explicitly return a BCP47 language tag e.g. zh-CN.
    # Its region/script suffix is not the speaker's location, and is discarded.
    if re.fullmatch(r"[a-z]{2,3}(?:-(?:[a-z]{2,4}|[0-9]{3})){0,2}", code):
        code = code.split("-", 1)[0]
        code = _ALIASES.get(code, code)
    return code if code in _LANGUAGE_CODES else None


def _confidence(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    f = float(value)
    return f if math.isfinite(f) and 0 <= f <= 1 else None


@dataclass(frozen=True)
class SpeechLanguage:
    status: str = "unknown"
    code: str | None = None
    confidence: float | None = None

    def as_json(self) -> dict:
        return asdict(self)


def speech_language(*, requested: str = "", reported: Any = None,
                    confidence: Any = None, recognized: bool = True,
                    engine: str = "") -> SpeechLanguage:
    """Only real provider metadata on auto requests is a detected language.
    Forced source is a user selection; demos or failed ASR provide no detection.
    Probability is a provider language score only; not translation quality.
    """
    if requested not in ("", "auto", None):
        code = normalize_language(requested)
        return SpeechLanguage("selected", code) if code else SpeechLanguage()
    if not recognized or not isinstance(engine, str) or not engine or engine in {"demo", "failed", "base", "noop"}:
        return SpeechLanguage()
    code = normalize_language(reported)
    conf = _confidence(confidence)
    # Invalid or absent language is unknown. Low probability is not promoted to a label.
    if not code:
        return SpeechLanguage()
    if conf is not None and conf < .50:
        return SpeechLanguage("unknown", None, conf)
    return SpeechLanguage("detected", code, conf)


def asr_result_language(result: Any, requested: str = "") -> SpeechLanguage:
    return speech_language(requested=requested,
        reported=getattr(result, "reported_language", None),
        confidence=getattr(result, "language_confidence", None),
        recognized=getattr(result, "ok", False) is True,
        engine=getattr(result, "engine", ""))


def provider_asr_metadata(payload: Any, requested: str = "") -> tuple[str | None, float | None]:
    """Read actual ASR response fields only. Do not infer from text/prefix/locale.
    Ignore provider language fields when caller forced a language.
    """
    if requested not in ("", "auto", None) or not isinstance(payload, Mapping):
        return None, None
    code = normalize_language(payload.get("language"))
    confidence = _confidence(payload.get("language_probability"))
    # 'confidence' alone may be confidence in transcription, not language.
    if confidence is None:
        confidence = _confidence(payload.get("language_confidence"))
    return (code, confidence if code else None)


_CALLING_CODES = json.loads(Path(__file__).with_name("calling_codes.json").read_text(encoding="utf-8"))["map"]


@dataclass(frozen=True)
class NumberRegion:
    status: str = "unknown"
    calling_code: str | None = None
    region_codes: tuple[str, ...] = ()

    def as_json(self) -> dict:
        return {"status": self.status, "calling_code": self.calling_code,
                "region_codes": list(self.region_codes)}


def region_from_calling_code(value: Any) -> NumberRegion:
    """Explicit dialing code only, e.g. +86. Reject complete phone numbers."""
    if value is None or value == "":
        return NumberRegion()
    if not isinstance(value, str) or not re.fullmatch(r"\+[1-9][0-9]{0,2}", value):
        return NumberRegion("invalid")
    regions = _CALLING_CODES.get(value[1:])
    if not regions:
        return NumberRegion("invalid")
    if regions == ["001"]:
        return NumberRegion("non_geographic", value)
    return NumberRegion("single" if len(regions) == 1 else "shared", value, tuple(regions))


def region_from_authorized_caller_id(value: Any, *, authorized: bool = False) -> NumberRegion:
    """Use ONLY an authenticated official inbound caller ID with explicit permission.
    Full number remains transient in caller's process; never return/store/log it.
    E.164 with plus or digit-only official wa_id; locally validates via libphonenumber.
    Shared country code remains shared even when national digits disambiguate country.
    If package unavailable, fail closed; manual prefix selection still works.
    """
    if authorized is not True:
        return NumberRegion()
    if value is None or value == "":
        return NumberRegion()
    if not isinstance(value, str) or not re.fullmatch(r"\+?[1-9][0-9]{3,14}", value):
        return NumberRegion("invalid")
    try:
        import phonenumbers
    except ImportError:
        return NumberRegion()
    try:
        num = phonenumbers.parse(value if value.startswith("+") else "+" + value, None)
        if not phonenumbers.is_valid_number(num):
            return NumberRegion("invalid")
        return region_from_calling_code("+" + str(num.country_code))
    except (phonenumbers.NumberParseException, ValueError, OverflowError):
        return NumberRegion("invalid")
