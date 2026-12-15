# 安卓：收到消息自动出译文（通知实时翻译）

不装插件、不改 WhatsApp、不 root。用免费的自动化 App 监听通知，客户发来外文消息，通知栏直接显示译文。设置一次，之后全自动。

## 原理

WhatsApp 来消息 → 系统通知里带着原文 → 自动化 App 抓到通知 → 调用本项目的翻译端点 → 把译文作为新通知弹出。

全程只读取系统通知、只调你自己的翻译服务，不碰 WhatsApp 账号、不自动回复、不模拟人工。

## 已部署的网关（可直接用）

项目自带一个已上线的网关，无需自己部署，直接填这个地址即可：
```
https://whats-translate-gw-31070.app.workbuddy.host/api/t?sharecode=Q53VAFNIND
```
下方 URL 里的 `http://<你的网关地址>:8765/api/t` 换成上面这行即可（`sharecode` 参数要保留）。

## 准备

1. 安装 **MacroDroid**（免费版够用，应用商店搜「MacroDroid」）。
2. 翻译网关用上面已部署的地址，或自己部署（本地 `127.0.0.1` 手机连不上）。
3. WhatsApp 通知须显示消息内容：WhatsApp → 设置 → 通知 → 开启「显示预览 / Show previews」。

## 配置（一次，约 5 分钟）

在 MacroDroid 新建一个宏（Macro）：

**触发器 Trigger**
- 选 `Notification Received`（收到通知）
- App 选 `WhatsApp`
- （可选）勾选「只匹配包含文字的通知」

**动作 Actions**（按顺序加 3 个）

1. `HTTP Request`
   - Method: `GET`
   - URL 填：
     ```
     https://whats-translate-gw-31070.app.workbuddy.host/api/t?sharecode=Q53VAFNIND&text={notification_text}&to=zh
     ```
   - `{notification_text}` 是 MacroDroid 的变量，在文本框里点右侧变量按钮选「Notification text」插入。
   - 若变量含中文/西语等特殊字符，MacroDroid 的 HTTP 动作会自动 URL 编码；不放心可加一个「URL Encode」动作处理后再拼接。
   - 响应存到变量：新建一个字符串变量 `translated`，把响应体（Response）存进去。

2. `Set Clipboard`（可选，方便复制译文回 WhatsApp）
   - 内容填变量 `translated`

3. `Show Notification`
   - 标题：`译文 / Translated`
   - 内容：变量 `translated`

**约束 Constraints**
- 建议加 `Screen is off` 或按需要，避免刷屏（可选）。

保存并启用宏。之后客户发西语/俄语/任意外文消息，通知栏会紧接着弹一条中文译文。

## 网关地址

- 同一 WiFi 测试：填电脑内网 IP，如 `http://192.168.1.10:8765`
- 正式使用：把网关部署到公网服务器（见主 README 部署说明），填 `http://你的域名` 或 `https://你的域名`

网关默认只监听 `127.0.0.1`，手机要连需改成 `HOST=0.0.0.0`（`.env` 里设置），并确保防火墙放行 8765 端口。公网务必加 HTTPS 和访问口令，避免别人白嫖你的翻译额度。

## 双向使用

- **看**：上面的宏自动把收到的外文译成中文弹通知。
- **写**：手机页 `/m` 现在**只做语音听译，没有文字输入框**。写消息请用文字端点：把上面宏里的 `to=zh` 改成 `to=en`（或 es / ru / ar / pt），在 MacroDroid 里用「剪贴板内容」当 `text` 变量，返回纯文本后复制到 WhatsApp 发送框；或直接在电脑插件里输入中文点「译→发」。长按译文通知也可复制中文。

## 语音消息（已可用）

手机页 `/m` 现在**整页就是一个大按钮的听译页**（没有文字框、没有菜单、没有卡片），线上网关也启用了免费本地转写引擎（`asr: ["local"]`）。用法：

1. 打开 `https://whats-translate-gw-31070.app.workbuddy.host/m?sharecode=Q53VAFNIND`（可加到桌面成 PWA）。
2. 播放 WhatsApp 语音条的同时点大按钮「🎤 点一下开始，说完再点一下」→ 再点一下结束；或点「📁 选语音文件」直接转已保存的语音。
3. 自动显示中文大字译文 + 原文小字，**并自动复制到剪贴板**，可直接粘贴。

说明（如实）：WhatsApp 原生 App 的语音条无法被第三方自动抓取（系统沙盒限制），这一步需要你录音或选文件。识别走免费本地模型，不花钱；首次转写稍慢。也可以自己部署带模型的网关替代线上演示地址。

## 语音半自动：收到语音条自动弹中文译文（MacroDroid）

上面「手动点一下」之外，还能用 MacroDroid 做到**接近自动**：你只需把语音条另存一次，之后转写、翻译成中文、弹通知全自动。

### 先把边界说清楚（重要，避免误解）

- 开源 App **anti-vocale** 能做到「语音到达即自动转写、零点击」，靠的是**原生 App 的两个特权**：`FileObserver` 监听 WhatsApp 语音文件夹 + 系统文件夹授权（SAF）。这需要在手机里**专门装一个 App**。
- **MacroDroid / Tasker 免费版做不到真·零点击**：系统通知里只有「语音消息 / Voice message (0:04)」这类**文字**，既不给你语音文件路径，也不给音频字节；免费 MacroDroid 也没有「文件被创建」触发器。所以任何声称「只靠通知就能自动抓语音条」的说法都不成立。
- 我们的折中方案是**半自动**：你在 WhatsApp 里把语音条**另存/转发到**一个固定文件夹（多这一步），之后由宏自动完成「转写 → 译中文 → 弹通知」。

全程合规：**不登录任何账号、不自动发消息、不碰消息加密、不模拟人工操作**；译文只作为**一条新通知**显示，不改写、不替换 WhatsApp 里的原消息。

### 准备（一次）

1. 在手机文件管理器里建文件夹：`Download/WTVoice`。
2. 首次运行时，MacroDroid 会请求访问该文件夹，选「允许 / 使用此文件夹」。
3. 网关用已部署地址（下方 URL 已含 `sharecode`，勿删）：
   ```
   https://whats-translate-gw-31070.app.workbuddy.host
   ```

### 宏 A（可选）：收到语音时提醒你另存

- **触发器**：`Notification Received` → App 选 WhatsApp → 匹配文本包含 `Voice message` 或 `语音`。
- **动作**：`Show Notification`，标题「检测到语音」，内容「请把这条语音另存到 Download/WTVoice」。
- 作用：避免你忘记另存；不需要可跳过此宏。

### 宏 B（核心）：轮询文件夹 → 上传 → 弹中文译文

- **触发器**：`Regular Interval`（定期触发），间隔设 `30 秒`。
  （免费版没有「文件被创建」触发器，所以用定时轮询代替。）
- **动作**，按顺序：
  1. `File Operation` → `List Files` → 目录填 `/storage/emulated/0/Download/WTVoice`，把文件列表存入变量（如 `files`）。
  2. `For Each` 遍历 `files`，对每个新文件（`*.opus / *.ogg / *.m4a / *.aac / *.mp3` 等音频）：
     - `HTTP Request`
       - Method: `POST`
       - URL：
         ```
         https://whats-translate-gw-31070.app.workbuddy.host/api/transcribe/upload?sharecode=Q53VAFNIND&source=&target=zh&plain=1
         ```
       - Content Type: `multipart/form-data`
       - Content Body → **从文件（from file）** → 选择当前遍历到的语音文件，字段名填 `file`
       - 勾选 `Block next action until complete`
       - 响应存入字符串变量 `zh`
     - `Show Notification` → 标题「语音译文」，内容填变量 `zh`（即 `result_text`，中文译文）。
     - （可选）处理完后把文件移动/删除到 `WTVoice/done`，避免下次重复上传。
- **约束 Constraints**（可选）：加 `Screen is off` 或仅在充电时运行，减少耗电。

保存并启用宏 B。之后你每次把语音另存到该文件夹，约 30 秒内通知栏就会弹出中文译文。

### 端点说明（供排查）

上传接口：`POST /api/transcribe/upload`（也支持把音频作为原始二进制 body 直接 POST，`Content-Type: audio/ogg`）。
- 请求：multipart 字段 `file`（音频文件）；可选 query `source`（源语言，留空自动检测）、`target`（默认 `zh`）、`translate`（默认 `true`）、`plain`（`1` 时直接返回纯文本译文，方便通知显示）。
- 返回（JSON）：
  ```json
  {"ok": true, "text": "Where is my order?", "translated": "我的订单在哪里？", "result_text": "我的订单在哪里？", "source": "en", "target": "zh", "engine": "local"}
  ```
  `result_text` = 译文（有译文时）或原文（未翻译时），通知里直接取这个字段即可。
- 识别失败时返回 `{"ok": false, "error": "..."}`，**不会编造假译文**。
- 免费版 MacroDroid 上限 5 个宏：宏 A + 宏 B 会占 2 个，加上文字翻译宏共 3 个，仍在免费额度内。

### 已做到 / 做不到（如实）

| 场景 | 是否支持 |
|---|---|
| 监听文字消息并自动译中文弹通知 | ✅ 全自动（见上文「通知实时翻译」宏） |
| 语音条：另存到文件夹后自动转写+译中文+弹通知 | ✅ 半自动（本节宏 B） |
| 语音条：到达即零点击自动转写（anti-vocale 式） | ❌ 需原生 App + 文件夹授权，MacroDroid 免费版做不到 |
| 拿到发送者姓名 / 自动回复 / 读取加密内容 | ❌ 不做，合规红线 |

说明：转写走网关的免费本地引擎（`asr: ["local"]`，faster-whisper），首次转写稍慢；译文走网关翻译链路（可配 GLM / 自托管 LibreTranslate / MyMemory 兜底）。也可以自部署网关替代线上演示地址。
