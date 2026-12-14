/*
 * WhatsTranslate - inject the userscript into the official WhatsApp Desktop
 * (Windows build is web-based/Electron; macOS native build is NOT supported).
 *
 * How it works:
 *   1. The launcher starts WhatsApp Desktop with --remote-debugging-port=9222.
 *   2. This script connects to the Chrome DevTools Protocol (CDP) on that port.
 *   3. It finds the web.whatsapp.com renderer and injects the SAME userscript
 *      used by Tampermonkey (the userscript header is just a comment; GM_*
 *      calls fall back to localStorage in this environment).
 *
 * Compliance: the injected script only displays translations and fills the
 * compose box. It never sends messages, never impersonates a human, never
 * touches non-official protocol clients. Uses the app's own logged-in DOM.
 *
 * No app.asar repackaging, no cookie theft, no iframe. Node 22+ (built-in
 * WebSocket), zero npm dependencies. Author: JAY MA. License: AGPL-3.0.
 */
"use strict";

const fs = require("fs");
const path = require("path");

const PORT = Number(process.env.WT_DEBUG_PORT || 9222);
const HOST = "127.0.0.1";
const USERSCRIPT = path.join(__dirname, "..", "..", "userscript", "whatsapp-translate.user.js");

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

// Strip the Tampermonkey metadata header (comments) — not needed under CDP,
// but harmless. Keep everything else (GM_* calls self-detect and fall back).
function loadUserscript() {
  let src = fs.readFileSync(USERSCRIPT, "utf8");
  src = src.replace(/\/\/ ==UserScript==[\s\S]*?\/\/ ==\/UserScript==/, "");
  return src;
}

async function cdpTargets() {
  const resp = await fetch(`http://${HOST}:${PORT}/json/list`);
  if (!resp.ok) throw new Error("CDP /json/list HTTP " + resp.status);
  return resp.json();
}

async function waitForWhatsApp(timeoutMs = 60000) {
  const deadline = Date.now() + timeoutMs;
  let lastErr = "";
  while (Date.now() < deadline) {
    try {
      const targets = await cdpTargets();
      const page = targets.find(
        (t) => t.type === "page" && /web\.whatsapp\.com/.test(t.url || "")
      );
      if (page && page.webSocketDebuggerUrl) return page;
    } catch (e) {
      lastErr = e.message;
    }
    await sleep(1000);
  }
  throw new Error(
    "等待 web.whatsapp.com 页面超时。请确认：\n" +
    "  1) 官方 WhatsApp 已用调试端口启动，且已扫码登录；\n" +
    "  2) 端口 " + PORT + " 未被占用/防火墙拦截。" +
    (lastErr ? "\n  最后错误: " + lastErr : "")
  );
}

// Minimal CDP client over the built-in WebSocket (Node 22+).
class CDP {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.id = 0;
    this.pending = new Map();
    this.ready = new Promise((resolve, reject) => {
      this.ws.onopen = () => resolve();
      this.ws.onerror = (e) => reject(new Error("WebSocket error: " + (e.message || "unknown")));
    });
    this.ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (_) { return; }
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(JSON.stringify(msg.error)));
        else resolve(msg.result);
      }
    };
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  close() { try { this.ws.close(); } catch (_) {} }
}

async function main() {
  if (typeof WebSocket === "undefined") {
    console.error("[WhatsTranslate] 需要 Node 22+（内置 WebSocket）。当前 Node: " + process.version);
    process.exit(2);
  }

  console.log("[WhatsTranslate] 连接 CDP 端口 " + PORT + " ...");
  const page = await waitForWhatsApp();
  console.log("[WhatsTranslate] 找到页面: " + page.url);

  const cdp = new CDP(page.webSocketDebuggerUrl);
  await cdp.ready;

  const src = loadUserscript();
  // Runtime.evaluate: inject into current page immediately.
  await cdp.send("Runtime.evaluate", {
    expression: src,
    runSource: true,
    awaitPromise: false,
    userGesture: true
  });
  console.log("[WhatsTranslate] 已注入翻译脚本（当前页面）");

  // Also register for future navigations so a refresh keeps the translation.
  try {
    await cdp.send("Page.enable");
    await cdp.send("Page.addScriptToEvaluateOnNewDocument", { source: src });
    console.log("[WhatsTranslate] 已注册到后续页面导航（刷新后仍生效）");
  } catch (e) {
    console.warn("[WhatsTranslate] 导航注册失败（不影响当前页面）: " + e.message);
  }

  cdp.close();
  console.log("[WhatsTranslate] 完成。请在 WhatsApp 里打开聊天验证译文显示。");
  console.log("[WhatsTranslate] 翻译网关默认 http://127.0.0.1:8765，未启动时消息显示原文。");
}

main().catch((e) => {
  console.error("[WhatsTranslate] 注入失败: " + e.message);
  process.exit(1);
});
