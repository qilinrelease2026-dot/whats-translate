# WhatsTranslate 外贸多语言翻译助手

[English](README.md) · [跨平台安装与迁移](CROSS_PLATFORM.md) · [快速指南](GUIDE.html) · [离线短语模型](LOCAL_PHRASE.md) · [云实时译音](REALTIME_TRANSLATION.md) · [WhatsApp Business 官方接入](WHATSAPP_CALLING.md)

JAY MA 的 AGPL-3.0 开源翻译网关。响应式可安装网页工作台支持手动文字双向翻译、录音/音频上传和译文复制；桌面 Chromium 扩展可选辅助 WhatsApp Web。永不自动发消息，发送前由用户审查确认。

## 快速开始

1. 安装 Python 3.11 或更高版本，在虚拟环境执行 `python -m pip install -r backend/requirements.txt`。
2. 将 `.env.example` 复制到 `backend/.env`。文字翻译：配置可信自托管 LibreTranslate 地址及 `TRUST_LIBRETRANSLATE=1`。音频：配置 `ASR_LOCAL=1`（首次须下载模型）或明确可信自托管 ASR。也可按 [LOCAL_PHRASE.md](LOCAL_PHRASE.md) 手动安装实验性中英离线模型（Vosk/Argos），没有可用引擎时会明确提示不可用。
3. 执行 `python backend/app.py`，打开 `http://127.0.0.1:8765/m`。
4. 跨设备使用时，应部署 HTTPS 网关并设置强随机 `GATEWAY_TOKEN`，用户在可信网页或扩展设置内输入。禁止公开匿名网关或在聊天中分享密钥。

默认 local_only，不将内容自动降级到云服务。仅管理员明确许可时才切换 api_first 和相应 ALLOW_CLOUD_* 开关；原文/音频会发送给所配置的云服务。旧 MyMemory GET 兜底退役。自托管服务可能在另一台可信电脑上，不等于所有数据只留在手机。

## 本轮新增：双向语音翻译

两人通过独立私密网页房间交流，可以手动把邀请发给 WhatsApp 联系人。**不是读取个人 WhatsApp 通话，不是 WhatsApp 原生通话同传。**

| 入口 | 能力 | 当前状态 |
| --- | --- | --- |
| /m → 双向分句语音翻译（`/mobile-assets/live.html`） | 双方短句识别、双向翻译、字幕、对方浏览器本地译音播放。 | 双端路由及安全测试通过；实验离线模型已实际测试，但识别准确度与等待时间未达到生产级。不是逐词同传。 |
| `/live-cloud`（可选） | 双方连续麦克风音频进入独立实时翻译 API，接收流式译音和字幕，不必等完整短句上传。 | 已做无真实 API 费用的本地协议测试；真实付费服务和真机效果未验收。默认关闭、单独计费，需管理员及双方明确同意。 |
| WhatsApp Business Calling | 官方签名校验、账户隔离、信令与 SDP 结构探针。 | 只有离线可验收的信令骨架；未连接官方媒体、未接听或拨号、未发送 Graph API。 |

### 立即使用本地分句房

从项目根目录运行：
```sh
python -m pip install -r backend/requirements.txt
# 将 .env.example 复制到 backend/.env，配置可信引擎
python backend/app.py
```

- 若想试验完全自托管的中英路径，安装 `backend/requirements-local.txt`，按 [离线模型安装](LOCAL_PHRASE.md) 下载并手动配置模型。也可配置 faster-whisper 或可信自托管 ASR，以及可信 LibreTranslate；保留 `ASR_MODE=local_only`、`TRANSLATE_MODE=local_only`。分句房禁止普通云引擎降级。
- 浏览器打开 `http://127.0.0.1:8765/m`，进入双向分句房，选择双方语言、创建房间并手动复制邀请给对方。对方无需管理员网关令牌。两人都连接后各自允许并开启麦克风，短句自动翻译，浏览器安装匹配的本地语音才播放译音，否则看字幕。建议耳机、页面保持前台。结束时停止麦克风或退出房间，邀请对本角色最长有效两小时，不公开分享。
- 不同设备连接必须经可信 HTTPS/WSS 网关：设置强随机 `GATEWAY_TOKEN`、精确 `LIVE_PUBLIC_ORIGIN=https://你的域名`（真实域名、无路径和末尾斜线）；单一后端进程。若同机 TLS 反代，设置 `HOST=127.0.0.1` 与 `TRUST_LOOPBACK_PROXY=1`，后端端口不得对公网开放，反代必须覆盖 Forwarded 头并保留 Host。参见 [HTTPS 设置与反代示例](REALTIME_TRANSLATION.md#https-终止的两种方式)。
- 真正连续流式译音另按 [REALTIME_TRANSLATION.md](REALTIME_TRANSLATION.md) 配置独立 API 与预算，完成双方知情同意；不自动复用旧密钥或付费服务。接真实商务 WhatsApp 通话还需要 [Meta 官方媒体桥接](WHATSAPP_CALLING.md)，个人通话无此接入方式。

以下是四端预期使用方式，生产前需真机验收：

| 平台 | 使用方式 |
| --- | --- |
| iPhone | Safari 打开 /m，分享 → 添加至主屏幕 |
| Android | Chrome 打开 /m，菜单 → 安装或添加至主屏幕 |
| Windows / Mac | 现代浏览器打开 /m；可选安装 PWA；浏览器权限不支持录音时可用文件上传 |
| 桌面 WhatsApp Web | Chromium 扩展解压加载；配置可信网关、令牌、目标语种；自动翻译收到消息/播放语音为 opt-in |
| 其他桌面浏览器 | 可选支持的用户脚本管理器；参考用户脚本文档 |

不访问手机 WhatsApp 原生聊天，不使用原生桌面调试端口注入；手机将原文复制到工作台，确认译文后手动粘贴发送。

## 迁移与验收

旧 GET /api/t 退役，以避免原文进入日志/URL。自动化改用 POST JSON，检查状态码及 ok；音频检查 translate_ok、demo。详细参数与隐私说明见 [CROSS_PLATFORM.md](CROSS_PLATFORM.md) 和 [English API guide](README.md)。

本地回归：
```sh
cd backend
python _test.py
python _asr_test.py
python -m unittest -v test_upgrade test_live_rooms test_local_phrase test_realtime_provider test_cloud_live test_wa_calling
```
合成数据与本地模拟服务测试不是四平台真机验收，更不是翻译质量验收。真实离线引擎基准见 [LOCAL_PHRASE.md](LOCAL_PHRASE.md)；不允许仅凭译文非空就判定准确。生产前须验证实际引擎、双向首次译音延迟、噪声、语义、数字/金额/日期、录音、播放、PWA 安装与 WhatsApp Web 行为。当前不应直接用于真实客户通话。
