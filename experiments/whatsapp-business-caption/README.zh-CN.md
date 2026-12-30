# WhatsApp Business 通话媒体桥 · 下一代研发原型（本机测试）

## 结论
本原型已通过两条实际 WebRTC/ICE/DTLS-SRTP/Opus 音频腿的双向媒体验证。线路内两名参与者独立 24kHz PCM 会话，经可替换 provider 流式处理后，译音送往对方的 WebRTC 轨道；未把原音混回或串送。测试源是人工合成频率标记，provider 是确定性标记变换，**不是实际语言翻译，也不是已接通 WhatsApp 的通话**。无 Meta、OpenAI、STUN、TURN 外部调用，未使用客户、账号、密钥或私聊数据。目录独立，未修改上一轮候选版本。

## 运行
Python 3.12 Linux 实测：

```sh
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python test_media_bridge.py
```

每个 LoopbackPeer 实例使用固定 aiortc/aioice 版本的私有 gather hook，仅绑定 127.0.0.1，不枚举其他网卡；过滤实际 SDP 的连接地址、RTCP、候选并禁用 trickle ICE。不替换 ICE 连接检查、DTLS、SRTP、编码器、RTP 收发或重采样。实际 UDP 仅在同一台机器内传输，未运行 HTTP 信令器或外部拨号程序。最新输出见 `test-output.txt`。读数是接收连续 8 帧、含本地会话建连时间；不能视为语音同传耗时。负测拒绝外网 ICE、非本地媒体地址及重复 SDP；实际收发后注入畸形 PCM，确认两条 WebRTC 腿同时中止、音频缓冲清空；第二腿 SDP 完成但连接未建成时不提交媒体，超时关闭；关闭挂起或取消信令请求时执行有界独立清理，超时计数不冒充远端资源已释放。

## 结构
```
授权的商业 WhatsApp 媒体腿 A → Opus 解码 + 24kHz PCM → 独立 provider A→B → Opus 编码 → 已授权 Agent 媒体腿 B
已授权 Agent 媒体腿 B → Opus 解码 + 24kHz PCM → 独立 provider B→A → Opus 编码 → 商业 WhatsApp 媒体腿 A
```

`TwoLegBridge` 接收两个独立方向 provider，要求双方明确授权；拒绝复用同一 provider，两方 SDP 完成且 WebRTC 均 connected 后才提交音频，15 秒未完成接入则关闭，最长 600 秒；每方向输入、输出 PCM 缓冲上限 1 秒，输出以 20 ms 节奏播放。两条线路关闭、provider 错误和输出溢出均应终止双方，清除队列。不得将源轨道直接送给对方作为伪同传。

`StreamDirection` 的 `append(pcm)`、`events()`、`abort()` 方法契约与冻结候选 `backend/realtime_provider.py` 的 `RealtimeDirection` 对应；生产连接可在真实账户/收费/API 明确授权后，分别为 A→B、B→A 调用 `open_direction(target_language, consent=True, participant_id=...)`，只在两方均知悉并明确同意后创建。候选的 `configured()`、速率/容量/截止机制要保持。**本原型不调用该外部 provider，实际云音质和延迟未核实**。字段中的字幕事件未来送至已授权座席控制台，当前媒体桥仅使用音频事件。

## 接入正式 Meta 商业号仍未完成
- Meta Cloud API 商业号码需具备 Calling 资格；普通个人 WhatsApp、任意桌面伴侣设备无法由此直接接入。用户发起商业通话的当前支持消费者设备限于 Android/iPhone 手机（见官方资格说明）；Windows/Mac 可作为业务座席的独立浏览器端，不是手机原生个人 WhatsApp 通话。
- 优先以 Meta 公共测试号码进行用户主动拨入，需用户确认授权及测试身份；不自动向任何第三方拨号。调用开关默认关闭。Webhook 验签、WABA/号码绑定、重放隔离可沿用冻结候选 `backend/wa_calling.py`，但需把验证后的真实事件接入新 call-state manager。
- 官方入站流程：Connect webhook 中得到 SDP Offer，准备合法 SDP Answer；经授权后 pre_accept，等待实际连接成立，再 accept。两个 API 正常返回且媒体统计确有来回才算接通。申请通话授权与双方语音处理同意另行完成，不能把 pre_accept、签名验收或合成测试当成真实通话通过。
- 本原型为了安全只接受 loopback UDP ICE 候选，不可直接用外部 SDP；生产必须先审核网络拓扑和 Meta 支持的 ICE/TURN、UDP 端口及认证，建立可信目标地址限制、媒体防火墙、已授权座席信令、会话隔离、速率限制、异常断线和终止、隐私声明、同意撤销、容量及真实静音/延迟/回声测试。不可简单删掉验证即公开部署。暂未实现 SIP。
- 实际语音同传须真实流式 provider、合规配置、安全密钥管理（不得明文写入仓库或聊天）、真实两端用户授权；首选测试号 + 知情测试音频，先验收中英语义、完整度、专有名词和双向延迟，再评估正式上线。

参考： [Meta Business Calling 官方概览](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling)、[入站流程](https://developers.facebook.com/documentation/business-messaging/whatsapp/calling/user-initiated-calls)。


## 用户仅需查看对方实时中文字幕（第二种研发路径）

独立文件 `caption_probe.py` + `test_caption_probe.py`。运行：

```sh
.venv/bin/python test_caption_probe.py
```

该路径在**已授权的商业 WhatsApp 媒体接入端**旁路订阅来电方的入站音频，而不是建立翻译房间、向对方注入语音或要求客户安装额外软件。现有通话通路不变；来电者到业务侧的原始媒体轨道正常保留；业务人员原音正常发给来电者。旁路只把收到的 caller 音频送给独立 24kHz PCM provider，并且只读取 `translated_text` 事件，丢弃其输出音频，不建立返回来电方的译音通道。授权业务侧才可消费字幕队列；当前演示是本进程内消费 API，还没有客户端 UI 集成或实际认证系统。真实使用需经过授权、合规告知（尤其使用云引擎的处理同意）、正式商业号和媒体接入审核。

实际本机 Opus 测试使用 caller 400Hz、agent 700Hz；检测二者原音方向不变，字幕 provider 只收到 400Hz，故意输出的 1000Hz 译音标记未进入通话，停止字幕后正常媒体继续。中文内容是 fixture 标记，不是真实语音翻译。另验证未授权 viewer 被拒绝；无外部连接。详见 `caption-test-output.txt`。

**普通个人 WhatsApp 的现有通话不能通过此官方商业号码原型直接获得内置字幕。** Windows/Mac 本地应用音频采集权限方案是另一条路线，不能与本原型混为一谈；手机通话系统权限仍须遵循系统/平台规则。
