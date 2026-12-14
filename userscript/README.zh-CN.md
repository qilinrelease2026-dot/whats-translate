# 油猴脚本：一个脚本覆盖所有浏览器

[English](README.md) · [返回项目主页](../README.zh-CN.md)

浏览器插件（Manifest V3）只能装在 Chrome/Edge。**油猴脚本（Tampermonkey）能同时装在 Chrome、Edge、Firefox、Safari、Opera**——一份脚本解决 Firefox/Safari 用户用不了的问题。

---

## 它做什么

和浏览器插件功能一样：
- 收到的外语消息下方显示译文（中文/英文/俄文等 33 种）。
- 输入框点"译→发"，把你的草稿译成对方语言——**只填输入框，仍需你本人点发送**。
- 左下角 ⚙ 可改网关地址和我的语言。

不自动发消息、不模拟人工、不群发。

---

## 安装步骤

1. 先给你的浏览器装油猴管理器（免费）：
   - Chrome / Edge / Firefox / Opera：搜索 "Tampermonkey" 到对应应用商店安装。
   - Safari：App Store 搜 "Tampermonkey"（或用 "Userscripts"）。
2. 打开油猴面板 → 「添加新脚本」。
3. 把本目录 `whatsapp-translate.user.js` 的**全部内容**复制粘贴进去。
4. 保存（Ctrl+S）。脚本自动生效。
5. 打开 `web.whatsapp.com`，扫码登录，任意聊天即可看到译文。
6. 点左下角 ⚙ 设置网关地址（默认 `http://127.0.0.1:8765`，需先启动翻译网关）。

> 也可以把脚本文件拖进油猴面板，或在油猴设置里从本地文件导入。

---

## 和浏览器插件怎么选

| 你用的浏览器 | 推荐 |
|---|---|
| Chrome / Edge | 插件或油猴都行（插件有弹窗设置更方便） |
| Firefox / Safari / Opera | **只能用油猴** |

两者共用同一个翻译网关，功能一致。

---

## 合规

只做翻译显示与草稿翻译，不登录、不群发、不自动发送、不用非官方协议。消息始终由真人点发送。

作者：JAY MA · 邮箱：majiaao@kylinmake.cn · 协议：AGPL-3.0
