---
name: Fix voice and model errors
overview: The red banners are two real bugs plus two honest empty sources. Voice sends the model id `kitten`, which VoiceStudio rejects; chat gives the local model only 12 seconds, so the badge says MODEL ERROR. The terminal traceback is the browser closing that slow request.
todos:
  - id: fix-tts-model
    content: Send kittentts to VoiceStudio and set the loopback voice keys in jarvis/.env
    status: pending
  - id: fix-llm-timeout
    content: Give loopback Ollama a 120s chat timeout and a short max_tokens cap
    status: pending
  - id: quiet-disconnect
    content: Ignore browser-aborted writes in the HTTP server
    status: pending
  - id: restart-check
    content: Restart the single GILVOR process and confirm Brief no longer shows the voice 400 or model error
    status: pending
isProject: false
---

# Fix the console errors

Three different things are on screen. Only the first two are GILVOR bugs.

## What each message means

- **VOICE UNAVAILABLE / HTTP 400 `Unknown model 'kitten'`** — VoiceStudio is running. GILVOR asks it to speak with `model_id=kitten` ([jarvis/agent/voice.py](jarvis/agent/voice.py) `DEFAULT_TTS_MODEL`). VoiceStudio’s engine id is **`kittentts`** (or an OpenAI-style id such as `tts-1` for whatever engine is already active). `kitten` is not in that list, so TTS returns 400 and the red banner shows the raw JSON.
- **MODEL ERROR** on the brief — the card text is the real tool result (0 mail, 15 ClickUp tasks). The badge is separate: [jarvis/agent/llm.py](jarvis/agent/llm.py) `chat_complete` waits only **12 seconds**. Qwen3 8B on this PC is slower than that, so the rewrite fails and the UI paints **model error** even though Ollama is up.
- **Outlook sign-in failed / WhatsApp is not configured** — not a crash. Graph device login is still unfinished, and the four WhatsApp keys in `.env` are blank. The brief is supposed to say that. Nothing was sent.
- **Terminal `ConnectionAbortedError` WinError 10053** on `POST /api/ask` and `POST /api/meeting/step` — the handler finished, then the browser dropped the socket while [jarvis/agent/main.py](jarvis/agent/main.py) `_send` was writing the body. That happens when a slow reply or a failed speak makes the page move on. It is not a second server.

```mermaid
flowchart LR
  ui["Console"]
  ask["/api/ask"]
  ollama["Ollama qwen3:8b"]
  speak["/api/speak"]
  vs["VoiceStudio"]
  ui --> ask
  ask -->|"12s timeout today"| ollama
  ui --> speak
  speak -->|"model_id kitten"| vs
  vs -->|"400 unknown model"| ui
```

## Changes

1. **Voice model id** in [jarvis/agent/voice.py](jarvis/agent/voice.py): default `kittentts` instead of `kitten`. In [jarvis/.env](jarvis/.env) set `VOICESTUDIO_BASE_URL`, `VOICESTUDIO_VOICE_ID=default`, `VOICESTUDIO_TTS_MODEL=kittentts`, `VOICESTUDIO_STT_MODEL=sherpa-whisper-tiny` (those voice keys are not in `.env` right now). Do not print existing secrets. Stop sending the old ElevenLabs key as `xi-api-key` to loopback VoiceStudio.
2. **Local chat timeout** in `chat_complete`: if the base URL is loopback, wait up to 120 seconds and cap `max_tokens` around 400 so a brief rewrite can finish. Cloud hosts keep the short timeout.
3. **Quiet client disconnects** in `_send`: catch `ConnectionAbortedError` / `BrokenPipeError` and return. Do not print a traceback when the browser already left.
4. **Restart the one process** on port 8765 after the `.env` edit so the new voice id loads. Do not start a second GILVOR.

Outlook device sign-in and WhatsApp stay as they are until you complete [microsoft.com/devicelogin](https://microsoft.com/devicelogin) and paste WhatsApp keys. This pass does not invent those.

## Check

Reload [http://127.0.0.1:8765/](http://127.0.0.1:8765/), run Brief: spoken audio from VoiceStudio, no HTTP 400, no MODEL ERROR if Ollama answers within 120 seconds. The brief may still say Outlook sign-in failed and WhatsApp is not configured.
