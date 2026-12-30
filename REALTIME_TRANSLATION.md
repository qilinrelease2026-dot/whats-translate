# 云实时双向同传 / Optional cloud live interpreter

本轮新增独立实时译音房 **/live-cloud**：双方分别选择自己要听到的语言，两个独立方向的音频流送到真实的专用实时翻译 API，接收另一位参与者的译音和字幕。开发端验证使用本地模拟上游，不代表云端翻译质量已验收。

- **不是个人 WhatsApp 原生通话录音/拦截器**。独立网页房间可在安全浏览器中运行；商务 WhatsApp 官方通话集成需要单独的 Meta Business Calling 媒体链路和正式授权。本功能不能声称接通它们。
- **不是本地模式**。/mobile-assets/live.html 的本地短语级路径与本页完全独立，默认所有云实时功能关闭；旧 ASR、翻译设置不会自动启用本页。开启后，本页经双方明确同意将连续麦克风音频（包括静音）发送到 OpenAI，包含可能敏感的通话内容，需遵守数据处理政策和当地法规。服务器不保存或记录音频、字幕或密钥；不代表云服务商保证零留存。
- 提供双向译音和目标字幕；不会播未翻译原声。源语言已经是目标语言时，服务可能不生成一部分译音。建议使用耳机减少回声，不依赖同传处理数字、价格、专有名词等关键承诺；独立核对。当前界面需要两个不同的目标语言，不能用于应急、医疗等高风险通话。
- 目前 13 种目标语：中、英、西、葡、法、日、俄、德、韩、印地、印尼、越、意。输入语言由专用 API 自动检测。
- 服务按使用量计费，不属于 ChatGPT 订阅。官方公布的费用为 **USD 0.034/音频分钟/方向**，双向均持续 10 分钟约 USD 0.68；不含可选源语转写、网络和其他费用。确认实际价格、API 额度、付款授权后才开启。当前 UI 不开启额外付费源语转写。

## 部署（管理员自行明确授权后）

先按普通后端安装依赖：

```sh
cd backend
python -m pip install -r requirements.txt -r requirements-realtime.txt
```

只在服务器的私有配置文件中设置以下项目；不要放到前端或提交至 Git：
```dotenv
GATEWAY_TOKEN=<自行生成的强随机网关密码>
REALTIME_PROVIDER=openai
ALLOW_CLOUD_REALTIME=1
REALTIME_OPENAI_API_KEY=<自行授权的专用项目API密钥>
ALLOW_REALTIME_SOURCE_TRANSCRIPT=0
```

**独立实时翻译 API 密钥绝不自动复用旧配置。** 设置项目预算和 API 限额。一个进程最多两个房间和四条翻译流，房间未加入时等待 2 分钟、通话上限 10 分钟；这些只是进程内防滥用措施，不是整体账单上限。部署必须是单一 worker，不能把此内存房间机制直接横向扩容。

本机开发可访问 http://127.0.0.1:8765/live-cloud（只允许真正 loopback 和匹配自身 Origin，请勿开放到局域网）。跨设备必须用可信 HTTPS 公网入口。设置 `REALTIME_PUBLIC_ORIGIN=https://translate.example.com`（精确协议、域名和端口，无路径或尾斜线），必须保留正确 Host；服务器实际收到 WSS scheme 并核验 Origin。

### HTTPS 终止的两种方式

1. 由 Uvicorn 直接 TLS：绑定仅允许的接口、安装受浏览器信任的服务端证书，禁用 proxy headers。例如（证书路径仅占位）：

```sh
uvicorn app:app --host 0.0.0.0 --port 443 --no-proxy-headers --workers 1 \
  --ssl-keyfile /secure/tls.key --ssl-certfile /secure/tls.crt --no-access-log \
  --ws-max-size 1048576 --ws-max-queue 4
```

2. 由同一主机可信反代终止 TLS：后端只能绑定 loopback，不允许用户直接访问后端端口，也不能信任公网 IP 或未经净化的 forwarded headers。可用下面的命令仅信任 loopback 反代的 Headers：

```sh
uvicorn app:app --host 127.0.0.1 --port 8765 --proxy-headers \
  --forwarded-allow-ips=127.0.0.1,::1 --workers 1 --no-access-log \
  --ws-max-size 1048576 --ws-max-queue 4
```

反代必须 **覆盖** 请求中的 `X-Forwarded-Proto` 和 `X-Forwarded-For`（不要使用不可信客户端传来的原值），Host、Origin 仍会在应用核验。Nginx TLS 虚拟主机示例：

```nginx
location / {
    proxy_pass http://127.0.0.1:8765;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 30s;
}
```

## 使用

1. 创建者打开 **/live-cloud**，选择要听的语言，填写网关密码并确认云端音频传输及费用。
2. 点击创建房间，将页面提供的一次性邀请链接只发给预期通话对象（含邀请秘密）。不使用 URL 查询参数，不公开该链接。
3. 对方打开邀请、选择另一种目标语言、了解并明确同意云端音频处理；两方均授权后才建立两个云翻译会话。
4. 双方授权后，页面在前台才申请麦克风权限；等待邀请时不申请或发送音频。浏览器暂停音频上下文时可再次点击启用麦克风。双方看到翻译已连接即可说话。浏览器用 AudioWorklet（兼容回退 ScriptProcessor）连续采集 PCM16 24 kHz 单声道，WebSocket 双向流动；对方收到译音及字幕，不需要等整条录音完成再上传。
5. 任何一方点击停止、通话期间将页面切到后台、退出页面或断开，两个方向都取消。麦克风权限撤销也会终止并清除本页字幕；静音会继续发送静音帧以保持实时流，仍可能计费，需要结束费用请停止通话。
6. 停止使用云功能时关掉管理员旗标并终止所有活跃房间；不要把 API 密钥分发给来宾。现版网络中断不自动续费重连，需创建新房间。

## 开发协议及验证

专用端点：`wss://api.openai.com/v1/realtime/translations?model=gpt-realtime-translate`。不是默认的通用实时助手端点。每位参与者的源麦克风单独建连接，`session.update` 设置对方希望听到的语言，持续 append 原始 PCM16 24 kHz 单声道；译音来自 `session.output_audio.delta`，字幕来自 `session.output_transcript.delta`。后台适配器不会自动重连、跟随重定向、回退云端或者记录协议载荷；可选源语转写的付费授权与云翻译分开。

```sh
cd backend
python -m unittest -v test_realtime_provider test_cloud_live
# 可选：浏览器实测用 synthetic fake media + 本地 WS fixture（无 API key）：
TEST_CHROMIUM=/path/to/local/chromium python test_cloud_browser.py
```

测试使用本地 WebSocket 假上游验证协议、两端独立音频和字幕路由、明示同意/鉴权/Origin、一次性邀请、停止清理及错误。浏览器测试用仿真音频检查页面和播放链路，不能证明模型翻译准确度或实际通话延迟。正式发布前需使用授权的独立项目 key、测试音频、真实设备及真实引擎测中英双方向、噪声、重叠说话、网络退化、术语、语义和延迟 p50/p95（每方向单独记录首次译音与完整译音）。不得直接测试真实客户通话。

官方资料：
- [Realtime translation guide](https://developers.openai.com/api/docs/guides/realtime-translation)
- [API server events](https://developers.openai.com/api/reference/resources/realtime/translation-server-events)
- [Model and pricing](https://developers.openai.com/api/docs/models/gpt-realtime-translate)
- [官方双向语音架构示例与语言、限制](https://developers.openai.com/cookbook/examples/voice_solutions/realtime_translation_guide)
