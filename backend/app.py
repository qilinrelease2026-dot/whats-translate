"""WhatsTranslate 翻译网关 —— 独立服务，不绑任何平台账号。

只提供"翻译能力"，不碰 WhatsApp/任何通讯软件：
- 浏览器插件来调：收发消息双向翻译
- 手机 H5 来调：话术翻译后复制到 WhatsApp
- 任何第三方都能通过 HTTP API 调用

合规：本服务不登录任何平台、不自动发消息、不模拟人工、不绕风控。
翻译文本只发往用户自己配置的引擎（GLM / 自托管 LibreTranslate）。
"""
import os
import hmac
import threading
from urllib.parse import urlsplit
import re
from pathlib import Path
from typing import Optional


def _load_dotenv():
    """启动时加载 backend/.env 到环境变量（不依赖第三方库）。

    已存在的环境变量优先，.env 只补全缺失项。这让部署沙箱能带上配置，
    而不必把密钥写进 startCmd（那会破坏 PORT 注入）。
    """
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_dotenv()

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from engines import TranslationRouter
from asr import ASRRouter, decode_audio
from language_region import asr_result_language
from live_rooms import build_live_router, MAX_WAV, MAX_JSON, validate_wav, strict_origin
from cloud_live import router as cloud_live_router
from languages import LANGUAGES, BY_CODE, lang_name, guess_lang_by_region
import phrases

app = FastAPI(title="WhatsTranslate Gateway", version="0.1.0")

# 插件从本地文件加载（file://）或自建服务器调用，需放开 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[x.strip() for x in os.getenv("CORS_ORIGINS", "").split(",") if x.strip() and x.strip() not in {"*", "null"}],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)

router = TranslationRouter()
asr_router = ASRRouter()
app.include_router(build_live_router(lambda: asr_router, lambda: router))
app.include_router(cloud_live_router)


# Bounded request body before JSON parsing; no remote processing without a token.
MAX_AUDIO = 10 * 1024 * 1024
MAX_REQUEST = 14 * 1024 * 1024
TOKEN = os.getenv("GATEWAY_TOKEN", "")
PROTECTED = {"/api/translate", "/api/detect", "/api/t", "/api/transcribe", "/api/transcribe/upload", "/api/phrases/translate", "/api/live/rooms", "/api/listen/phrase"}
class GatewayGuard:
    def __init__(self, app):
        self.app = app
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope, receive)
        if request.url.path in PROTECTED and request.method != "OPTIONS":
            if TOKEN:
                expected = "Bearer " + TOKEN
                if not hmac.compare_digest(request.headers.get("authorization", "").encode("utf-8"), expected.encode("utf-8")):
                    return await JSONResponse({"detail": "Gateway authorization required"}, status_code=401)(scope, receive, send)
            else:
                denied = (os.getenv("PORT") or os.getenv("HOST", "127.0.0.1") not in {"127.0.0.1","localhost","::1"}
                    or request.client is None or request.client.host not in {"127.0.0.1", "::1"})
                try:
                    host = urlsplit("//" + request.headers.get("host", "")).hostname
                except ValueError:
                    host = None
                origin = request.headers.get("origin")
                allowed_origins = {x.strip() for x in os.getenv("CORS_ORIGINS", "").split(",") if x.strip() and x.strip() not in {"*", "null"}}
                if denied or host not in {"127.0.0.1","localhost","::1"} or (origin is not None and origin != str(request.base_url).rstrip("/") and origin not in allowed_origins):
                    return await JSONResponse({"detail":"Set GATEWAY_TOKEN for remote or cross-origin use"}, status_code=403)(scope, receive, send)
            if request.method == "POST":
                size = 0
                parts = []
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > (MAX_JSON if request.url.path == "/api/live/rooms" else MAX_WAV if request.url.path == "/api/listen/phrase" else MAX_REQUEST):
                        return await JSONResponse({"detail": "Request too large"}, status_code=413)(scope, receive, send)
                    parts.append(chunk)
                data = b"".join(parts)
                original_receive = receive
                async def replay():
                    nonlocal data
                    if data is None:
                        return await original_receive()
                    payload, data = data, None
                    return {"type": "http.request", "body": payload, "more_body": False}
                receive = replay
        async def no_cache(message):
            if request.url.path.startswith("/api/") and message["type"] == "http.response.start":
                message["headers"].append((b"cache-control", b"no-store"))
            await send(message)
        return await self.app(scope, receive, no_cache)

app.add_middleware(GatewayGuard)

@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"detail":"Invalid or oversized request fields"}, status_code=422)



def validate_languages(source, target):
    if target not in BY_CODE or (source and source not in BY_CODE):
        raise HTTPException(400, "Unsupported source or target language")


class TranslateIn(BaseModel):
    text: str = Field(max_length=10000)
    source: str = ""
    target: str = "en"


class PhraseIn(BaseModel):
    text: str = Field(max_length=10000)
    source: str = "zh"
    target: str = "en"


class TranscribeIn(BaseModel):
    audio: str = Field(max_length=14 * 1024 * 1024)              # base64 编码的音频（插件 fetch blob 后转 base64）
    mime: str = "audio/ogg"
    filename: str = "voice.ogg"
    source: str = ""        # 已知源语言可传，留空则自动检测
    target: str = "zh"      # 译文目标语言
    translate: bool = True  # 是否顺带把转写原文译成 target


@app.get("/api/health")
def health():
    return {"ok": True, "mode": router.mode,
            "glm": router.allow_cloud and bool(router.primary.api_key),
            "libre": bool(router.fallback.base) and (router.allow_cloud or os.getenv("TRUST_LIBRETRANSLATE") == "1"),
            "cloud_translation_allowed": router.allow_cloud,
            "cloud_asr_allowed": asr_router.allow_cloud,
            "free": router.free.enabled,
            "asr": asr_router.configured(),
            "asr_demo": asr_router.demo.enabled,
            "local_phrase_mt_configured": [f"{source}-{target}"
                for source, target in [("zh", "en"), ("en", "zh")]
                if router.local_phrase.supported(source, target)]}


# Separate single-listener route: no room, no guest, no outgoing audio, no cloud
# fallback. Only short canonical WAV clips are accepted from same-origin pages.
_listen_slots = threading.BoundedSemaphore(2)


def _listen_configured(source: str, target: str) -> bool:
    if asr_router.allow_cloud or router.allow_cloud:
        return False
    configured = set(asr_router.configured())
    if not configured:
        return False
    trusted_lt = bool(router.fallback.base) and os.getenv("TRUST_LIBRETRANSLATE") == "1"
    if not source:
        # Vosk takes a preselected language and must not be called auto-capable.
        return bool(configured & {"local", "selfhost"}) and (trusted_lt or any(router.local_phrase.supported(s, target) for s in ("zh", "en") if s != target))
    # A trusted LibreTranslate may still reject an unsupported pair at runtime.
    return source == target or router.local_phrase.supported(source, target) or trusted_lt


@app.get("/api/listen/status")
def listen_status(source: str = "en", target: str = "zh"):
    validate_languages(source, target)
    return {"configured": _listen_configured(source, target),
            "gateway_token_required": bool(TOKEN),
            "cloud_blocked": bool(asr_router.allow_cloud or router.allow_cloud)}


def _recognize_listen(wav: bytes, source: str, target: str) -> dict:
    if not _listen_slots.acquire(blocking=False):
        raise HTTPException(429, "Interpreter busy")
    try:
        if not _listen_configured(source, target):
            raise HTTPException(503, "Trusted speech/translation unavailable")
        result = asr_router.transcribe(wav, "phrase.wav", "audio/wav", source)
        text = result.text
        metadata = asr_result_language(result, source)
        speech = metadata.as_json()
        if not result.ok or not text or result.engine == "demo" or len(text) > 4096:
            return {"ok": False, "text": "", "translated": "", "translate_ok": False, "speech_language": speech}
        actual_source = source or (metadata.code if metadata.status == "detected" else None)
        # Unknown/low-confidence/unsupported languages preserve actual transcript only.
        if not actual_source or actual_source not in BY_CODE:
            return {"ok": True, "text": text, "translated": "", "translate_ok": False, "speech_language": speech}
        if actual_source == target:
            return {"ok": True, "text": text, "translated": text, "translate_ok": True, "speech_language": speech}
        if not _listen_configured(actual_source, target):
            return {"ok": True, "text": text, "translated": "", "translate_ok": False, "speech_language": speech}
        tr = router.translate(text, actual_source, target)
        translated = tr.text if tr.ok and tr.text and len(tr.text) <= 8192 else ""
        return {"ok": True, "text": text, "translated": translated, "translate_ok": bool(translated), "speech_language": speech}
    finally:
        _listen_slots.release()


@app.post("/api/listen/phrase")
async def listen_phrase(request: Request, source: str = "en", target: str = "zh"):
    validate_languages(source, target)
    if not strict_origin(request.headers, request.url.scheme, request.client.host if request.client else ""):
        raise HTTPException(403, "Listener origin not allowed")
    if request.headers.get("content-type", "").split(";")[0] != "audio/wav":
        raise HTTPException(415, "Expected WAV")
    try:
        wav = validate_wav(await request.body())
    except ValueError:
        raise HTTPException(400, "Invalid audio")
    return await run_in_threadpool(_recognize_listen, wav, source, target)


@app.get("/api/languages")
def languages():
    return {"languages": [
        {"code": c, "name": n, "en": en, "script": sc, "regions": rg}
        for c, n, en, sc, rg in LANGUAGES
    ]}


@app.post("/api/translate")
def translate(body: TranslateIn):
    text = (body.text or "").strip()
    if not text:
        return {"text": "", "engine": "noop", "ok": False}
    validate_languages(body.source, body.target)
    source = body.source
    if source not in BY_CODE:
        source = ""
    result = router.translate(text, source, body.target)
    return {"text": result.text if result.ok else "", "engine": result.engine,
            "ok": result.ok, "source": source, "target": body.target,
            "error": result.error}


@app.post("/api/detect")
def detect(body: TranslateIn):
    code = router.detect(body.text or "")
    return {"code": code, "name": lang_name(code)}


@app.get("/api/t")
def translate_legacy():
    return PlainTextResponse("Use POST /api/t; do not place private text in URLs", status_code=410)

@app.post("/api/t")
def translate_simple(body: TranslateIn):
    data = translate(body)
    if not data["ok"]:
        return PlainTextResponse("Translation unavailable", status_code=503)
    return PlainTextResponse(data["text"])


@app.post("/api/transcribe")
def transcribe(body: TranscribeIn):
    """语音 -> 转写原文 -> (可选)译成目标语言。

    合规：没有配置任何转写服务时 ok=False，原文返回空，绝不让界面显示假译文。
    演示模式（ASR_DEMO=1）会用 engine="demo" 标注，避免与真实识别混淆。
    """
    validate_languages(body.source, body.target)
    audio = decode_audio(body.audio)
    if len(audio) > MAX_AUDIO:
        raise HTTPException(413, "Audio exceeds 10 MB")
    if not audio:
        return {"ok": False, "error": "invalid audio", "engine": "noop",
                "text": "", "translated": "", "source": "", "target": body.target}

    result = asr_router.transcribe(audio, body.filename, body.mime, body.source)
    if not result.ok or not result.text:
        # 没有可用转写通道 -> 明确失败，引导改发文字/转人工，不假装听懂
        return {"ok": False, "error": result.error or "transcribe failed",
                "engine": result.engine, "text": "", "translated": "",
                "source": "", "target": body.target,
                "hint": "语音转写暂不可用，请改用文字或转人工"}

    original = result.text
    source = body.source
    if source not in BY_CODE:
        source = ""

    translated, translate_engine, translate_ok = "", "noop", False
    if body.translate and result.engine != "demo":
        tr = router.translate(original, source, body.target)
        translated, translate_engine, translate_ok = tr.text if tr.ok and result.engine != "demo" else "", tr.engine, tr.ok and result.engine != "demo"

    return {"ok": True, "engine": result.engine, "text": original,
            "translated": translated, "translate_engine": translate_engine,
            "translate_ok": translate_ok, "source": source, "target": body.target,
            "demo": result.engine == "demo"}


def _parse_multipart(body: bytes, content_type: str):
    """零依赖解析 multipart/form-data，返回 (fields, file_bytes, filename, mime)。

    MacroDroid / Tasker 的 HTTP Request 用「Content Body → 从文件」发出的是
    multipart 文件字段。这里用标准库手工解析，避免引入 python-multipart
    （requirements.txt 未包含它，部署沙箱会缺，加了会破坏启动）。
    """
    fields = {}
    file_bytes, filename, mime = b"", "", ""
    m = re.search(r"boundary=(?:\"([^\"]+)\"|([^;]+))", content_type or "")
    if not m:
        return fields, file_bytes, filename, mime
    boundary = (m.group(1) or m.group(2)).strip().encode("utf-8")
    for part in body.split(b"--" + boundary):
        if b"\r\n\r\n" not in part:
            continue
        head, _, chunk = part.partition(b"\r\n\r\n")
        if chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]
        head_text = head.decode("utf-8", "replace")
        disp = re.search(r"content-disposition:\s*form-data;([^\r\n]*)", head_text, re.I)
        if not disp:
            continue
        params = {}
        for k, v1, v2 in re.findall(r'([^;="\s]+)\s*=\s*(?:"([^"]*)"|([^;\s]+))', disp.group(1)):
            params[k.strip().lower()] = (v1 or v2).strip()
        name = params.get("name", "")
        if "filename" in params:
            filename = params.get("filename") or filename
            cm = re.search(r"content-type:\s*([^\r\n]+)", head_text, re.I)
            mime = cm.group(1).strip() if cm else ""
            file_bytes = chunk
        elif name:
            fields[name] = chunk.decode("utf-8", "replace")
    return fields, file_bytes, filename, mime


def _upload_response(data: dict, plain: bool):
    """plain=1 返回纯文本（通知/Show Notification 直接取用），否则返回 JSON。"""
    if plain:
        return PlainTextResponse(data.get("result_text") or data.get("error") or "", status_code=200 if data.get("ok") and data.get("result_text") else 503)
    return JSONResponse(data)


@app.post("/api/transcribe/upload")
async def transcribe_upload(request: Request, source: str = "", target: str = "zh",
                            translate: bool = True, plain: int = 0):
    """语音文件上传转写 —— 给 MacroDroid / Tasker 用的 multipart 端点。

    支持两种 body：
      1) multipart/form-data（推荐）：字段名 file；curl -F "file=@voice.ogg"
      2) 原始二进制 body：MacroDroid「HTTP Request → Content Body → 从文件」，
         可用 query 的 filename / mime 指定元信息
    query 参数：source / target / translate / plain(=1 返回纯文本译文，便于通知直接显示)
    合规：无可用转写引擎时 ok=False，绝不编造假转写。
    """
    ctype = request.headers.get("content-type", "")
    raw = await request.body()
    filename = request.query_params.get("filename") or "voice.ogg"
    mime = request.query_params.get("mime") or ""

    if ctype.lower().startswith("multipart/form-data"):
        fields, fb, fname, fmime = _parse_multipart(raw, ctype)
        source = fields.get("source") or source
        target = fields.get("target") or target
        if "translate" in fields:
            translate = fields["translate"].strip().lower() not in ("0", "false", "no")
        audio = fb
        if fb:
            filename = fname or filename
            mime = fmime or mime
    else:
        audio = raw
        mime = mime or ctype.split(";")[0].strip() or "audio/ogg"

    validate_languages(source, target)
    empty = {"text": "", "translated": "", "result_text": "",
             "source": source, "target": target}
    if len(audio) > MAX_AUDIO:
        raise HTTPException(413, "Audio exceeds 10 MB")
    if not audio:
        return _upload_response({"ok": False, "error": "empty audio", **empty}, plain)

    result = asr_router.transcribe(audio, filename, mime or "audio/ogg", source)
    if not result.ok or not result.text:
        return _upload_response(
            {"ok": False, "error": result.error or "transcribe failed",
             "engine": result.engine, **empty,
             "hint": "语音转写暂不可用，请改用文字或转人工"}, plain)

    original = result.text
    src = source
    if src not in BY_CODE:
        src = ""
    translated = ""
    translate_ok = False
    if translate and result.engine != "demo":
        tr = router.translate(original, src, target)
        translated, translate_ok = tr.text if tr.ok else "", tr.ok
    return _upload_response(
        {"ok": True, "engine": result.engine, "text": original,
         "translated": translated, "translate_ok": translate_ok, "result_text": (translated if translate_ok else "") if translate else (original if result.engine != "demo" else ""),
         "source": src, "target": target, "demo": result.engine == "demo"}, plain)


@app.get("/api/region-lang/{region}")
def region_lang(region: str):
    code = guess_lang_by_region(region)
    return {"region": region.upper(), "code": code, "name": lang_name(code)}


@app.get("/api/phrases")
def get_phrases():
    return {"phrases": phrases.load()}


@app.post("/api/phrases/translate")
def translate_phrase(body: PhraseIn):
    validate_languages(body.source, body.target)
    text = (body.text or "").strip()
    if not text:
        return {"text": "", "ok": False}
    # 保护 {{变量}}（如 {{单号}} / {{MOQ}}）不被翻译改写：
    # 先替换成不含语义的占位符，译完再原样还原，避免坑掉卖家的变量。
    slots = []
    def _stash(m):
        slots.append(m.group(0))
        return f"WTVAR{len(slots)-1}END"
    shielded = re.sub(r"\{\{[^{}]{1,40}\}\}", _stash, text)
    result = router.translate(shielded, body.source, body.target)
    restored = result.text if result.ok else ""
    for i, original in enumerate(slots):
        restored = restored.replace(f"WTVAR{i}END", original)
    return {"text": restored, "engine": result.engine, "ok": result.ok}


@app.get("/")
def index():
    """默认给个简单说明页；手机端在 /m，插件文件在 /extension。"""
    return JSONResponse({
        "service": "WhatsTranslate Gateway",
        "docs": "/docs",
        "mobile": "/m",
        "extension": "/extension/manifest.json",
    })


@app.get("/m")
@app.get("/m/")
def mobile():
    path = os.path.join(os.path.dirname(__file__), "..", "mobile", "index.html")
    if not os.path.exists(path):
        raise HTTPException(404, "mobile page not found")
    return FileResponse(path)


# PWA manifest：手机页在 /m，浏览器按相对路径请求根路径的 manifest.webmanifest
@app.get("/manifest.webmanifest")
def pwa_manifest():
    path = Path(__file__).resolve().parent.parent / "mobile" / "manifest.webmanifest"
    if not path.exists():
        raise HTTPException(404, "manifest not found")
    return FileResponse(path, media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(Path(__file__).resolve().parent.parent / "mobile" / "sw.js", media_type="application/javascript", headers={"Service-Worker-Allowed": "/", "Cache-Control":"no-cache"})

app.mount("/mobile-assets", StaticFiles(directory=str(Path(__file__).resolve().parent.parent / "mobile" / "assets")), name="mobile-assets")

# 插件文件暴露出来，根页宣传的 /extension/manifest.json 才真实可用
_EXT_DIR = Path(__file__).resolve().parent.parent / "extension"
if _EXT_DIR.exists():
    app.mount("/extension", StaticFiles(directory=str(_EXT_DIR)), name="extension")


if __name__ == "__main__":
    # 部署沙箱会注入 PORT 环境变量：此时必须绑 0.0.0.0，否则外部访问不到。
    # 本地直接运行（无 PORT）时仍绑 127.0.0.1，避免把服务暴露到局域网。
    _in_container = bool(os.getenv("PORT"))
    _host = os.getenv("HOST") or ("0.0.0.0" if _in_container else "127.0.0.1")
    # Opt-in only for an operator-controlled TLS reverse proxy connected on
    # loopback. Do not trust forged forwarded headers on a public bind.
    _trust_proxy = os.getenv("TRUST_LOOPBACK_PROXY") == "1"
    if _trust_proxy and _host not in {"127.0.0.1", "::1"}:
        raise SystemExit("TRUST_LOOPBACK_PROXY requires a loopback HOST")
    uvicorn.run(app, host=_host, port=int(os.getenv("PORT", "8765")),
                proxy_headers=_trust_proxy, forwarded_allow_ips="127.0.0.1,::1",
                access_log=False, ws_max_size=MAX_WAV, ws_max_queue=4)
