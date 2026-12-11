---
name: Local env and runtimes
overview: Edit jarvis/.env (not the example) so meetings use local Ollama and voice uses loopback VoiceStudio, then install and start those two local apps and restart the existing GILVOR process.
todos:
  - id: edit-env
    content: Point jarvis/.env at Ollama loopback and VoiceStudio; comment OpenRouter; do not print secrets
    status: pending
  - id: install-ollama
    content: Install/start Ollama if 11434 is free and pull qwen3:8b (or qwen3:4b if memory is tight)
    status: pending
  - id: install-voicestudio
    content: Install/start VoiceStudio if 3900 is free; KittenTTS + sherpa-whisper-tiny
    status: pending
  - id: restart-gilvor
    content: Restart the single process on 8765 and confirm Meet + voice banners clear
    status: pending
isProject: false
---

# Make GILVOR local voice and meetings work

The red banners are not missing OpenRouter keys. Chat is already pointed at OpenRouter, but staff meetings refuse any non-loopback URL unless cloud spend is explicitly allowed. Voice ignores the old ElevenLabs key and only talks to `127.0.0.1:3900`. You chose **Ollama for meetings** (I install and run it) and **install VoiceStudio**.

WhatsApp stays empty: those four keys in `.env` are blank, and Meta cannot reach loopback. Outlook still needs the one-time device sign-in if the token file is missing. Those are not fixed by copying example lines.

```mermaid
flowchart LR
  gilvor["GILVOR 8765"]
  ollama["Ollama 11434 Qwen3"]
  vs["VoiceStudio 3900"]
  gilvor -->|"meetings"| ollama
  gilvor -->|"TTS STT"| vs
```

## 1. Edit [jarvis/.env](jarvis/.env) only

Do not print or commit any existing secrets. Do not change [jarvis/.env.example](jarvis/.env.example).

- Comment the active OpenRouter `GILVOR_LLM_*` lines (keep them in the file).
- Set:
  - `GILVOR_LLM_BASE_URL=http://127.0.0.1:11434/v1`
  - `GILVOR_LLM_API_KEY=ollama`
  - `GILVOR_LLM_MODEL=qwen3:8b`
- Leave `GILVOR_MEETING_ALLOW_CLOUD` unset (meetings stay local, no OpenRouter spend).
- Add the loopback voice keys from the example: `VOICESTUDIO_BASE_URL=http://127.0.0.1:3900/elevenlabs`, `VOICESTUDIO_VOICE_ID=default`, `VOICESTUDIO_STT_MODEL=sherpa-whisper-tiny`, `VOICESTUDIO_TTS_MODEL=kitten`.
- Leave `JARVIS_DEMO=0`, vault paths, Graph, and ClickUp as they are. Leave WhatsApp blank.

## 2. Install and run Ollama (Windows)

- If `http://127.0.0.1:11434` is already up, do not install a second copy.
- Otherwise `winget install Ollama.Ollama` (no Docker).
- `ollama pull qwen3:8b`. If the machine cannot hold that quant, pull `qwen3:4b` and set `GILVOR_LLM_MODEL` to match.
- Confirm `ollama` is listening on 11434.

## 3. Install VoiceStudio if port 3900 is free

- If something is already on 3900, do not start another copy.
- Otherwise use the official Windows installer (not Docker): `irm https://voicestudio.sh/install.ps1 | iex`, then start the app so `http://127.0.0.1:3900/elevenlabs` answers.
- In its catalogue, select **KittenTTS** and **sherpa-whisper-tiny** (CPU). GILVOR will not pip-install those repos and will not call `api.elevenlabs.io`.

## 4. Restart the one GILVOR process

`os.environ.setdefault` keeps the old OpenRouter values until the process on **8765** is restarted. Stop that listener, then start a single `python -m agent.main` from `jarvis/`. Do not launch a second server.

## 5. Check the console

- [http://127.0.0.1:8765/](http://127.0.0.1:8765/) — MODEL MISSING and VOICE UNAVAILABLE gone when both local servers answer.
- Start one in-app Meet; a staff line should come from Qwen3, not a fake reply.
- Mic/speak should hit VoiceStudio only.

If VoiceStudio installs but its models are still downloading, the voice banner stays until the catalogue finishes. Text chat and meetings still work.
