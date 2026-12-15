# WhatsTranslate

[简体中文](README.zh-CN.md)

An open-source multilingual translation gateway for cross-border trade — with a Chrome extension for WhatsApp Web and a one-tap voice translation page for phones.

> 📖 **[Full usage guide & how to monetize (desktop / mobile / Android / iOS / voice / revenue)](GUIDE.html)** — single page, EN/中文 toggle, mobile-friendly.

> **What it is:** a translation **tool** that helps sellers read and write in the customer's language.
> **What it is NOT:** a bot, an unofficial WhatsApp client, or anything that logs in, auto-sends messages, impersonates a human, or bypasses platform rules. The human always reviews and presses send.

## Why

Sellers doing foreign trade keep hitting the same wall: the customer writes in Spanish, Arabic, Portuguese or Russian, and nobody on the team reads it. This project removes that wall without asking anyone to buy a Meta Business API account or install a shady "unofficial API".

It follows the approach used by mature open-source projects in this space (Chrome extensions like chat-translator-for-whatsapp / WATransChat, and self-hosted engines like LibreTranslate), but keeps the translation layer **independent of any platform** — the gateway is a plain HTTP service usable by an extension, a phone, or any other client.

## Architecture

```
            your browser                 your phone
        (WhatsApp Web)             (one-tap voice page /m)
               │                              │
     Chrome extension              notification automation
               │                              │
               └──────── HTTP ────────────────┘
                              │
                    Translation Gateway (FastAPI)
                     /api/translate  /api/detect
                     /api/languages  /api/phrases
                              │
              ┌───────────────┴────────────────┐
              │                                │
     Primary: GLM API                 Fallback: LibreTranslate
     (25+ trade languages,            (self-hosted / public instance,
      high quality)                   low-resource languages + privacy)
```

- **Language list is data, not hard-coded.** 33 languages in `backend/languages.py`; add a row and everything picks it up.
- **Primary + fallback routing:** GLM for mainstream trade languages; on failure/limit, automatically falls back to a self-hosted LibreTranslate. `TRANSLATE_MODE=privacy_first` flips the order for privacy-sensitive use.
- **No engine → no lie:** if neither engine is available, it returns the original text with `ok=false` — never pretends the translation succeeded.

## Components

| Path | What it does |
|---|---|
| `backend/` | FastAPI translation gateway, pluggable engines, language table, phrase library, and voice transcription router |
| `extension/` | Manifest V3 Chrome/Edge extension for WhatsApp Web: incoming messages get an inline translation, voice notes get an inline transcript + translation, and a "译→发" button translates your draft (you still press send) |
| `extension/demo.html` | Local demo page that simulates WhatsApp Web to preview text and voice translation without logging in |
| `userscript/` | Tampermonkey userscript — the same features on Firefox / Safari / Opera / Chrome / Edge ([guide](userscript/README.md)) |
| `mobile/` | Phone support: a deliberately minimal one-button voice-translation page (`/m`), plus real setup guides for Android notification translation + semi-auto voice ([ANDROID.md](mobile/ANDROID.md)) and iOS Shortcuts ([IOS.md](mobile/IOS.md)) |
| `desktop/` | Every desktop setup covered: standalone window, Windows official-app injection, and OS guides ([desktop/README.md](desktop/README.md)) |

## Quick start

```bash
cd backend
pip install -r requirements.txt
cp ../.env.example .env      # fill ZHIPUAI_API_KEY, optionally LIBRETRANSLATE_URL
python app.py                # http://127.0.0.1:8765
```

Open `/docs` for the interactive API reference. `/m` is the voice-only "listen & translate" page (tap once to record, tap again to get Chinese).

**Chrome extension:** open `chrome://extensions` → Developer mode → "Load unpacked" → select the `extension/` folder → set the gateway address in the popup.

**Phone:** a browser extension cannot inject into WhatsApp's native app, so phone support uses OS-level automation instead of copy-paste:

- **Android (auto):** a free MacroDroid macro watches WhatsApp notifications, calls the gateway, and pops the translation as a notification — no opening the app, no copy-paste. Full steps: [mobile/ANDROID.md](mobile/ANDROID.md).
- **iOS:** on iOS 27+, a "notification received" automation pops a translated notification automatically; on older iOS a Shortcut translates copied/shared text. Fully automatic is limited by iOS — see [mobile/IOS.md](mobile/IOS.md).
- **Voice on phone:** the `/m` PWA page is one big button — record while the customer's voice note plays (or pick an audio file) and it returns the transcript + Chinese translation via `/api/transcribe`. The hosted gateway has the free local engine enabled (`asr: ["local"]`), so it works out of the box.
- **Android semi-auto voice:** save/forward a voice note into `Download/WTVoice`; a free MacroDroid timer macro uploads it to `POST /api/transcribe/upload` and pops a Chinese notification. See [mobile/ANDROID.md](mobile/ANDROID.md).

Text automation uses the one-line `GET /api/t?text=...&to=zh` endpoint (change `to` to write in the customer's language). Voice uses `POST /api/transcribe` or `POST /api/transcribe/upload`.

### Voice note transcription (optional)

Voice notes are shown as an inline transcript + translation under the bubble. Two ways to transcribe — pick either, both free:

**Option 0 — local, completely free (recommended to start).** No API key, no cost, data never leaves your machine. Install once, then enable:

```bash
pip install faster-whisper av
# in .env:
ASR_LOCAL=1
# ASR_LOCAL_MODEL=tiny   # tiny/base/small/medium: bigger = more accurate but slower
```
The model (~75MB for `tiny`) downloads automatically on first run and runs on CPU.

**Or use an OpenAI-compatible cloud endpoint.** Configure one (or more) in `.env`; they are tried in order and fall back on failure. Local free engine is tried after cloud engines, before the demo engine:

```bash
# Option 1 — Groq (free tier: ~8h audio/day, lowest latency)
GROQ_API_KEY=your_key
# Option 2 — OpenAI
OPENAI_API_KEY=your_key
# Option 3 — self-hosted faster-whisper / any OpenAI-compatible server
ASR_BASE_URL=http://127.0.0.1:8000/v1
ASR_KEY=your_key
ASR_MODEL=large-v3-turbo

# ASR_MODE=api_first           # groq -> openai -> selfhost (default)
# ASR_MODE=privacy_first       # selfhost first, for data-sensitive use
```

Audio is fetched from the already-decrypted `blob:` URL that WhatsApp Web hands to the browser — the extension never touches end-to-end encryption, never calls unofficial APIs. With **no** transcription service configured, a voice note shows "please send text or hand off to a human" instead of a fake transcript. Quality check matters: Whisper's built-in `translate` only outputs English (and `turbo` doesn't translate), so this project always does **ASR → source text → the same translation engine**, never Whisper translate.

**Local demo (no login, no API key needed):** start the gateway with `ASR_DEMO=1`, open `/extension/demo.html`, and click a voice-note play button. The demo transcription is explicitly labelled "demo" and is never mixed with real recognition.

## API

- `POST /api/translate` — `{text, source?, target}` → `{text, engine, ok, source, target}`
- `POST /api/detect` — `{text}` → `{code, name}`
- `GET /api/t?text=...&to=zh&source?` — one-line translate returning **plain text** (for phone automation / Shortcuts)
- `POST /api/transcribe` — voice note → transcript + translation. `{audio (base64), mime?, filename?, source?, target?, translate?}` → `{ok, engine, text, translated, source, target, demo}`. With no transcription service configured it returns `ok=false` and never fakes understanding.
- `POST /api/transcribe/upload` — multipart file upload (`file`) or raw audio body; query `source?`, `target?`, `translate?`, `plain=1` → `{ok, text, translated, result_text, source, target, engine}`. Built for MacroDroid/Tasker; `result_text` is the plain notification text.
- `GET /api/languages` — all supported languages
- `GET /api/region-lang/{region}` — guess language from a country code (offline lookup)
- `GET /api/phrases` — built-in trade phrase library
- `POST /api/phrases/translate` — translate a phrase

## Compliance

- No login to any messaging platform, no unofficial API, no automated sending.
- The extension only *displays* translations/transcripts and inserts text into the input box — a human reviews and sends.
- Voice notes are read from the browser's already-decrypted blob URL; no decryption bypass, no unofficial client.
- Translation and transcription text is sent only to the engines **you** configure. Self-host LibreTranslate / faster-whisper if you need data to stay on your own machine.
- Machine output is always labelled (AI translation / AI transcript); the demo mode is labelled "demo". Never impersonates a human.
- No features to bypass platform risk controls, mass-message, or impersonate people.

## License & author

GNU AGPL-3.0 · JAY MA · majiaao@kylinmake.cn
