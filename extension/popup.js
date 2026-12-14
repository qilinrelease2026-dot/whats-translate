const DEFAULTS = {
  gateway: "http://127.0.0.1:8765",
  myLang: "zh",
  autoIncoming: true,
  showOriginal: true,
  keywordTrigger: false
};

const $ = (id) => document.getElementById(id);

function loadLangOptions(codes) {
  const sel = $("myLang");
  sel.innerHTML = "";
  for (const l of codes) {
    const o = document.createElement("option");
    o.value = l.code;
    o.textContent = `${l.name} / ${l.en}`;
    sel.appendChild(o);
  }
}

async function init() {
  const cfg = await new Promise((res) => {
    try { chrome.storage.sync.get(DEFAULTS, res); } catch (_) { res(DEFAULTS); }
  });
  $("gateway").value = cfg.gateway;
  $("autoIncoming").checked = cfg.autoIncoming !== false;

  // 从网关拉语言表；网关没开则用内置常见语种，不让插件卡死
  let codes = [
    { code: "zh", name: "中文", en: "Chinese" },
    { code: "en", name: "英语", en: "English" },
    { code: "ru", name: "俄语", en: "Russian" },
    { code: "es", name: "西班牙语", en: "Spanish" },
    { code: "ar", name: "阿拉伯语", en: "Arabic" }
  ];
  try {
    const r = await fetch(cfg.gateway.replace(/\/$/, "") + "/api/languages");
    if (r.ok) { const d = await r.json(); if (d.languages?.length) codes = d.languages; }
  } catch (_) { /* 网关未启动，用内置列表 */ }
  loadLangOptions(codes);
  $("myLang").value = cfg.myLang || "zh";

  // 话术库
  try {
    const r = await fetch(cfg.gateway.replace(/\/$/, "") + "/api/phrases");
    if (r.ok) {
      const d = await r.json();
      renderPhrases(d.phrases || []);
      return;
    }
  } catch (_) {}
  $("phraseList").textContent = "（启动翻译网关后显示话术库）";
}

function renderPhrases(items) {
  const box = $("phraseList");
  box.innerHTML = "";
  for (const p of items) {
    const row = document.createElement("div");
    row.className = "phrase";
    const left = document.createElement("span");
    left.innerHTML = `<span class="cat">[${p.category}]</span> ${p.zh}`;
    const btn = document.createElement("button");
    btn.textContent = "插入";
    btn.addEventListener("click", () => {
      chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
        if (tabs[0]) chrome.tabs.sendMessage(tabs[0].id, { type: "wt:phrase", text: p.zh });
      });
    });
    row.appendChild(left);
    row.appendChild(btn);
    box.appendChild(row);
  }
}

$("save").addEventListener("click", async () => {
  const cfg = {
    gateway: $("gateway").value.trim() || DEFAULTS.gateway,
    myLang: $("myLang").value,
    autoIncoming: $("autoIncoming").checked,
    showOriginal: true,
    keywordTrigger: false
  };
  await new Promise((res) => chrome.storage.sync.set(cfg, res));
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    if (tabs[0]) chrome.tabs.sendMessage(tabs[0].id, { type: "wt:reload" });
  });
  const b = $("save");
  b.textContent = "✓ 已保存";
  setTimeout(() => (b.textContent = "保存设置"), 1200);
});

init();
