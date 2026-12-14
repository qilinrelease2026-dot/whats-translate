# WhatsTranslate 外贸多语言翻译助手

[English](README.md)

开源的外贸多语言翻译网关 + WhatsApp Web 浏览器插件 + 手机端话术页。

> **它是什么**：帮卖家看懂、写对客户语言的**翻译工具**。
> **它不是**：机器人、不是非官方 WhatsApp 客户端，不登录任何账号、不自动发消息、不模拟人工、不绕平台规则——发送永远由真人确认。

## 为什么做

做外贸的老卡在同一堵墙上：客户用西语、阿语、葡语、俄语来问，团队没人看得懂。这个项目拆掉这堵墙，且不需要买 Meta 商业 API、不碰灰色"协议号"。

做法参考了市面上成熟的开源项目（chat-translator-for-whatsapp、WATransChat 这类浏览器插件，以及 LibreTranslate 这类自托管引擎），但把**翻译层做成与平台无关的独立服务**——插件、手机、任何第三方都能调。

## 架构

```
           你的浏览器                  你的手机
        (WhatsApp Web)               (浏览器/PWA)
              │                           │
        Chrome 插件                  手机话术页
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
| `backend/` | FastAPI 翻译网关、可插拔引擎、语种表、话术库 |
| `extension/` | Manifest V3 Chrome/Edge 插件：收到的消息下方显示译文；"译→发"按钮翻译草稿（仍由你点发送） |
| `userscript/` | 油猴脚本：同样功能覆盖 Firefox / Safari / Opera / Chrome / Edge（[说明](userscript/README.zh-CN.md)） |
| `mobile/` | 手机页：翻译话术后复制到 WhatsApp；可作 PWA 加到桌面 |
| `desktop/` | 桌面全方案：独立窗口、Windows 官方客户端注入、各系统指南（[desktop/README.zh-CN.md](desktop/README.zh-CN.md)） |

## 快速开始

```bash
cd backend
pip install -r requirements.txt
cp ../.env.example .env      # 填 ZHIPUAI_API_KEY，可选填 LIBRETRANSLATE_URL
python app.py                # http://127.0.0.1:8765
```

`/docs` 看接口文档，`/m` 是手机页。

**Chrome 插件**：`chrome://extensions` → 开发者模式 → 加载已解压的扩展 → 选 `extension/` 目录 → 在弹窗里设网关地址。

**手机**：打开 `http://<你的服务器>:8765/m`，添加到主屏幕。手机端**看**消息用 WhatsApp 自带翻译（安卓可在聊天里开自动翻译），**写**消息用本页翻译后复制过去。

## 接口

- `POST /api/translate` — `{text, source?, target}` → `{text, engine, ok, source, target}`
- `POST /api/detect` — `{text}` → `{code, name}`
- `GET /api/languages` — 全部支持语种
- `GET /api/region-lang/{region}` — 按国家码离线猜语种
- `GET /api/phrases` — 内置外贸话术库
- `POST /api/phrases/translate` — 翻译一条话术

## 合规

- 不登录任何通讯平台、不用非官方 API、不自动发消息。
- 插件只做"显示译文 + 填入输入框"，发送由真人确认。
- 文本只发往**你自己配置的引擎**；要数据不出机器就自托管 LibreTranslate。
- 不提供绕过风控、群发、模拟人工的能力。

## 协议与作者

GNU AGPL-3.0 · JAY MA · majiaao@kylinmake.cn
