# WhatsTranslate 外贸多语言翻译助手

[English](README.md)

开源的外贸多语言翻译网关 + WhatsApp Web 浏览器插件 + 手机端单按钮「听译」页。

> 📖 **[完整使用指南 & 怎么赚钱（电脑端 / 手机端 / 安卓 / 苹果 / 语音 / 变现）](GUIDE.html)** — 单页、中英切换、手机友好。

> **它是什么**：帮卖家看懂、写对客户语言的**翻译工具**。
> **它不是**：机器人、不是非官方 WhatsApp 客户端，不登录任何账号、不自动发消息、不模拟人工、不绕平台规则——发送永远由真人确认。

## 为什么做

做外贸的老卡在同一堵墙上：客户用西语、阿语、葡语、俄语来问，团队没人看得懂。这个项目拆掉这堵墙，且不需要买 Meta 商业 API、不碰灰色"协议号"。

做法参考了市面上成熟的开源项目（chat-translator-for-whatsapp、WATransChat 这类浏览器插件，以及 LibreTranslate 这类自托管引擎），但把**翻译层做成与平台无关的独立服务**——插件、手机、任何第三方都能调。

## 架构

```
           你的浏览器                  你的手机
        (WhatsApp Web)            (单按钮听译页 /m)
              │                           │
        Chrome 插件                  通知自动化
              │                           │
              └──────── HTTP ─────────────┘
                             │
                   翻译网关（FastAPI）
                  /api/translate /api/detect
                  /api/languages /api/phrases
                             │
             ┌───────────────┴────────────────┐
             │                                │
     主引擎：智谱 GLM                  降级：LibreTranslate
     （25+ 外贸语种，质量高）          （自托管/公共实例，冷门语种+隐私兜底）
```

- **语种是数据不是硬编码**：`backend/languages.py` 里 33 种语言，加一行全链路自动支持。
- **主引擎 + 自动降级**：主流语种走 GLM；主引擎失败/限流自动切自托管 LibreTranslate；`TRANSLATE_MODE=privacy_first` 可反过来（隐私优先）。
- **没引擎不装懂**：两个引擎都不可用时返回原文 + `ok=false`，绝不假装翻译成功。

## 组成部分

| 目录 | 作用 |
|---|---|
| `backend/` | FastAPI 翻译网关、可插拔引擎、语种表、话术库、语音转写路由 |
| `extension/` | Manifest V3 Chrome/Edge 插件：收到的消息下方显示译文，语音条下方显示转写原文+译文；"译→发"按钮翻译草稿（仍由你点发送） |
| `extension/demo.html` | 本地演示页：仿真 WhatsApp，无需登录即可预览文字与语音翻译 |
| `userscript/` | 油猴脚本：同样功能覆盖 Firefox / Safari / Opera / Chrome / Edge（[说明](userscript/README.zh-CN.md)） |
| `mobile/` | 手机端：刻意做成极简的单按钮听译页(`/m`，无文字输入框)，加安卓通知翻译/语音半自动配置([ANDROID.md](mobile/ANDROID.md))与苹果快捷指令([IOS.md](mobile/IOS.md)) |
| `desktop/` | 桌面全方案：独立窗口、Windows 官方客户端注入、各系统指南（[desktop/README.zh-CN.md](desktop/README.zh-CN.md)） |

## 快速开始

```bash
cd backend
pip install -r requirements.txt
cp ../.env.example .env      # 填 ZHIPUAI_API_KEY，可选填 LIBRETRANSLATE_URL
python app.py                # http://127.0.0.1:8765
```

`/docs` 看接口文档；`/m` 是纯语音听译页：点一下开始录，再点一下出中文。

**Chrome 插件**：`chrome://extensions` → 开发者模式 → 加载已解压的扩展 → 选 `extension/` 目录 → 在弹窗里设网关地址。

**手机**：浏览器插件插不进 WhatsApp 原生 App，所以手机端走系统自动化，不再靠复制粘贴：

- **安卓（自动）**：用免费的 MacroDroid 宏监听 WhatsApp 通知，调网关翻译后直接弹译文通知——不用打开 App、不用复制。完整步骤见 [mobile/ANDROID.md](mobile/ANDROID.md)。
- **苹果**：iOS 27+ 可用"收到通知"自动化自动弹译文通知；旧系统用快捷指令翻译复制/分享的文本。全自动受 iOS 系统限制，见 [mobile/IOS.md](mobile/IOS.md)。
- **手机语音**：`/m` 现在就是一整个大按钮的听译页（没有文字框、没有菜单）——播放客户语音时点一下录、再点一下出结果，或选语音文件；返回转写原文 + 中文译文（走 `/api/transcribe`）。线上网关已启用免费本地引擎（`asr: ["local"]`），开箱可用。
- **安卓语音半自动**：把语音条另存到 `Download/WTVoice`，免费的 MacroDroid 定时宏自动上传 `POST /api/transcribe/upload` 并弹中文译文通知。见 [mobile/ANDROID.md](mobile/ANDROID.md)。
- **写消息**：`/m` 不做文字翻译；电脑端用「译→发」，手机端在自动化/快捷指令里把 `/api/t` 的 `to=zh` 改成 `to=en/es/ru/ar/pt`，复制纯文本结果粘到 WhatsApp。

文字自动化用一行式端点 `GET /api/t?text=...&to=zh`；语音用 `POST /api/transcribe` 或 `POST /api/transcribe/upload`。

### 语音条转写（可选）

语音条会在气泡下方显示"转写原文 + 译文"。有两种转写方式，任选其一，都免费：

**方案零 — 本地免费（推荐先用这个）**：不要 key、不花钱、数据不出本机。装一次后启用：

```bash
pip install faster-whisper av
# .env 中：
ASR_LOCAL=1
# ASR_LOCAL_MODEL=tiny   # tiny/base/small/medium：越大越准、越慢
```
模型（`tiny` 约 75MB）首次自动下载，CPU 即可运行。

**或用 OpenAI 兼容云端接口**：不锁死任何一家，可配多个、按顺序自动降级；本地免费引擎排在云端之后、演示引擎之前兜底：

```bash
# 方案一 — Groq（免费层约 8 小时音频/天，延迟最低）
GROQ_API_KEY=your_key
# 方案二 — OpenAI
OPENAI_API_KEY=your_key
# 方案三 — 自托管 faster-whisper / 任何 OpenAI 兼容服务
ASR_BASE_URL=http://127.0.0.1:8000/v1
ASR_KEY=your_key
ASR_MODEL=large-v3-turbo

# ASR_MODE=api_first       # groq -> openai -> 自托管（默认）
# ASR_MODE=privacy_first   # 自托管优先，数据敏感场景
```

音频取自 WhatsApp Web 已交给浏览器的解密后 `blob:` URL，插件不碰端到端加密、不调非官方接口。**没配任何转写服务**时，语音条显示"请改用文字或转人工"，绝不编造假转写。另外：Whisper 自带的 `translate` 只出英文（`turbo` 还不支持翻译），所以本项目固定走 **转写出原文 → 用同一套翻译引擎译目标语言**。

**本地演示（免登录、免 key）**：用 `ASR_DEMO=1` 启动网关，打开 `/extension/demo.html`，点语音条的播放键即可。演示转写会明确标注"演示"，不与真实识别混淆。

## 接口

- `POST /api/translate` — `{text, source?, target}` → `{text, engine, ok, source, target}`
- `POST /api/detect` — `{text}` → `{code, name}`
- `GET /api/t?text=...&to=zh&source?` — 一行式翻译，返回**纯文本**译文（供手机自动化/快捷指令调用）
- `POST /api/transcribe` — 语音转写+翻译：`{audio(base64), mime?, filename?, source?, target?, translate?}` → `{ok, engine, text, translated, source, target, demo}`；没配转写服务时返回 `ok=false`，绝不假装听懂
- `POST /api/transcribe/upload` — multipart 字段 `file`（或直接传原始音频 body）；query 可带 `source?`、`target?`、`translate?`、`plain=1` → `{ok, text, translated, result_text, source, target, engine}`；给 MacroDroid/Tasker 用，`result_text` 是通知可直接显示的纯文本
- `GET /api/languages` — 全部支持语种
- `GET /api/region-lang/{region}` — 按国家码离线猜语种
- `GET /api/phrases` — 内置外贸话术库
- `POST /api/phrases/translate` — 翻译一条话术

## 合规

- 不登录任何通讯平台、不用非官方 API、不自动发消息。
- 插件只做"显示译文/转写 + 填入输入框"，发送由真人确认。
- 语音取自浏览器已解密的 blob URL，不绕过端到端加密、不用非官方客户端。
- 文本只发往**你自己配置的引擎**；要数据不出机器就自托管 LibreTranslate / faster-whisper。
- 机器输出一律标注（AI 译文 / AI 转写），演示模式标注"演示"，绝不冒充人工。
- 不提供绕过风控、群发、模拟人工的能力。

## 协议与作者

GNU AGPL-3.0 · JAY MA · majiaao@kylinmake.cn
