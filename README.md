# WhatsTranslate

[Single-listener beginner guide (Chinese)](SINGLE_LISTENER.zh-CN.md) · [Language and calling-code notes (Chinese)](LANGUAGE_REGION.md) · [简体中文](README.zh-CN.md) · [Cross-platform setup (Chinese)](CROSS_PLATFORM.md) · [Quick guide](GUIDE.html) · [Local phrase engines](LOCAL_PHRASE.md) · [Cloud streaming](REALTIME_TRANSLATION.md) · [WhatsApp Business Calling plan](WHATSAPP_CALLING.md)

An AGPL-3.0 open-source translation gateway by JAY MA with an installable, responsive web workspace and an optional Chromium extension for WhatsApp Web. It assists with reviewing translations; it never automatically sends messages.

## Default workflow: single-listener call captions

Open the trusted HTTPS gateway at **`/m`**. Choose automatic language detection if supported, or a known source language; select the subtitle language, test a permitted audio input, consent, and start/pause/end. Only your browser displays the transcript and translation; the other person does not install anything or join a room. Manually chosen international calling codes only identify possible numbering-plan regions, never nationality, identity or location.

A normal web page cannot capture the same phone's personal WhatsApp call audio. Use a permitted speaker/microphone setup with another device or an authorized desktop audio input. See the [beginner guide](SINGLE_LISTENER.zh-CN.md) for Android/iPhone system options, desktop, troubleshooting, and deployment. This is an experimental phrase-caption candidate, not verified native call integration or production translation quality.

## Administrator setup

1. Install Python 3.11+ and run `python -m pip install -r backend/requirements.txt` in a virtual environment.
2. Copy `.env.example` to `backend/.env`. Configure a trusted self-hosted LibreTranslate endpoint, with `TRUST_LIBRETRANSLATE=1`, to translate. For transcription configure `ASR_LOCAL=1` (local model download on first use) or an explicitly trusted self-hosted ASR endpoint. Alternatively, explicitly install the experimental offline Chinese/English Vosk and Argos models described in [LOCAL_PHRASE.md](LOCAL_PHRASE.md). Without a configured engine the app reports that translation/transcription is unavailable.
3. Run `python backend/app.py` and open `http://127.0.0.1:8765/m`.
4. For access from another device, deploy the gateway behind HTTPS using a strong random `GATEWAY_TOKEN` and give the user the trusted URL and token. Never expose an anonymous gateway or send credentials in a chat.

By default the gateway does not use third-party cloud engines. The operator must explicitly select `api_first` and the respective `ALLOW_CLOUD_TRANSLATION=1` / `ALLOW_CLOUD_ASR=1` to enable configured cloud services. Cloud services receive the text or audio. MyMemory GET fallback was retired. A trusted self-hosted gateway may be on another machine: this does not imply all data stays on the phone.

## Optional two-person speech translation rooms

The new translation rooms work independently of WhatsApp. Share a private invitation manually in WhatsApp or another messaging app; both participants open the link in their browser. This release does **not** intercept a personal WhatsApp call or add a native WhatsApp call translator.

| Entry | What it does | Current evidence |
| --- | --- | --- |
| `/m` → **Phrase room** (`/mobile-assets/live.html`) | Both microphones submit short independent PCM WAV phrases. The server recognizes and translates them; the recipient sees subtitles and hears a matching **local** browser speech voice when installed. | Two-way routing, authorization, limits, cancellation and isolation tested. Optional offline models were benchmarked, but recognition quality and speed did not meet production acceptance. |
| `/live-cloud` | Optional true streaming audio-to-translated-audio and subtitles through a dedicated OpenAI realtime translation API. No need to wait for a whole phrase upload. | Local WebSocket protocol/fixture tests; actual paid provider quality/latency and physical devices not verified. Disabled by default, separately billed API, explicit operator and both-participant consent required. |
| WhatsApp Business Calling | Separate, default-off official webhook/signalling probe; signature, tenant and SDP structure checks. | **No actual media bridge, call answer, or Graph API network call.** A legitimate business test number, authorization and full WebRTC/SIP media implementation are required. |

### Start a local phrase room

From the repository root:
```sh
python -m pip install -r backend/requirements.txt
# Copy .env.example to backend/.env and configure a local/trusted engine.
python backend/app.py
```

For an experimental fully self-hosted Chinese ↔ English setup, install `backend/requirements-local.txt` and preinstall both language models as documented in [LOCAL_PHRASE.md](LOCAL_PHRASE.md). Alternatively configure the existing faster-whisper / trusted self-hosted ASR and trusted LibreTranslate. Keep `ASR_MODE=local_only` and `TRANSLATE_MODE=local_only`; private phrase rooms refuse ordinary cloud engine fallback. The browser speaks only a voice marked local; otherwise read subtitles.

Open `http://127.0.0.1:8765/m`, select the phrase room, choose each participant's language, create and manually copy the invitation. The guest needs only the room invitation, not the administrator gateway token. Wait for both people to connect, then each grants microphone permission and starts speaking; stop the microphone/leave when finished. Use headphones and keep the page in the foreground. Room tokens are sensitive and remain valid for their role for up to two hours; do not post them publicly. This is automatic phrase-level speech translation, not word-level simultaneous interpretation.

For different devices, deploy behind trusted HTTPS/WSS: set a strong random `GATEWAY_TOKEN`, exact `LIVE_PUBLIC_ORIGIN=https://your-domain.example` (no path or trailing slash), keep one backend worker and use WebSocket message limits. In a same-host TLS reverse-proxy deployment set `HOST=127.0.0.1` and `TRUST_LOOPBACK_PROXY=1`, keep the backend port inaccessible externally and ensure the proxy overwrites forwarded headers and preserves Host. See [TLS proxy setup](REALTIME_TRANSLATION.md#https-终止的两种方式). For true streaming, separately follow [REALTIME_TRANSLATION.md](REALTIME_TRANSLATION.md), including API billing and consent; for Meta integration see [WHATSAPP_CALLING.md](WHATSAPP_CALLING.md).

## Platforms

| Platform | Recommended |
| --- | --- |
| iPhone | Safari /m; Share → Add to Home Screen; audio file upload alternative |
| Android | Chrome /m; browser menu → Install/Add to Home Screen |
| Windows / Mac | /m in a modern browser, optional PWA install |
| Desktop WhatsApp Web | Chromium unpacked extension; manually configure trusted gateway, token and target language. Incoming translation and playback transcription are opt-in. |
| Other desktop browsers | Optional supported userscript manager: read [the userscript instructions](userscript/README.md), configure exact CORS origin and gateway token. |

The standalone rooms are intended to run on secure modern browsers for iPhone, Android, Windows and Mac; actual device microphone, speech synthesis and installation behavior must be tested. No native WhatsApp integration is claimed for mobile or desktop; the old native debug-port injector has been retired. On mobile, copy/paste a message into the workspace, then copy the reviewed translation back to the messaging app.

## API migration

- POST `/api/translate`, JSON: `{"text":"Hello", "source":"en", "target":"zh"}`. Inspect `ok` before using the returned text.
- POST `/api/t` with the same body for a plain-text translation. Legacy GET is retired to avoid exposing private text in URLs; migrate shortcuts/automation.
- POST `/api/transcribe` with base64 audio, MIME type, filename and languages, or multipart/binary POST `/api/transcribe/upload`. Observe `translate_ok`, `ok`, and `demo`; never treat a transcript or example as a successful translation. Maximum audio size 10 MB; text maximum 10,000 characters.
- For protected endpoints on a remote gateway send `Authorization: Bearer <gateway-token>`. APIs use no-store. The application entry point disables access logging. If using uvicorn CLI use --no-access-log; configure reverse proxies not to log queries or request bodies. Never store secrets in URL query parameters.
- Phone PWA caches only its static shell; translating while offline requires a reachable local gateway. No conversation text or credentials are placed in the service-worker cache.

## Verify

```sh
cd backend
python _test.py
python _asr_test.py
python -m unittest -v test_upgrade test_live_rooms test_local_phrase test_realtime_provider test_cloud_live test_wa_calling test_listen test_language_region
```

Protocol/security tests use synthetic data and do not prove real-device compatibility or model translation quality. Reproduce the optional local model benchmark in [LOCAL_PHRASE.md](LOCAL_PHRASE.md); do not treat a non-empty result as accuracy acceptance. The cloud provider and actual WhatsApp media remain unverified. Validate the actual configured engine, iPhone/Android permission and installation behavior, and Windows/Mac WhatsApp Web manually before production release.

See [CROSS_PLATFORM.md](CROSS_PLATFORM.md) for privacy and migration details. Historical behavior and source history remain in Git history.
