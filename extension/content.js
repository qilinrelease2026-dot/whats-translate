/* WhatsTranslate 内容脚本
 * 合规：只做翻译显示与话术插入，绝不自动发消息、不模拟人工点击发送、不群发。
 * 用户自己确认后才发送——这是与机器人/封号 risk 的根本区别。
 *
 * 译文持久化（P0）：以 WhatsApp 稳定消息 ID（[data-id]）为键，把译文存进
 * localStorage。滚动重建 DOM、刷新页面后都能从缓存秒显，零 API 调用。
 * 合规实现——不 hook 协议、不改消息正文、不碰端到端加密，只在我们自己的
 * DOM 节点上显示译文（这正是与协议层 hook 类竞品的根本区别）。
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

  const MAX_ACTIVE = 2;          // 同时最多 2 个翻译请求在飞（滚动时超出的本轮跳过，下轮补）
  const RETRY_BACKOFF = 15000;   // 网关失败后 15s 内不再重试同一条，避免打爆离线网关

  const state = {
    inFlight: new Set(),    // 正在翻译的 text（同文本去重）
    pendingIds: new Set(),  // 正在翻译的 data-id（同一条消息不重复发起）
    retryAfter: new Map(),  // data-id -> 最早可重试时间戳
    active: 0,              // 在飞计数（并发上限）
    lastTargetLang: "en",   // 最近一条客户消息语言（用于输入框翻译方向）
    cache: new Map(),       // 内存文本缓存，省 API 调用
    voiceUrls: new Set()    // 已处理过的 blob URL，避免重复转写
  };

  const TX_PREFIX = "wt:tx:";
  const VOICE_PREFIX = "wt:voice:";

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

  // ------- 稳定消息键：WA 的 [data-id]，DOM 重建也不变 -------
  function messageRoot(el) {
    if (!el || !el.closest) return null;
    return el.closest("[data-id]") || el.closest(".message-in, .message-out") || el.parentElement;
  }

  function dataIdOf(root) {
    return root && root.getAttribute ? (root.getAttribute("data-id") || "") : "";
  }

  // 去重标记绑定到 data-id，而非 DOM 元素身份：虚拟列表复用节点装另一条消息时不会误跳过。
  function markDone(root, dataId) {
    if (root && root.setAttribute) root.setAttribute("data-wt-done", dataId);
  }
  function isDone(root, dataId) {
    return !!(root && root.getAttribute && root.getAttribute("data-wt-done") === dataId && dataId);
  }

  // ------- 译文持久化（localStorage，失败静默，不影响显示链路）-------
  function persistTx(dataId, text) {
    if (!dataId) return;
    try {
      localStorage.setItem(TX_PREFIX + dataId, JSON.stringify({ t: text, ts: Date.now() }));
    } catch (_) { /* 隐私模式 / 存储满：降级为内存缓存即可 */ }
  }

  function readTx(dataId) {
    if (!dataId) return null;
    try {
      const s = localStorage.getItem(TX_PREFIX + dataId);
      if (!s) return null;
      const o = JSON.parse(s);
      return o && typeof o.t === "string" ? o : null;
    } catch (_) { return null; }
  }

  // 在同一父节点（[data-id] 容器）内找/清译文 box，检查点与挂载点一致，避免串消息。
  function directBox(root, cls, dataId) {
    if (!root || !root.children) return null;
    for (const c of root.children) {
      if (c.classList && c.classList.contains(cls) && c.getAttribute("data-wt-for") === dataId) return c;
    }
    return null;
  }
  function removeStaleBoxes(root, cls, dataId) {
    if (!root || !root.children) return;
    for (const c of Array.from(root.children)) {
      if (c.classList && c.classList.contains(cls) && c.getAttribute("data-wt-for") !== dataId) c.remove();
    }
  }

  // 显示译文：挂到 [data-id] 容器内部，重复调用幂等。
  function showTranslation(root, dataId, text) {
    if (!root || !root.appendChild) return;
    removeStaleBoxes(root, "wt-translation", dataId);
    if (directBox(root, "wt-translation", dataId)) return;

    const box = document.createElement("div");
    box.className = "wt-translation";
    box.setAttribute("data-wt-for", dataId);
    const tag = document.createElement("span");
    tag.className = "wt-tag";
    tag.textContent = `🌐 ${CFG.myLang.toUpperCase()} 译`;
    const body = document.createElement("span");
    body.className = "wt-text";
    body.textContent = text;
    box.appendChild(tag);
    box.appendChild(body);
    root.appendChild(box);
  }

  // 处理一条消息（可由 MO 全量扫描反复调用，靠 data-wt-done / 缓存 / inFlight 去重）
  async function handleMessage(el) {
    const root = messageRoot(el);
    const dataId = dataIdOf(root);
    if (!dataId) return;
    if (isDone(root, dataId)) return;
    if (state.pendingIds.has(dataId)) return;
    if ((state.retryAfter.get(dataId) || 0) > Date.now()) return;

    // 1) 持久化缓存命中：滚动重建 / 刷新后秒显，零 API
    const hit = readTx(dataId);
    if (hit && hit.t) {
      showTranslation(root, dataId, hit.t);
      markDone(root, dataId);
      return;
    }

    const raw = (el.innerText || el.textContent || "").trim();
    if (!raw) return;

    // 2) 内存文本缓存命中（同文本不同消息复用译文）
    if (state.cache.has(raw)) {
      const t = state.cache.get(raw);
      persistTx(dataId, t);
      showTranslation(root, dataId, t);
      markDone(root, dataId);
      return;
    }
    if (state.inFlight.has(raw)) return;       // 同文本已有在飞，下轮补
    if (state.active >= MAX_ACTIVE) return;    // 并发上限，本轮跳过，下轮 MO/定时器补

    state.pendingIds.add(dataId);
    state.inFlight.add(raw);
    state.active++;
    try {
      // 先检测语言（后端：脚本快判 + GLM 细分）
      let src = "";
      try {
        const d = await callApi("/api/detect", { text: raw });
        src = d && d.code;
      } catch (_) { /* 检测失败不阻断翻译 */ }

      // 已经是卖家自己语言就不翻（标记完成，避免反复检测）
      if (src === CFG.myLang) { markDone(root, dataId); return; }
      if (src) state.lastTargetLang = src;   // 记住对方语言，供输入框反向翻译

      const res = await callApi("/api/translate", {
        text: raw, source: src || "", target: CFG.myLang
      });
      if (res && res.ok && res.text && res.text !== raw) {
        state.cache.set(raw, res.text);
        persistTx(dataId, res.text);
        showTranslation(root, dataId, res.text);
        markDone(root, dataId);
        state.retryAfter.delete(dataId);
      } else {
        state.retryAfter.set(dataId, Date.now() + RETRY_BACKOFF);
      }
    } catch (err) {
      // 网关没开：静默失败，不标记 done、不打扰用户，退避后下轮再试
      state.retryAfter.set(dataId, Date.now() + RETRY_BACKOFF);
      console.debug("[WhatsTranslate] gateway unavailable:", err.message);
    } finally {
      state.pendingIds.delete(dataId);
      state.inFlight.delete(raw);
      state.active--;
    }
  }

  // 观察消息：任一 childList/subtree 变更后扫描 root 内当前所有可见消息
  // （而非仅 addedNodes——滚动时文本节点常被复用/移动而非新增），80ms 防抖合并刷屏。
  function observe() {
    const root = document.querySelector("#app") || document.body;

    function scanAll() {
      if (!CFG.autoIncoming) return;
      const texts = root.querySelectorAll(TEXT_SEL);
      for (const t of texts) handleMessage(t);
    }

    const mo = new MutationObserver(() => {
      if (observe._timer) clearTimeout(observe._timer);
      observe._timer = setTimeout(() => { observe._timer = null; scanAll(); }, 80);
    });
    mo.observe(root, { childList: true, subtree: true });
    scanAll();
    // 兜底周期扫描：捞出因并发上限本轮跳过的消息、以及退避到期后的重试
    setInterval(scanAll, 900);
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

  // ---------------- 语音条转写（来自 inject.js 主世界拦截的 blob URL）----------------

  // 找到某个 blob URL 对应的 <audio> 元素（src 或 source 子节点）
  function findAudioByUrl(url) {
    const list = document.querySelectorAll("audio");
    for (const a of list) {
      if (a.src === url || a.currentSrc === url) return a;
      const s = a.querySelector && a.querySelector("source");
      if (s && (s.src === url)) return a;
    }
    return null;
  }

  function persistVoice(dataId, o) {
    if (!dataId) return;
    try {
      localStorage.setItem(VOICE_PREFIX + dataId, JSON.stringify(Object.assign({}, o, { ts: Date.now() })));
    } catch (_) {}
  }

  function readVoice(dataId) {
    if (!dataId) return null;
    try {
      const s = localStorage.getItem(VOICE_PREFIX + dataId);
      if (!s) return null;
      const o = JSON.parse(s);
      return o && typeof o === "object" ? o : null;
    } catch (_) { return null; }
  }

  function clearPending(root) {
    const scope = root || document;
    scope.querySelectorAll(".wt-voice-pending").forEach((n) => {
      if (n.dataset.wtPending === "1") n.remove();
    });
  }

  // 在气泡下显示转写结果：原文 + 译文，明确标注 AI 转写（合规：不冒充人工）
  // 检查点与挂载点统一为 [data-id] 容器的直接子节点，避免重复挂载。
  function showVoiceResult(root, dataId, original, translated, engine, srcLang, ok) {
    if (!root || !root.appendChild) return;
    removeStaleBoxes(root, "wt-voice-translation", dataId);
    if (directBox(root, "wt-voice-translation", dataId)) return;

    const box = document.createElement("div");
    box.className = "wt-voice-translation";
    box.setAttribute("data-wt-for", dataId);

    const tag = document.createElement("div");
    tag.className = "wt-voice-tag";
    // 演示模式必须标注，绝不冒充真实识别
    tag.textContent = engine === "demo"
      ? "🎤 AI 转写（演示）"
      : `🎤 AI 转写 · ${CFG.myLang.toUpperCase()} 译`;
    box.appendChild(tag);

    if (ok) {
      if (original) {
        const o = document.createElement("div");
        o.className = "wt-voice-original";
        o.textContent = (srcLang ? `[${srcLang}] ` : "") + original;
        box.appendChild(o);
      }
      if (translated && translated !== original) {
        const t = document.createElement("div");
        t.className = "wt-voice-text";
        t.textContent = translated;
        box.appendChild(t);
      }
    } else {
      const w = document.createElement("div");
      w.className = "wt-voice-warn";
      w.textContent = "语音转写暂不可用，请改用文字或转人工";
      box.appendChild(w);
    }

    root.appendChild(box);
  }

  // 把 blob URL 的音频 fetch 成 base64（不解码、不改音频，直接送网关）
  async function blobToBase64(url) {
    const resp = await fetch(url);
    const buf = await resp.arrayBuffer();
    let binary = "";
    const bytes = new Uint8Array(buf);
    const CHUNK = 0x8000;
    for (let i = 0; i < bytes.length; i += CHUNK) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK));
    }
    return btoa(binary);
  }

  // 处理一条语音：命中缓存直接显示；否则 fetch -> base64 -> /api/transcribe -> 挂原文+译文
  async function handleVoice(url) {
    if (!url || state.voiceUrls.has(url)) return;
    const audio = findAudioByUrl(url);
    if (!audio) return;
    const root = messageRoot(audio);
    const dataId = dataIdOf(root);

    // 1) 同一条语音已从缓存转写过：直接恢复，不重复请求
    if (dataId) {
      const cached = readVoice(dataId);
      if (cached) {
        state.voiceUrls.add(url);
        if (audio.getAttribute("data-wt-voice-done") === dataId) return;
        audio.setAttribute("data-wt-voice-done", dataId);
        clearPending(root);
        showVoiceResult(root, dataId, cached.original || "", cached.translated || "",
                        cached.engine || "", cached.source || "", cached.ok !== false);
        return;
      }
    }

    state.voiceUrls.add(url);
    if (dataId && audio.getAttribute("data-wt-voice-done") === dataId) return;
    if (dataId) audio.setAttribute("data-wt-voice-done", dataId);

    // 先给个"转写中"占位，让用户知道在处理（挂到同一 [data-id] 容器）
    if (root) {
      const pending = document.createElement("div");
      pending.className = "wt-voice-pending";
      pending.textContent = "🎤 AI 转写中…";
      pending.dataset.wtPending = "1";
      root.appendChild(pending);
    }

    try {
      const b64 = await blobToBase64(url);
      const res = await callApi("/api/transcribe", {
        audio: b64,
        mime: "audio/ogg",
        filename: "voice.ogg",
        source: "",
        target: CFG.myLang,
        translate: true
      });
      clearPending(root);
      const payload = {
        original: res.text || "",
        translated: res.translated || "",
        engine: res.engine || "",
        source: res.source || "",
        ok: !!res.ok
      };
      persistVoice(dataId, payload);
      showVoiceResult(root, dataId, payload.original, payload.translated,
                      payload.engine, payload.source, payload.ok);
      if (res.ok && res.source && res.source !== CFG.myLang) {
        state.lastTargetLang = res.source; // 记住对方语言，供"译→发"反向翻译
      }
    } catch (err) {
      clearPending(root);
      persistVoice(dataId, { original: "", translated: "", engine: "error", source: "", ok: false });
      showVoiceResult(root, dataId, "", "", "error", "", false);
      console.debug("[WhatsTranslate] voice transcribe failed:", err.message);
    }
  }

  // 监听主世界 inject.js 转来的 blob URL
  window.addEventListener("message", (ev) => {
    if (ev.source !== window) return;
    const data = ev.data;
    if (!data || data.__wt_voice_url__ !== true || !data.url) return;
    // blob URL 有时晚于 audio 元素挂载，稍等再找
    setTimeout(() => handleVoice(data.url), 60);
  });

  loadCfg();
  observe();
  // WhatsApp Web 懒加载，输入框晚出现，定时补挂按钮
  setInterval(addComposeButton, 2000);
  addComposeButton();
})();
