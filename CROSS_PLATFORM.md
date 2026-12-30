# WhatsTranslate · 跨平台升级候选版

## 快速开始
Python 3.11+ + `python -m pip install -r backend/requirements.txt`；复制根目录 `.env.example` 至 `backend/.env`，启动可信翻译/转写引擎后执行 `python backend/app.py`。默认仅允许本地/明确标记可信的自托管引擎；没有引擎时明确提示不可用，不返回原文冒充译文。模型首次下载需联网且可能耗时；下载不等于把聊天内容上传。

访问 `http://127.0.0.1:8765/m`，或由管理员部署 HTTPS 网关后访问其 `/m`。远程部署需强随机 GATEWAY_TOKEN，令牌通过 HTTPS 输入，并在设备/网关妥善保护。不要公开网关，不要用未经验证的代理。

- iPhone Safari：打开 /m 后分享 → 添加至主屏幕；复制、粘贴内容，手动翻译，手动复制发送。若麦克风/录音不支持，使用音频文件入口。
- Android Chrome：打开 /m 后菜单 → 安装应用／添加至主屏幕；同样支持文字及录音/上传。
- Windows、Mac：现代浏览器打开 /m；可选浏览器支持的 PWA 安装。Chromium 浏览器也可从 extension 目录加载解压扩展，设置可信网关、访问令牌、目标语种；自动文字处理、播放后语音转写默认关闭，主动启用再使用。桌面扩展依赖 WhatsApp Web 页面结构。用户脚本可使用但推荐 PWA/扩展；用户脚本只应在可信页面下启用，远程 API 需配置精确 CORS_ORIGINS（例如 https://web.whatsapp.com）；不信任任意 Origin；本机跨域插件若需要，则使用 GATEWAY_TOKEN；用户脚本令牌仅保留在该次会话内。
- 不声称支持访问 iPhone／Android 上 WhatsApp 原生聊天或自动发消息，不使用调试端口注入桌面原生客户端。

## 第二轮：双向语音翻译模式与真实边界

1. **本地/可信自托管短语房**：[LOCAL_PHRASE.md](LOCAL_PHRASE.md)。在 /m 点“双向分句语音翻译”，或打开 `/mobile-assets/live.html`。两端本人分别开启麦克风，短句以 16 kHz 单声道 PCM16 WAV（单段最大八秒）提交，后台识别与翻译，接收端显示字幕并用匹配的本地浏览器语音播放。如果缺匹配本地语音则字幕可用，绝不静默改用在线合成；任意一方掉线时停止向其转发。它是独立房间的双向分句翻译，不是逐词实时同传，也不捕获 WhatsApp 音频。已实现能力令牌、一次性 WS 会话（两分钟内使用）、房间隔离、有限大小和并发、取消晚结果；进程内房间最长两小时，不持久化聊天内容。邀请码仍然是敏感凭据，必须只分享给预期对象。实验 Vosk/Argos 中英语音识别的实测准确率与延迟未达到生产商业通话验收，较强 ASR/可信翻译服务仍需独立验证。
2. **可选云端真正连续译音流**：[REALTIME_TRANSLATION.md](REALTIME_TRANSLATION.md)。独立入口 `/live-cloud`。双方向持续传送麦克风 PCM 到专门实时翻译 API，返回流式音频与字幕；默认关闭，独立 API key 与管理开关、双方明确同意、独立 API 费用及隐私审查后才能开启；未实测真实云提供商质量/延迟。并非 ChatGPT 订阅包含功能、本地引擎或 WhatsApp 接入。
3. **Meta 官方商业号信令探针**：[WHATSAPP_CALLING.md](WHATSAPP_CALLING.md)。仅开发者离线签名挑战、租户/号码校验、信令和有限 SDP 结构检查。未连接任何实际 WebRTC/SIP 媒体、Graph API、生产号码或真实客户；普通个人 WhatsApp 通话无法通过这一路径接入。只有官方 Business Calling 授权测试号加真正的媒体桥并完成验收后，才能宣称官方 WhatsApp 商业通话翻译。

### 安装与跨设备使用

```sh
python -m pip install -r backend/requirements.txt
# 将 .env.example 复制到 backend/.env，然后私下配置所选引擎
python backend/app.py
```

- 选择完全自托管的实验中英模型时，另执行 `python -m pip install -r backend/requirements-local.txt`，按 [模型安装指南](LOCAL_PHRASE.md) 下载并配置 `LOCAL_VOSK_ROOT`、`LOCAL_MT_ROOT`。有更强 faster-whisper 时可显式配置 `ASR_LOCAL=1`；首次加载需预热。原自托管 ASR / LibreTranslate 方式仍支持。
- 创建者通过 /m 建房、选择双方语言、手动发邀请码；来宾只需私密邀请，不需网关管理员令牌。双方到达后再授权麦克风，建议戴耳机，页面在前台，留意设备本地语音和权限；结束即停止。两台手机或电脑使用各自浏览器打开同一可信 HTTPS 网关。
- 生产/跨设备配置：为创建房间设置强随机 `GATEWAY_TOKEN`；分句房远程设置精确 `LIVE_PUBLIC_ORIGIN=https://translate.example.com`（例示占位，需真实域名）。HTTPS/WSS 为必须。由可信同机反代时后端绑定 `HOST=127.0.0.1`，显式 `TRUST_LOOPBACK_PROXY=1`，只信本机反代覆盖的 forwarded headers，正确保留 Host 及 Origin，启用 WebSocket Upgrade，不直接开放后端端口；仅运行一个 worker（房间状态为进程内）。具体命令与 Nginx 示例见 [REALTIME_TRANSLATION.md](REALTIME_TRANSLATION.md)。直接 CLI 启动时同样设置受信 TLS/反代策略、`--workers 1 --ws-max-size 260096 --ws-max-queue 4 --no-access-log`，禁止记录正文或邀请/凭据。
- 没有合法、实际授权的真实客户试用；四端浏览器运行测试不等于真机；尤其 iOS/Android 可能不允许后台麦克风或无合适本地播放音色。重要价格、数量、日期、订单号必须再次核对，正式发布前完成真实两方向语义与首译音延迟验收。

## 迁移与数据处理
- 本地模式失败不会降级到公共云。远程云引擎需经管理员显式切换 api_first + ALLOW_CLOUD_TRANSLATION=1 / ALLOW_CLOUD_ASR=1。配置云时原文/音频会发给对应引擎；仅选择你认可的服务。以前的 MyMemory GET 兜底已移除，不再轮换额度邮箱。
- 本地翻译需配置自托管 LibreTranslate 并设置 TRUST_LIBRETRANSLATE=1。语音可使用 ASR_LOCAL=1 或明确可信自托管 ASR；无引擎则没有可用翻译/转写。自托管指管理员可信的设备/服务，不等于数据永远停留在手机。
- 旧 GET /api/t 不再接收原文，旧快捷指令与 MacroDroid 需改 POST JSON `{"text":"...","source":"","target":"zh"}` 到 /api/t，按需 Authorization: Bearer TOKEN；只有成功返回译文（失败非 2xx）。/api/translate 返回 JSON ok；必须检查 ok。语音 JSON 同时检查 ok、translate_ok 和 demo。
- PWA 不自动读取剪贴板、消息或音频；离线仅缓存静态壳，不存 API、原文、译文、令牌。扩展旧持久化聊天缓存会清理，新缓存仅驻留当前页面内存；令牌存于扩展本机储存。不要把令牌粘贴在聊天里。
- 生产启用前须完成真实 iPhone / Android / Windows / Mac 的录音、PWA 安装与 WhatsApp Web 手动操作验收；自动化浏览器模拟并非真实设备认证。


- 日志隐私：应用内启动默认关闭访问日志；若直接使用 uvicorn CLI，请加 `--no-access-log`，反代/网关日志也禁止记录查询串或请求正文（旧客户端误用 GET 仍可能带原文）。
