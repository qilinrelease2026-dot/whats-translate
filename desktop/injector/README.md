# Injecting translation into the official WhatsApp Desktop

[简体中文](README.zh-CN.md) · [Back to desktop guide](../README.md)

For users who want to **keep using the official desktop app** and still get translations. Most users should prefer the [PWA standalone window](../README.md#2-recommended-install-whatsapp-web-as-a-standalone-window) or the [Tampermonkey userscript](../../userscript/README.md) — simpler and more stable.

---

## First, which OS are you on

| OS | Official app internals | Can we inject translation? |
|---|---|---|
| **Windows** | Web-based (Electron family; Meta reverted to web-based in late 2025) | ✅ Yes, use this page |
| **macOS** | Genuinely native app | ❌ No (no web renderer to inject into) → use PWA or userscript |
| **Linux** | No official app | — use the web version |

---

## Windows instructions

**Requirements**: Node.js 22+ ([nodejs.org](https://nodejs.org) LTS), official WhatsApp installed from Microsoft Store.

1. **Quit** WhatsApp Desktop completely (tray icon → Quit).
2. Double-click `start-windows.bat`.
3. The script starts WhatsApp with debug port 9222; scan the QR code if asked.
4. Once WhatsApp is open, the script injects the translation script. `[WhatsTranslate] Done` means success.
5. Open any chat — incoming foreign-language messages show a translation underneath.

**Daily use**: re-run `start-windows.bat` once after each PC restart. It is safe to re-run and never modifies WhatsApp's install files.

**Gateway**: translation goes through your gateway (default `http://127.0.0.1:8765`). If it is not running, messages show the original text — never a fake translation.

---

## What it does / does not do

**Does**:
- Connects to your **already logged-in** WhatsApp window via the official debug port (`--remote-debugging-port`).
- Reads the page DOM to show translations under messages; the "译→发" button translates your draft.
- Registers the script so it survives a page refresh.

**Does not** (compliance line):
- No `app.asar` repackaging, no cookie theft, no iframe.
- No unofficial protocol client, no login automation, no bulk messaging, **no auto-sending** — a human always presses send.
- No impersonation of a human, no bypassing platform controls.

---

## FAQ

**Q: Why not macOS?**
The macOS official app is native, with no web rendering layer to inject into. Use the PWA standalone window (nearly identical experience) or the userscript instead.

**Q: Injection is gone after a Windows restart?**
Expected. The debug port only exists for the session launched with that flag. Re-run `start-windows.bat`.

**Q: Will this get my number banned?**
The tool only reads messages, shows translations, and fills the compose box — you still press send, just like normal use. No tool can guarantee absolute account safety; follow WhatsApp's Terms of Service and avoid bulk/high-frequency automation.

**Q: Do I have to install Node.js?**
For this injection method, yes. If you would rather not, use the PWA or userscript method — same features, lower barrier.

---

## Manual run (advanced)

If you already started WhatsApp with a debug port, run the injector directly:

```bash
node inject.js
```

Custom port: `WT_DEBUG_PORT=9333 node inject.js` (start WhatsApp with the same port).

---

Author: JAY MA · Email: majiaao@kylinmake.cn · License: AGPL-3.0
