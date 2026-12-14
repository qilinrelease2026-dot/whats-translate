# Tampermonkey userscript: one script for every browser

[简体中文](README.zh-CN.md) · [Back to project home](../README.md)

The browser extension (Manifest V3) only installs in Chrome/Edge. **A Tampermonkey userscript runs in Chrome, Edge, Firefox, Safari and Opera** — one script solves the "Firefox/Safari can't use it" problem.

---

## What it does

Same as the browser extension:
- Shows a translation under incoming foreign-language messages (Chinese/English/Russian, etc. — 33 languages).
- The "译→发" button translates your draft into the customer's language — **it only fills the compose box; you still press send**.
- A ⚙ button at bottom-left configures the gateway address and your language.

No auto-sending, no impersonation of a human, no bulk messaging.

---

## Install

1. Install a userscript manager (free):
   - Chrome / Edge / Firefox / Opera: search "Tampermonkey" in your browser's add-on store.
   - Safari: search "Tampermonkey" in the App Store (or use "Userscripts").
2. Open the Tampermonkey dashboard → "Create a new script".
3. Copy the **entire contents** of `whatsapp-translate.user.js` into the editor.
4. Save (Ctrl+S). The script is now active.
5. Open `web.whatsapp.com`, scan the QR code, and translations appear in any chat.
6. Click ⚙ to set the gateway address (default `http://127.0.0.1:8765`; start the gateway first).

> You can also drag the script file into the Tampermonkey dashboard, or import it from a local file.

---

## Extension vs userscript

| Your browser | Use |
|---|---|
| Chrome / Edge | Either (the extension has a popup for settings) |
| Firefox / Safari / Opera | **Userscript only** |

Both talk to the same translation gateway and offer the same features.

---

## Compliance

Translation display and draft translation only — no login automation, no bulk messaging, no auto-sending, no unofficial protocol clients. A human always presses send.

Author: JAY MA · Email: majiaao@kylinmake.cn · License: AGPL-3.0
