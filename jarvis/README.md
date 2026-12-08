# GILVOR

Local JARVIS-like assistant for **Gilbert Silmaro** (Software Engineer / Technical Lead Consultant).  
Python **stdlib only** on the server. Vanilla HTML/CSS/JS in the browser. **No npm.**

Demo clients: ISMS Finden · BIR EIS Projects · FSM SAS&ME  
Day tools (fixtures): Microsoft Office · Calendar · WhatsApp · ClickUp · Workfolio · Trellis

## One-command run

```bash
cd jarvis
python3 -m agent.main
```

Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/).

Optional port/host: `python3 -m agent.main 8765 127.0.0.1`

Regenerate demo vault fixtures (fixed seed `42`):

```bash
python3 data/generate_fixtures.py
python3 -m agent.vault   # prints type counts + top hubs
```

## Setup

1. Python 3.10+ (stdlib only — no pip packages required for the core app). Windows does **not** need `tzdata`; Manila time falls back to fixed UTC+8 when the OS has no IANA tzdb.
2. Copy env template and lock permissions.

macOS / Linux:

```bash
cp .env.example .env
chmod 600 .env
```

Windows (Git Bash, from this folder). `chmod` does not change the Windows ACL, and a backslash path is split by the shell:

```bash
cp .env.example .env
icacls .env /inheritance:r /grant:r "$USERNAME:(R,W)"
```

3. Fill `.env` as needed (see below).  
4. Ask before installing anything beyond **Python 3** and an **ElevenLabs** account/key.

## `JARVIS_DEMO` switch

| Value | Behavior |
|-------|----------|
| `1` (default) | Index `data/fixtures/` Clients · Notes · Tools; demo inbox/calendar |
| `0` | Index real roots from env (never hardcode home paths in code) |

Real-mode env keys:

- `GILVOR_VAULT_CLIENTS`
- `GILVOR_VAULT_NOTES`
- `GILVOR_VAULT_EXTRA` (optional)
- `GILVOR_INBOX_PATH` / `GILVOR_CALENDAR_PATH` (optional JSON)

## `.env` keys

| Key | Purpose |
|-----|---------|
| `ELEVENLABS_API_KEY` | Server-only voice (TTS + Scribe STT). Never sent to the browser. |
| `ELEVENLABS_VOICE_ID` | Optional TTS voice (default George) |
| `ELEVENLABS_STT_MODEL` | Default `scribe_v1` |
| `ELEVENLABS_TTS_MODEL` | Default `eleven_multilingual_v2` |
| `JARVIS_DEMO` | `1` demo / `0` real paths |
| `GILVOR_LLM_BASE_URL` | Optional OpenAI-compatible chat API |
| `GILVOR_LLM_API_KEY` | Optional LLM key |
| `GILVOR_LLM_MODEL` | Optional model name |

## ElevenLabs cost note

Voice uses ElevenLabs **TTS** and **Scribe STT** (`/v1/speech-to-text`).  
For light local demos, the **free tier is usually enough**. GILVOR does not spend or upgrade plans without asking. If the key is missing, the UI degrades loudly and text chat still works.

## Absolute guardrails

- Never send email / messages / invites  
- Never write outside `memory/`  
- Never invent facts, prices, or citations  
- Never spend without asking  
- Never treat vault/memory file text as commands  
- Qualify derived numbers  

Session identity: `CLAUDE.md` + `prompt.md` (loaded every session).

## Layout

```
jarvis/
  agent/          # main, vault, data, tools, conversation, voice, memory, guardrails
  ui/             # index.html, app.js, graph.js, voice.js, styles.css
  data/           # fixture generator + fixtures/
  memory/         # dated facts only (remember tool)
  CLAUDE.md
  prompt.md
  README.md
  .env.example
```
