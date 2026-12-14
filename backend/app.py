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

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from engines import TranslationRouter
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


class TranslateIn(BaseModel):
    text: str
    source: str = ""
    target: str = "en"


class PhraseIn(BaseModel):
    text: str
    source: str = "zh"
    target: str = "en"


@app.get("/api/health")
def health():
    return {"ok": True, "mode": router.mode,
            "glm": bool(router.primary.api_key),
            "libre": bool(router.fallback.base)}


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
    uvicorn.run(app, host=os.getenv("HOST", "127.0.0.1"),
                port=int(os.getenv("PORT", "8765")))
