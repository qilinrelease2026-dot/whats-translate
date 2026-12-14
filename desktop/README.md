# Using the translation extension with WhatsApp on a computer

[简体中文](README.zh-CN.md) · [Back to project home](../README.md)

Short answer: **the extension only runs in a browser, so the official WhatsApp desktop app cannot use it. But you can install WhatsApp Web as a standalone app window from Chrome/Edge — it looks and feels like the desktop app, and the extension works normally.**

---

## 1. First, the four ways to open WhatsApp on a computer

| Method | How you open it | Does the extension work? |
|---|---|---|
| Web (browser tab) | Open `web.whatsapp.com` in Chrome / Edge | ✅ Yes |
| Standalone window (PWA / App Mode) | "Install this site as an app", or use the one-click scripts here | ✅ Yes (recommended) |
| Official desktop app | Downloaded from Microsoft Store / Mac App Store | ❌ No |
| Firefox / Safari | Open the web version | ❌ No (Chromium-only extension) |

**Why the official desktop app doesn't work**: it is a standalone installed program, not a browser — browser extensions cannot reach into it. This is not a bug in this project; it is a hard limit shared by every WhatsApp Web extension on the market.

**Why the standalone window works**: PWA and App Mode are still Chrome / Edge rendering the web page, just without the address bar and with their own icon and window. Extensions load normally in these windows. Since 2026, WhatsApp Web also supports voice and video calls, so the desktop app's former advantage is gone.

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
- **WhatsTranslate Phrasebook** — opens the mobile phrasebook page (also useful on a desktop)

| OS | Script | How to run |
|---|---|---|
| Windows | `setup-windows.bat` | Double-click; shortcuts are created on your desktop |
| macOS / Linux | `setup-mac.command` | Run `bash setup-mac.command` in a terminal, or chmod +x and double-click |

The scripts find Chrome or Edge automatically and tell you if neither is installed. The phrasebook URL defaults to `http://127.0.0.1:8765/m` — edit it in the script to point to your own gateway (e.g. a deployed domain).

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
No — extensions don't run in mobile browsers. On mobile, use WhatsApp's built-in translation to read messages and the phrasebook page to translate and copy what you want to send.

**Q: What if I can't install software on a work computer?**
The web version needs no installation at all — just open it in Chrome / Edge. PWA install is a browser action and normally needs no admin rights.

---

## 6. Scope and limits

- This tool is a **translation aid**, not a bot: no auto-reply, no impersonation of a human, no bypassing platform controls.
- Supports WhatsApp Web only, in Chromium-based browsers (Chrome / Edge / Brave / Vivaldi, etc.).
- The official WhatsApp desktop app, Firefox, Safari and the mobile app are all outside the extension's supported scope.

---

Author: JAY MA · Email: majiaao@kylinmake.cn · License: AGPL-3.0
