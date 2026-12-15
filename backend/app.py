"""WhatsTranslate 翻译网关 —— 独立服务，不绑任何平台账号。

只提供"翻译能力"，不碰 WhatsApp/任何通讯软件：
- 浏览器插件来调：收发消息双向翻译
- 手机 H5 来调：话术翻译后复制到 WhatsApp
- 任何第三方都能通过 HTTP API 调用

合规：本服务不登录任何平台、不自动发消息、不模拟人工、不绕风控。
翻译文本只发往用户自己配置的引擎（GLM / 自托管 LibreTranslate）。
"""
import os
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
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from engines import TranslationRouter
from asr import ASRRouter, decode_audio
from languages import LANGUAGES, BY_CODE, lang_name, guess_lang_by_region
import phrases

app = FastAPI(title="WhatsTranslate Gateway", version="0.1.0")

# 插件从本地文件加载（file://）或自建服务器调用，需放开 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

router = TranslationRouter()
asr_router = ASRRouter()


class TranslateIn(BaseModel):
    text: str
    source: str = ""
    target: str = "en"


class PhraseIn(BaseModel):
    text: str
    source: str = "zh"
    target: str = "en"


class TranscribeIn(BaseModel):
    audio: str              # base64 编码的音频（插件 fetch blob 后转 base64）
    mime: str = "audio/ogg"
    filename: str = "voice.ogg"
    source: str = ""        # 已知源语言可传，留空则自动检测
    target: str = "zh"      # 译文目标语言
    translate: bool = True  # 是否顺带把转写原文译成 target


@app.get("/api/health")
def health():
    return {"ok": True, "mode": router.mode,
            "glm": bool(router.primary.api_key),
            "libre": bool(router.fallback.base),
            "free": router.free.enabled,
            "asr": asr_router.configured(),
            "asr_demo": asr_router.demo.enabled}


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
    if body.target not in BY_CODE:
        raise HTTPException(400, f"不支持的目标语言: {body.target}")
    source = body.source or router.detect(text)
    if source not in BY_CODE:
        source = ""
    result = router.translate(text, source, body.target)
    return {"text": result.text, "engine": result.engine,
            "ok": result.ok, "source": source, "target": body.target,
            "error": result.error}


@app.post("/api/detect")
def detect(body: TranslateIn):
    code = router.detect(body.text or "")
    return {"code": code, "name": lang_name(code)}


@app.get("/api/t")
def translate_simple(text: str = "", to: str = "zh", source: str = ""):
    """极简翻译端点：手机自动化/快捷指令一行 URL 调用，纯文本返回译文。

    例：GET /api/t?text=Where+is+my+order&to=zh  ->  "我的订单在哪里"
    只返回译文纯文本，方便通知朗读、快捷指令、MacroDroid 等直接取值。
    """
    text = (text or "").strip()
    if not text:
        return PlainTextResponse("", status_code=400)
    target = to or "zh"
    if target not in BY_CODE:
        target = "zh"
    src = source or router.detect(text)
    if src not in BY_CODE:
        src = ""
    result = router.translate(text, src, target)
    return PlainTextResponse(result.text)


@app.post("/api/transcribe")
def transcribe(body: TranscribeIn):
    """语音 -> 转写原文 -> (可选)译成目标语言。

    合规：没有配置任何转写服务时 ok=False，原文返回空，绝不让界面显示假译文。
    演示模式（ASR_DEMO=1）会用 engine="demo" 标注，避免与真实识别混淆。
    """
    audio = decode_audio(body.audio)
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
    source = body.source or router.detect(original)
    if source not in BY_CODE:
        source = ""

    translated, translate_engine, translate_ok = "", "noop", False
    if body.translate and source != body.target and body.target in BY_CODE:
        tr = router.translate(original, source, body.target)
        translated, translate_engine, translate_ok = tr.text, tr.engine, tr.ok

    return {"ok": True, "engine": result.engine, "text": original,
            "translated": translated, "translate_engine": translate_engine,
            "translate_ok": translate_ok, "source": source, "target": body.target,
            "demo": result.engine == "demo"}


@app.get("/api/region-lang/{region}")
def region_lang(region: str):
    code = guess_lang_by_region(region)
    return {"region": region.upper(), "code": code, "name": lang_name(code)}


@app.get("/api/phrases")
def get_phrases():
    return {"phrases": phrases.load()}


@app.post("/api/phrases/translate")
def translate_phrase(body: PhraseIn):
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
    restored = result.text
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


# 插件文件暴露出来，根页宣传的 /extension/manifest.json 才真实可用
_EXT_DIR = Path(__file__).resolve().parent.parent / "extension"
if _EXT_DIR.exists():
    app.mount("/extension", StaticFiles(directory=str(_EXT_DIR)), name="extension")


if __name__ == "__main__":
    # 部署沙箱会注入 PORT 环境变量：此时必须绑 0.0.0.0，否则外部访问不到。
    # 本地直接运行（无 PORT）时仍绑 127.0.0.1，避免把服务暴露到局域网。
    _in_container = bool(os.getenv("PORT"))
    _host = os.getenv("HOST") or ("0.0.0.0" if _in_container else "127.0.0.1")
    uvicorn.run(app, host=_host, port=int(os.getenv("PORT", "8765")))
