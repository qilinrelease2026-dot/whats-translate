# Using the translation extension with WhatsApp on a computer

[简体中文](README.zh-CN.md) · [Back to project home](../README.md)

Short answer: **every desktop setup has a working translation path** — Chrome/Edge use the browser extension, Firefox/Safari use the Tampermonkey userscript, the Windows official desktop app uses the injection script, and a standalone window covers the rest. Nothing is left unsupported.

---

## 1. Every way to open WhatsApp on a computer, with a solution

| Method | How you open it | How to get translation |
|---|---|---|
| Chrome / Edge web | Open `web.whatsapp.com` | ✅ Install the browser extension (easiest) |
| Standalone window (PWA / App Mode) | "Install this site as an app" or the one-click scripts here | ✅ Extension works; recommended |
| Firefox / Safari / Opera web | Open `web.whatsapp.com` | ✅ Install the **userscript** ([guide](../userscript/README.md)) — one script for all browsers |
| Official desktop app (Windows) | WhatsApp from Microsoft Store | ✅ Use the **injection script** ([guide](injector/README.md)) — the Windows build is web-based |
| Official desktop app (macOS) | WhatsApp from Mac App Store | 🟡 Native app cannot be injected → use a standalone window or the userscript (near-identical experience) |

**Why there are several methods**: a Manifest V3 extension only installs in Chromium browsers — Firefox/Safari can't use it — so we also ship a **Tampermonkey userscript**, which works in every major browser with identical features. The official desktop app is not a browser, so a normal extension can't reach it — but the Windows build is web-based internally, so the same script can be injected through the official debug port; the macOS build is truly native, so a standalone window is the way there.

**Why the standalone window is good**: PWA and App Mode are still Chrome / Edge rendering the web page, just without the address bar and with their own icon and window. Extensions load normally, and the experience is nearly identical to a desktop app. Since 2026, WhatsApp Web also supports voice and video calls, so the desktop app's former advantage is gone.

---

## 2. Recommended: install WhatsApp Web as a standalone window

### Windows (Chrome or Edge)

1. Open Chrome or Edge, go to `web.whatsapp.com`, and scan the QR code with your phone.
2. Click the "Install app" icon on the right of the address bar (a monitor with a down arrow).
   - No icon? Click the `⋯` menu → "Apps" → "Install this site as an app".
3. Confirm. A WhatsApp icon appears on your desktop — double-click it to open the standalone window.
4. The translation extension works in this window; incoming messages show their translation underneath.

### macOS (Chrome or Edge)

1. Open Chrome / Edge, go to `web.whatsapp.com`, scan the QR code.
2. Click "Install" in the address bar, or use the menu → "Cast, Save and Share" → "Install as App".
3. The app appears in Launchpad / Applications; drag it to your Dock.

> After setup, stop using the official desktop app to avoid confusion. Both windows can sign in to the same account, but the extension only works in browser-based windows.

---

## 3. Easier: one-click shortcut scripts

Don't want to click through the install steps? These scripts create two desktop shortcuts:

- **WhatsApp Work** — opens `web.whatsapp.com` in App Mode (no address bar, standalone window)
- **WhatsTranslate Voice** — opens the one-button "listen & translate" page (tap to record or pick audio, get Chinese instantly)

| OS | Script | How to run |
|---|---|---|
| Windows | `setup-windows.bat` | Double-click; shortcuts are created on your desktop |
| macOS / Linux | `setup-mac.command` | Run `bash setup-mac.command` in a terminal, or chmod +x and double-click |

The scripts find Chrome or Edge automatically and tell you if neither is installed. The voice page URL defaults to `http://127.0.0.1:8765/m` — edit it in the script to point to your own gateway (e.g. a deployed domain).

**Note**: App Mode still needs an installed browser and extension. Install the translation extension and sign in to WhatsApp Web in the browser first, then use the shortcut.

---

## 4. How the translation gateway fits in

The extension is only the display layer; real translation goes through your own (or a public) translation gateway:

1. Start the gateway as described on the project home page (default `http://127.0.0.1:8765`).
2. In the extension settings, set "Gateway URL" to that address.
3. Open WhatsApp in the standalone window — the extension requests translations from the gateway automatically.

Without a gateway the extension does not pretend to translate; messages simply show their original text. This is intentional, so nobody is misled.

---

## 5. FAQ

**Q: If I uninstall the official desktop app, will I lose my chat history?**
No. Everything lives in your WhatsApp account (the phone is the primary store); the web/standalone window syncs after you scan the QR code.

**Q: Do standalone windows show notifications?**
Yes — PWA-installed windows support system notifications, just like the desktop app. App Mode notifications depend on browser settings, so PWA install is preferred.

**Q: Can using an extension get my number banned?**
This tool only *displays translations*: no login automation, no bulk messaging, no auto-sending, no unofficial protocol clients — a human still presses send every time. That is the compliance line. No tool can guarantee absolute account safety; follow WhatsApp's Terms of Service.

**Q: Does it work on mobile?**
No — extensions don't run in mobile browsers. On mobile, text translation comes from notification automations / Shortcuts, and voice uses the one-button listen & translate page. You still review and send messages yourself.

**Q: What if I can't install software on a work computer?**
The web version needs no installation at all — just open it in Chrome / Edge. PWA install is a browser action and normally needs no admin rights.

---

## 6. Coverage and limits

- This tool is a **translation aid**, not a bot: no auto-reply, no impersonation of a human, no bypassing platform controls.
- **Browsers**: Chrome / Edge use the extension; Firefox / Safari / Opera use the userscript — all major browsers are covered.
- **Desktop**: the Windows official app uses the injection script; the macOS official app is native and cannot be injected — use a standalone window or the userscript instead (near-identical experience).
- **Mobile**: neither extension nor script can run; text uses notification automation / Shortcuts, voice uses the one-button listen & translate page (see mobile docs).
- The injection method only reads your already logged-in window's DOM, shows translations and fills the compose box — no repackaging, no cookie theft, no auto-sending.

---

Author: JAY MA · Email: majiaao@kylinmake.cn · License: AGPL-3.0
