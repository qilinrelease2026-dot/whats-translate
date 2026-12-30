# WhatsApp Business 官方通话接入：第一阶段（信令探针）

本模块是 **可运行的官方信令接入骨架，不是已接通 WhatsApp 的实时同传**。默认关闭，独立于翻译网关和两人实时译音房，既不登录个人 WhatsApp，也不捕获其他应用音频，不发送 Graph API 请求，不接听、呼叫、录音或传输真实通话音频。

## 已实现 / 待实现

| 项目 | 状态 |
|---|---|
| 官方 GET 验证挑战 | 已实现、离线验证 |
| POST 原始字节 HMAC-SHA256 签名 | 已实现、离线验证 |
| 指定 Business Account ID、Phone Number ID 的租户隔离 | 已实现、离线验证 |
| 批量 calls / statuses、connect/terminate/RINGING/ACCEPTED/REJECTED 解析 | 已实现、离线验证 |
| 单路双向音频 WebRTC SDP 结构校验（Opus、G.711、ICE、DTLS/SRTP 参数） | 已实现有限结构校验；不是完整 SDP 协商 |
| 构造入站 Graph 请求 pre_accept/accept/reject/terminate | 纯函数离线验证，不发网络请求 |
| 过期 connect 忽略、有限内存摘要去重 | 已实现，不保证跨进程或重启的持久去重 |
| 官方测试号连接、媒体端点、双向实时译音 | **待集成和实际验收** |
| 商业号码接通、生产部署 | **未执行** |

## 不需要外部账号的离线自检

在项目目录按原有方式安装 backend/requirements.txt（本探针本身只用现有 FastAPI / Python 标准库，测试使用已有 HTTPX），然后：

```bash
cd backend
PYTHONDONTWRITEBYTECODE=1 python -m unittest -v test_wa_calling
```

所有测试数据和凭据为虚构；测试客户端走本地 ASGI，不发送任何网络请求。默认关闭时 GET、POST 均返回 404。开启时坏签名、错误账户/号码、畸形 JSON、重复字段、超限载荷、错误 SDP 会被拒绝。成功验证仅返回 `call_accepted:false`、`media_connected:false`；HTTP 200 表示 Webhook 已收到，**不是电话已经接通**。

## 本地开发模式（仍不拨打或接听）

设置环境变量即可启动独立探针，不用改网关 app.py，也没有第三方付费依赖：

- `WA_CALLING_PROBE=1`：显式启用（默认 0 / 不存在）。
- `WA_APP_SECRET`：Meta 应用密钥；离线实验请用独立的测试随机串，不使用真实密钥。
- `WA_VERIFY_TOKEN`：至少 16 字符的独立随机验证串，不与 App Secret 相同。
- `WA_ACCOUNT_ID`：指定 WhatsApp Business Account 数字 ID，不是用户手机号。
- `WA_PHONE_NUMBER_ID`：该商业号码的数字 ID，不是显示的号码。
- 缺失或不符合要求的配置无法启动开启模式。禁止把密钥写进源码、Git、测试数据、README、聊天或截图。

仅本机监听，避免 GET 验证串出现在访问日志中：

```bash
cd backend
# 已安全注入上述环境变量后：
python -m uvicorn wa_calling:app --host 127.0.0.1 --port 8766 --no-access-log
```

路径 `/webhooks/whatsapp/calls`，GET 官方验证；POST 只接收签名 JSON，单请求最大 512 KiB、单 SDP 最大 32 KiB、每请求最多 1000 call/status 事件。最近事件去重仅在当前进程内存保留有限摘要（最多 4096 条、300 秒，无呼叫 ID/联系信息/SDP 的磁盘记录）；connect 时间超过 60 秒或未来超过 30 秒时不计入有效事件。探针只返回总数，不回传原始 webhook、电话号码、SDP、签名或密钥。

若以后由反向代理暴露测试端点：需要受信 TLS 证书，配置精确路径、请求大小/速率限制、请求超时，禁止查询串及请求体/签名日志；不要启用代理重写请求体。只绑定经所有者许可的**隔离测试号与测试应用**，禁止把本骨架配置给生产号码。启用探针不会自动连接媒体，也不会在来电超时前接听。

## 官方测试号下一轮验收（需账号所有者明确授权）

1. Meta 开发者控制台配置独立 Cloud API 商业号码（不是普通个人 WhatsApp）；创建有效权限应用（`whatsapp_business_messaging`），绑定正确 Messaging account、Business Phone Number ID，并使用专门的公共测试号 (PTN) 与事先同意的测试方手机号允许名单。公共测试号免正式商业号码 2,000 唯一收件人/日门槛；Tech Partner 可用 Sandbox。不要主动联系真实客户。
2. 等正式媒体桥可用后才开启 Calling 特性，与所有者确认只使用测试号；Graph/Webhook 模式订阅 `calls` 及相应 Messaging account，并在后台配置 HTTPS Webhook 验证。不要同时选择 SIP 信令模式；SIP 模式需独立符合要求的 TLS/SRTP/digest 服务器，开启后 Calling Graph endpoints 不可用。
3. 测试号先做真实官方 GET 验证。检查接收的 POST 是否通过 raw-body HMAC、WA_ACCOUNT_ID 与 WA_PHONE_NUMBER_ID 匹配。对方允许名单及双向翻译的参与者知情同意要另外在未来会话控制器实现；签名/租户验证不等于呼叫许可。终止当前测试可以由任一方挂断。
4. 未来媒体桥需要完整 WebRTC PeerConnection（ICE、DTLS/SRTP、Opus/G.711 协商），不可使用本探针的 SDP 字符串校验代替协议栈。验证媒体端点、候选地址和真实网络路由后的 SDP answer 由媒体库生成；握手必须使用 TLS、SRTP，严禁把网络候选当任意代理 URL，限制合法媒体网络。建立持久防重放、状态机、一次性授权、跨进程会话隔离。Meta 推荐先 pre_accept 再 accept，两个请求必须使用相同真实 SDP answer；要在官方接听时限内回应。当前纯函数 `build_inbound_action` 只生成请求体供未来控制器使用；没有 Graph API URL、访问 token 或网络发送方法。
5. 接入翻译媒体端点：将远端 PCM/Opus 解码重采样至已配置 ASR 的音频格式，翻译为客服目标语言，再生成 TTS，发送到客服端；客服麦克风反向翻译并生成语音送入 WhatsApp 媒体通道。两个方向队列独立，严格禁止回声反馈、旧会话残余、音频跨房间泄露。当前两人译音房不是此桥接，浏览器本地 TTS 不能直接替代服务端 RTP 音轨。
6. 只有在 iPhone 与 Android 各一次合法测试来电、客服端 Windows 与 Mac 各一次双向测试及网络切换/挂断回收通过后，才能宣称正式 WhatsApp Business 同传可用；测量两个方向首个译音延迟 p50/p95，并核验数字、金额、姓名准确性和参与者是否能听见译音。真实客户流量之前必须完成安全、权限、可用性及隐私审查。若采用外部语音翻译服务，另行取得明确知情授权，确认处理地、费用、留存政策。保留关闭 Calling、撤回测试配置的方案。

## 平台和收费的硬边界

- Meta 目前官方 Cloud API Calling 接收消费者 iPhone / Android 手机（含手机伴随设备）的来电，不支持消费者 Windows/Mac/Web 客户端发起此类通话；独立商业客服端可另外使用网页。个人 WhatsApp 私聊不是该接口的接入对象。
- iOS 普通第三方应用无权捕捉其他应用当前通话麦克风输入。安卓普通应用亦无权捕获通信类音频；系统级厂商功能（如部分 Samsung Galaxy 的 Call Assist）不同于一般第三方应用接口。
- Meta 的用户发起来电免费；商业号码主动呼叫按被叫号码国家、累积用量、六秒脉冲计费，需要有效支付方式，并受地区/许可限制。测试号的实际资格、收费及权限仍需账号所有者核对。当前模块不支持主动呼叫，故不会产生 Calling API 呼出费用；翻译引擎和基础设施成本另计。
- Meta 自家 Call Transcription 当前在通话结束后提供转写文档，不能当作实时翻译输入。实际同传必须接入媒体层。

## 官方资料（2026-12-30 核实）

- [Calling API 架构、资格与测试号码](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling)
- [Webhook 验证、签名与接收](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint)
- [用户发起来电与移动设备限制](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/user-initiated-calls)
- [商业呼出与消费者许可](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/business-initiated-calls)
- [官方 API/SDP 示例](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/reference)
- [SIP 独立配置](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/sip)
- [计费](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/pricing)
- [通话结束后转写](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/call-transcription/)
- [iOS 当前通话麦克风限制](https://developer.apple.com/documentation/avfaudio/avaudiosession/setactive%28_%3Aoptions%3A%29)
- [Android 音频录制限制](https://developer.android.com/reference/android/media/AudioAttributes)
- [三星部分设备系统级 WhatsApp 同传](https://www.samsung.com/us/support/answer/ANS10000935/)

### 单人字幕本机媒体实验

实验代码见 [experiments/whatsapp-business-caption](experiments/whatsapp-business-caption/README.zh-CN.md)。两路本机 WebRTC/Opus 音频原样互通，旁路仅将授权来电语音送至字幕提供者；对方无需安装，也不会收到译音，关闭字幕不结束原通话。独立合成媒体测试 6 项通过。**这是本机实验，不连接真实商业号码、不证明真实翻译准确度或同机个人 WhatsApp 通话接入，也不是生产认证。** 必须另行完成官方号码、媒体信令/认证、实际引擎和设备验收后才可部署真实服务。
