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
- **写**：打开网关的 `http://<地址>/m` 手机页（可加到桌面成 PWA），输入中文译成对方语言，复制后发到 WhatsApp。也可长按上面的译文通知复制。

## 语音消息（已可用）

手机页 `/m` 已加语音区，线上网关也启用了免费本地转写引擎（`asr: ["local"]`）。用法：

1. 打开 `https://whats-translate-gw-31070.app.workbuddy.host/m?sharecode=Q53VAFNIND`，找到「🎤 语音转文字」卡片。
2. **听对方的语音**：播放 WhatsApp 语音条的同时点「开始录音」→ 再点停止；或把语音条保存/转发成音频文件后点「选语音文件」。
3. 网关自动转写成原文 + 中文译文，分别显示，可复制译文。

说明（如实）：WhatsApp 原生 App 的语音条无法被第三方自动抓取（系统沙盒限制），这一步需要你录音或选文件。识别走免费本地模型，不花钱；首次转写稍慢。也可以自己部署带模型的网关替代线上演示地址。
