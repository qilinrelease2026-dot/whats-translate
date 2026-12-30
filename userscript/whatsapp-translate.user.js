// ==UserScript==
// @name         WhatsTranslate - WhatsApp Web 多语言翻译助手
// @namespace    https://whatstranslate.dev/userscript
// @version      0.1.0
// @description  在 WhatsApp Web 里显示 incoming 消息译文，输入中文草稿后点"译→发"译成对方语言。不自动发消息、不模拟人工。适用于 Chrome/Edge/Firefox/Safari/Opera（Tampermonkey/油猴）。作者 JAY MA，AGPL-3.0。
// @author       JAY MA
// @match        https://web.whatsapp.com/*
// @grant        GM_getValue
// @grant        GM_setValue
// @run-at       document-idle
// ==/UserScript==

/* 合规：只做翻译显示与话术插入，绝不自动发消息、不模拟人工点击发送、不群发。
 * 一份脚本覆盖 Chromium / Firefox / Safari / Opera —— 这是浏览器插件做不到的。
 * 后端网关需自行启动（默认 http://127.0.0.1:8765），地址可在页面左下角齿轮里改。
 */
(() => {
  "use strict";

  // ---- 配置存储：优先 GM_*，无油猴 API 时降级 localStorage ----
  const DEFAULTS = {
    gateway: "http://127.0.0.1:8765",
    myLang: "zh",
    autoIncoming: false,
    showSettings: true
  };
  function getCfg(key) {
    try {
      if (typeof GM_getValue === "function") {
        const v = GM_getValue("wt_" + key, DEFAULTS[key]);
        return v === undefined || v === null ? DEFAULTS[key] : v;
      }
    } catch (_) {}
    return DEFAULTS[key];
  }
  function setCfg(key,val){
    try{if(typeof GM_setValue==="function")GM_setValue("wt_"+key,val);}catch(_){}
  }

  const CFG = {
    gateway: getCfg("gateway"),
    myLang: getCfg("myLang"),
    autoIncoming: false, token:"", outLang:"en"
  };

  const state = {
    translated: new WeakSet(),
    inFlight: new Set(),
    lastTargetLang: "en",
    cache: new Map()
  };

  const TEXT_SEL = [
    ".message-in .selectable-text",
    ".message-out .selectable-text",
    "[data-testid='conversation-text'] .selectable-text",
    ".copyable-text .selectable-text"
  ].join(", ");
  const INPUT_SEL = [
    "[contenteditable='true'][data-testid='conversation-compose-box-input']",
    "[contenteditable='true'][role='textbox']",
    "div[contenteditable='true']"
  ].join(", ");

  // ---- 调翻译网关（CORS 已在后端全开，fetch 即可）----
  async function callApi(path, body) {
    const gateway = new URL(CFG.gateway);
    if(gateway.username||gateway.password||gateway.search||gateway.hash||(gateway.protocol!=="https:"&&!(gateway.protocol==="http:"&&["localhost","127.0.0.1"].includes(gateway.hostname))))throw Error("Invalid gateway");
    const url=gateway.origin+path;
    const resp = await fetch(url, {
      method: "POST", redirect:"error",
      headers: { "Content-Type": "application/json", ...(CFG.token?{Authorization:"Bearer "+CFG.token}:{}) },
      body: JSON.stringify(body || {})
    });
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    return resp.json();
  }

  function bubbleOf(el) {
    let n = el;
    for (let i = 0; i < 6 && n; i++) {
      if (n.matches && n.matches("[data-id], .message-in, .message-out")) return n;
      n = n.parentElement;
    }
    return el.parentElement;
  }

  // 显示译文：气泡下方加小字，不覆盖原文，明示是译文
  function showTranslation(el, text, lang) {
    if (state.translated.has(el)) return;
    state.translated.add(el);
    const host = bubbleOf(el);
    if (!host || host.querySelector(":scope > .wt-translation")) return;
    const box = document.createElement("div");
    box.className = "wt-translation";
    box.style.cssText = "margin:2px 6px 6px;padding:4px 8px;border-radius:8px;background:rgba(0,0,0,.55);color:#e8fff0;font-size:12px;line-height:1.4;word-break:break-word;";
    const tag = document.createElement("span");
    tag.style.cssText = "opacity:.7;margin-right:6px;font-size:11px;";
    tag.textContent = "🌐 " + String(CFG.myLang).toUpperCase() + " 译";
    const body = document.createElement("span");
    body.textContent = text;
    box.appendChild(tag);
    box.appendChild(body);
    (host.parentElement || host).appendChild(box);
  }

  async function handleMessage(el) {
    if (state.translated.has(el)) return;
    const raw = (el.innerText || el.textContent || "").trim();
    if (!raw || state.inFlight.has(raw)) return;
    if (state.cache.has(raw)) { showTranslation(el, state.cache.get(raw), ""); return; }
    const lang=CFG.myLang;
    state.inFlight.add(raw);
    try {
      let src = "";
      try {
        const d = await callApi("/api/detect", { text: raw });
        src = d && d.code;
      } catch (_) {}
      if (src === CFG.myLang) return;
      if (src) state.lastTargetLang = src;
      const res = await callApi("/api/translate", {
        text: raw, source: src || "", target: CFG.myLang
      });
      if(!CFG.autoIncoming||CFG.myLang!==lang||!el.isConnected||(el.innerText||el.textContent||"").trim()!==raw)return;
      if (res && res.ok && res.text && res.text !== raw) {
        if(state.cache.size>=200)state.cache.delete(state.cache.keys().next().value);state.cache.set(raw, res.text);
        showTranslation(el, res.text, src);
      }
    } catch (err) {
      console.debug("[WhatsTranslate] gateway unavailable:", err.message);
    } finally {
      state.inFlight.delete(raw);
    }
  }

  function observe() {
    const root = document.querySelector("#app") || document.body;
    const mo = new MutationObserver((mutations) => {
      if (!CFG.autoIncoming) return;
      for (const m of mutations) {
        for (const node of m.addedNodes) {
          if (node.nodeType !== 1) continue;
          const texts = node.matches && node.matches(TEXT_SEL)
            ? [node]
            : Array.from(node.querySelectorAll ? node.querySelectorAll(TEXT_SEL) : []);
          for (const t of texts) {
            if (!state.translated.has(t)) handleMessage(t);
          }
        }
      }
    });
    mo.observe(root, { childList: true, subtree: true });
  }

  // 输入框"译→发"按钮：只替换草稿，仍需真人点发送
  function addComposeButton() {
    const input = document.querySelector(INPUT_SEL);
    if (!input || document.querySelector("#wt-send-btn")) return;
    const bar = input.closest("[data-testid='conversation-compose-box']") ||
                (input.parentElement && input.parentElement.parentElement);
    if (!bar) return;
    const btn = document.createElement("button");
    btn.id = "wt-send-btn";
    btn.type = "button";
    btn.textContent = "译→发";
    btn.title = "把草稿译成对方语言（不会自动发送，仍需你确认）";
    btn.style.cssText = "margin:0 6px;padding:4px 10px;border:1px solid #128c7e;border-radius:16px;background:#128c7e;color:#fff;font-size:12px;cursor:pointer;white-space:nowrap;";
    btn.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const text = (input.innerText || "").trim();
      if (!text) return;
      btn.textContent = "…";
      try {
        const res = await callApi("/api/translate", {
          text, source: CFG.myLang, target: CFG.outLang
        });
        if (res && res.ok && res.text && input.isConnected && document.querySelector(INPUT_SEL)===input && (input.innerText||"").trim()===text) {
          input.innerText = res.text;
          input.dispatchEvent(new Event("input", { bubbles: true }));
        }
      } catch (err) {
        console.debug("[WhatsTranslate] translate draft failed:", err.message);
      } finally {
        btn.textContent = "译→发";
      }
    });
    bar.appendChild(btn);
  }

  // ---- 左下角齿轮：网关地址 / 我的语言 / 开关 ----
  function addSettings() {
    if (document.querySelector("#wt-gear")) return;
    const gear = document.createElement("div");
    gear.id = "wt-gear";
    gear.title = "WhatsTranslate 设置";
    gear.textContent = "⚙";
    gear.style.cssText = "position:fixed;left:8px;bottom:8px;z-index:99999;width:30px;height:30px;line-height:30px;text-align:center;border-radius:50%;background:#128c7e;color:#fff;cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.3);font-size:16px;";
    const panel = document.createElement("div");
    panel.id = "wt-panel";
    panel.style.cssText = "display:none;position:fixed;left:8px;bottom:44px;z-index:99999;width:260px;padding:12px;border-radius:10px;background:#1f2c34;color:#e8fff0;font-size:12px;box-shadow:0 4px 16px rgba(0,0,0,.4);";
    panel.innerHTML =
      '<div style="font-weight:700;margin-bottom:8px;">WhatsTranslate 设置</div>' +
      '<label style="display:block;margin-bottom:6px;">网关地址<br><input id="wt-gw" style="width:100%;box-sizing:border-box;margin-top:3px;padding:5px;border-radius:5px;border:1px solid #3a4a54;background:#16212a;color:#e8fff0;"></label>' +
      '<label style="display:block;margin-bottom:8px;">我的语言<br><select id="wt-lang" style="width:100%;margin-top:3px;padding:5px;border-radius:5px;background:#16212a;color:#e8fff0;border:1px solid #3a4a54;">' +
        '<option value="zh">中文</option><option value="en">English</option><option value="ru">Русский</option><option value="es">Español</option><option value="fr">Français</option><option value="de">Deutsch</option><option value="ar">العربية</option><option value="pt">Português</option><option value="tr">Türkçe</option><option value="ja">日本語</option><option value="ko">한국어</option>' +
      '</select></label>' +
      '<label style="display:block;margin-bottom:10px;"><input type="checkbox" id="wt-auto"> 自动显示 incoming 译文</label>' +
      '<button id="wt-save" style="width:100%;padding:6px;border:0;border-radius:6px;background:#128c7e;color:#fff;cursor:pointer;">保存</button>' +
      '<div style="margin-top:8px;opacity:.6;font-size:11px;">JAY MA · AGPL-3.0 · 不自动发消息</div>';
    gear.addEventListener("click", () => {
      const show = panel.style.display === "none";
      panel.style.display = show ? "block" : "none";
      if (show) {
        panel.querySelector("#wt-gw").value = CFG.gateway;
        panel.querySelector("#wt-lang").value = CFG.myLang;
        panel.querySelector("#wt-auto").checked = CFG.autoIncoming;
      }
    });
    panel.querySelector("#wt-save").addEventListener("click", () => {
      let gateway;try{gateway=new URL(panel.querySelector("#wt-gw").value.trim());if(gateway.username||gateway.password||gateway.search||gateway.hash||(gateway.protocol!=="https:"&&!(gateway.protocol==="http:"&&["localhost","127.0.0.1"].includes(gateway.hostname))))throw Error();}catch{alert("使用HTTPS或本机HTTP网关");return;}
      CFG.gateway=gateway.origin;
      CFG.myLang = panel.querySelector("#wt-lang").value;
      CFG.autoIncoming = panel.querySelector("#wt-auto").checked;
      CFG.token=prompt("网关访问令牌（仅本次会话，不保存在页面；本机无令牌留空）")||"";
      CFG.outLang=prompt("草稿目标语言代码 (en/zh/es...)","en")||"en";
      setCfg("gateway", CFG.gateway);
      setCfg("myLang", CFG.myLang);
      setCfg("autoIncoming", CFG.autoIncoming);
      state.cache.clear();
      state.translated = new WeakSet();
      panel.style.display = "none";
      alert("已保存。刷新 WhatsApp Web 后对已有消息生效。");
    });
    (document.body || document.documentElement).appendChild(gear);
    (document.body || document.documentElement).appendChild(panel);
  }

  addSettings();
  observe();
  setInterval(addComposeButton, 2000);
  addComposeButton();
})();
