/* WhatsTranslate 内容脚本
 * 合规：只做翻译显示与话术插入，绝不自动发消息、不模拟人工点击发送、不群发。
 * 用户自己确认后才发送——这是与机器人/封号 risk 的根本区别。
 */
(() => {
  "use strict";

  const CFG = {
    gateway: "http://127.0.0.1:8765",
    myLang: "zh",
    autoIncoming: true,
    showOriginal: true,
    keywordTrigger: false
  };

  const state = {
    translated: new WeakSet(),   // 已处理过的气泡，避免重复翻译
    inFlight: new Set(),         // 正在翻译的 text，去重
    lastTargetLang: "en",        // 最近一条 khách 消息语言（用于输入框翻译方向）
    cache: new Map()             // 简单文本缓存，省 API 调用
  };

  // WhatsApp Web 消息文本容器（多套选择器，随版本变化兜底）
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

  function loadCfg() {
    try {
      chrome.storage.sync.get(CFG, (c) => { Object.assign(CFG, c || {}); });
    } catch (_) { /* file:// 下可能无 storage，用默认 */ }
  }

  // 调翻译网关（主 API + 自托管降级由后端负责，插件不关心）
  async function callApi(path, body) {
    const url = CFG.gateway.replace(/\/$/, "") + path;
    const resp = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    });
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    return resp.json();
  }

  // 消息气泡 -> 容器（挂译文的元素）
  function bubbleOf(el) {
    let n = el;
    for (let i = 0; i < 6 && n; i++) {
      if (n.matches && n.matches("[data-id], .message-in, .message-out")) return n;
      n = n.parentElement;
    }
    return el.parentElement;
  }

  function isOutgoing(el) {
    return !!(el.closest && el.closest(".message-out"));
  }

  // 显示译文：在气泡下方插一个小字，不覆盖原文（合规：明示这是译文）
  function showTranslation(el, text, lang) {
    if (state.translated.has(el)) return;
    state.translated.add(el);
    const host = bubbleOf(el);
    if (!host || host.querySelector(":scope > .wt-translation")) return;

    const box = document.createElement("div");
    box.className = "wt-translation";
    const tag = document.createElement("span");
    tag.className = "wt-tag";
    tag.textContent = `🌐 ${CFG.myLang.toUpperCase()} 译`;
    const body = document.createElement("span");
    body.className = "wt-text";
    body.textContent = text;
    box.appendChild(tag);
    box.appendChild(body);
    (host.parentElement || host).appendChild(box);
  }

  // 处理一条消息
  async function handleMessage(el) {
    if (state.translated.has(el)) return;
    const raw = (el.innerText || el.textContent || "").trim();
    if (!raw || state.inFlight.has(raw)) return;
    if (state.cache.has(raw)) {
      showTranslation(el, state.cache.get(raw), "");
      return;
    }
    state.inFlight.add(raw);
    try {
      // 先检测语言（后端：脚本快判 + GLM 细分）
      let src = "";
      try {
        const d = await callApi("/api/detect", { text: raw });
        src = d && d.code;
      } catch (_) { /* 检测失败不阻断翻译 */ }
      // 已经是卖家自己语言就不翻
      if (src === CFG.myLang) return;
      if (src) state.lastTargetLang = src;   // 记住对方语言，供输入框反向翻译

      const res = await callApi("/api/translate", {
        text: raw, source: src || "", target: CFG.myLang
      });
      if (res && res.ok && res.text && res.text !== raw) {
        state.cache.set(raw, res.text);
        showTranslation(el, res.text, src);
      }
    } catch (err) {
      // 网关没开：静默失败，绝不打扰用户（控制台留痕供排错）
      console.debug("[WhatsTranslate] gateway unavailable:", err.message);
    } finally {
      state.inFlight.delete(raw);
    }
  }

  // 观察新消息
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

  // 输入框上方加"译"按钮：把中文草稿译成对方语言（人自己点发送）
  function addComposeButton() {
    const input = document.querySelector(INPUT_SEL);
    if (!input || document.querySelector("#wt-send-btn")) return;
    const bar = input.closest("[data-testid='conversation-compose-box']") ||
                input.parentElement?.parentElement;
    if (!bar) return;

    const btn = document.createElement("button");
    btn.id = "wt-send-btn";
    btn.className = "wt-compose-btn";
    btn.type = "button";
    btn.textContent = "译→发";
    btn.title = "把草稿译成对方语言（不会自动发送，仍需你确认）";
    btn.addEventListener("click", async (e) => {
      e.preventDefault();
      e.stopPropagation();
      const text = (input.innerText || "").trim();
      if (!text) return;
      try {
        const res = await callApi("/api/translate", {
          text, source: CFG.myLang, target: state.lastTargetLang || "en"
        });
        if (res && res.ok && res.text) {
          // 只替换输入框内容，不点发送——用户自己核对后发送
          input.innerText = res.text;
          input.dispatchEvent(new Event("input", { bubbles: true }));
        }
      } catch (err) {
        console.debug("[WhatsTranslate] translate draft failed:", err.message);
      }
    });
    bar.appendChild(btn);
  }

  // 从 popup 收到设置更新/话术插入
  chrome.runtime.onMessage.addListener((msg, sender, reply) => {
    if (msg.type === "wt:reload") { loadCfg(); reply && reply({ ok: true }); }
    if (msg.type === "wt:phrase") {
      const input = document.querySelector(INPUT_SEL);
      if (input) {
        input.focus();
        input.innerText = (input.innerText || "") + (input.innerText ? " " : "") + msg.text;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        reply && reply({ ok: true });
      } else reply && reply({ ok: false });
    }
    if (msg.type === "wt:translate-selection") {
      const sel = (window.getSelection() || "").toString().trim();
      if (!sel) return reply && reply({ ok: false, text: "" });
      callApi("/api/translate", { text: sel, source: "", target: CFG.myLang })
        .then((r) => reply && reply({ ok: !!(r && r.ok), text: r?.text || sel }))
        .catch(() => reply && reply({ ok: false, text: sel }));
      return true; // 异步回复
    }
  });

  loadCfg();
  observe();
  // WhatsApp Web 懒加载，输入框晚出现，定时补挂按钮
  setInterval(addComposeButton, 2000);
  addComposeButton();
})();
