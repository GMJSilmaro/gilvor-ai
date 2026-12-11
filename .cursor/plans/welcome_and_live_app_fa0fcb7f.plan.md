---
name: Welcome and live app
overview: "Finish Welcome/About, local VoiceStudio + named GitHub/HF models, honest live sources, and an MVP AI staff: Gilbert is the manager, each employee has a local profile, and he can call an in-app meeting (never an Outlook invite)."
todos:
  - id: welcome-copy
    content: Fix Welcome copy, restore How to use + Guardrails, drop Growth card, chips including VoiceStudio, Ollama, and AI staff
    status: pending
  - id: local-voicestudio
    content: Point voice.py at loopback VoiceStudio; drop api.elevenlabs.io; document KittenTTS / Sherpa-ONNX / Whisper-tiny
    status: pending
  - id: local-llm-models
    content: Prefer loopback Ollama (Qwen3 GGUF) for staff meetings; document GitHub/HF model list; no models vendored in this repo
    status: pending
  - id: org-console
    content: Console org chart of AI staff (no real names); idle/meeting/job chips; click to inspect; rename persists in memory/
    status: pending
  - id: rename-staff
    content: Inspector rename for AI employees (display name, optional role); PATCH /api/staff; ids stay stable; You card not renameable
    status: pending
  - id: in-app-meeting
    content: Call meeting with those AI cards; you interject; no calendar send; card status idle→speaking
    status: pending
  - id: outlook-health-favicon
    content: Clearer Outlook OAuth messages + health detail; favicon; status line
    status: pending
  - id: verify-browser
    content: Restart existing 8765 process; verify Welcome, Console, roster, Call meeting, VoiceStudio health
    status: pending
isProject: false
---

# Welcome, live GILVOR, local voice, AI staff meetings

The GILVOR server on port **8765 is already running**. Do not start a second GILVOR process. After edits, restart **that** process. Do not docker compose/build. Do not vendor VoiceStudio or a pixel-office app into this repo.

You are the **manager**. Everyone on the org chart is an **AI employee** (roles, not real people). The screenshot is **layout only** — no Pixelcare names. **Call a meeting** is in-app. Guardrails stay: never send email, WhatsApp, ClickUp writes, or **calendar invites**.

```mermaid
flowchart TB
  gilbert["You manager"]
  roster["AI staff profiles"]
  meeting["In-app meeting room"]
  llm["Ollama loopback Qwen3"]
  vs["VoiceStudio KittenTTS Whisper"]
  gilbert --> meeting
  roster --> meeting
  meeting --> llm
  gilbert --> vs
```

## GitHub / Hugging Face — local models to run (not vendor)

Do **not** copy model weights into `gilvor-ai`. GILVOR stays stdlib and talks to **loopback** servers. Ask before installing Ollama or VoiceStudio engines.

**Chat (staff meetings)** — runner: [ollama/ollama](https://github.com/ollama/ollama) on `http://127.0.0.1:11434/v1` (OpenAI-compatible; already matches [jarvis/agent/llm.py](jarvis/agent/llm.py)). Weights: [QwenLM/Qwen3](https://github.com/QwenLM/Qwen3) Apache-2.0, GGUF via Ollama or [unsloth](https://huggingface.co/unsloth) on Hugging Face. Runtime: [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp).

| Machine | Ollama tag | Why |
|---------|------------|-----|
| CPU / ~4 GB VRAM | `qwen3:4b` | Fits; slower meetings |
| ~8 GB VRAM (default) | `qwen3:8b` | Best local default for multi-employee turns |
| ~12–16 GB | `qwen3:14b` | Stronger chair/decision notes |
| Skip unless huge VRAM | `llama3.3:70b` | Too heavy for this pass |

Wire `GILVOR_LLM_BASE_URL=http://127.0.0.1:11434/v1` and a dummy `GILVOR_LLM_API_KEY` when Ollama is up. Reject non-loopback LLM URLs for meeting traffic if we add a local-only flag — default preference is loopback Ollama. If Ollama is down, say so; do not fake employee speech. Existing OpenRouter stays only as a documented fallback, not the voice/meeting target.

**Speech (VoiceStudio catalogue, Windows CPU-friendly first):**

| Job | GitHub | VoiceStudio pick |
|-----|--------|------------------|
| TTS (CPU) | [KittenML/KittenTTS](https://github.com/KittenML/KittenTTS) | KittenTTS — 8 English presets, no clone |
| TTS (Piper/VITS) | [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) + [rhasspy/piper](https://github.com/rhasspy/piper) | Sherpa-ONNX TTS if you want a named Piper voice |
| TTS (default GPU/CPU) | VoiceStudio OmniVoice (app default) | Fine if already downloaded |
| STT (small, CPU) | [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) Whisper-tiny | `sherpa-whisper-tiny` (~0.1 GB, 90+ languages) |
| STT (better) | [SYSTRAN/faster-whisper](https://github.com/SYSTRAN/faster-whisper) (OpenAI Whisper weights) | VoiceStudio Faster-Whisper `base`/`small` — not `large` unless GPU |

GILVOR still only calls `127.0.0.1:3900/elevenlabs`. You pick engines **inside VoiceStudio**; we do not pip-install those repos into GILVOR.

**Not this pass:** embeddings/vector DBs, pixel-office models, 70B chat, cloud ElevenLabs/Scribe.

## GitHub — reuse patterns, not stacks

**Voice (local):** no `11labs/voicestudio` org. Use **[debpalash/VoiceStudio](https://github.com/debpalash/VoiceStudio)** on `http://127.0.0.1:3900/elevenlabs`. GILVOR stdlib urllib only. Loopback only. No ElevenLabs cloud.

**AI staff + meetings (ideas only, MIT-style orchestration):**

| Repo | Take | Leave |
|------|------|--------|
| [hoyoboy0726123/subagent-virtual-employee-system](https://github.com/hoyoboy0726123/subagent-virtual-employee-system) | You are the manager. Each employee has a persona + private notes. Multi-round meeting, chair picks speaking order, you interject, transcript ends in a decision note. | Node/SQLite pixel office, Gemini, hiring, goal execution |
| [yw8837/office-crew](https://github.com/yw8837/office-crew) | Meeting rounds: opinions then chair conclusion; manager can stop early | Separate CLIs, research agent, npm workspace |
| [Reasonofmoon/agent-office-revised](https://github.com/Reasonofmoon/agent-office-revised) | Per-agent personality + persistent memory | Pixel sprites, Ollama-only app, hiring |
| [YahyaaZeeshan/the-bureau](https://github.com/YahyaaZeeshan/the-bureau) | Call meeting, pick attendees | Jira/Zoom/email send, pixel office |

Do **not** copy those codebases. GILVOR stays Python stdlib + vanilla HTML/CSS/JS. Reimplement the **chair + rounds + manager floor** pattern in [jarvis/agent/](jarvis/agent/).

Out of this pass: 1:1 chats, hiring, pixel office, assigning executable goals, any real coworker names or likenesses.

## 1. Welcome page

Files: [jarvis/ui/welcome.html](jarvis/ui/welcome.html), [jarvis/ui/styles.css](jarvis/ui/styles.css), [jarvis/ui/index.html](jarvis/ui/index.html)

- Fix About copy; tighten hero; keep alpha 0.1; drop Growth; uncomment How to use + Guardrails.
- Voice copy: local VoiceStudio (KittenTTS / Whisper-tiny class models), not ElevenLabs.
- **Org** on Welcome: small read-only tree of the same **AI** cards as the console (roles, not people).
- Mention **Call meeting**: in-app with those AIs, no Outlook invite.
- Health chips: Vault, Outlook, ClickUp, WhatsApp, Voice (local), LLM (Ollama vs missing).

## 2. Voice — VoiceStudio on loopback

Retarget [jarvis/agent/voice.py](jarvis/agent/voice.py) to `http://127.0.0.1:3900/elevenlabs`, reject non-loopback bases, configured = server reachable, default voice `default`. README: VoiceStudio is a separate app on 3900; install **KittenTTS** + **sherpa-whisper-tiny** (or Faster-Whisper small) in its catalogue. Do not start 3900 if it is already up. Do not vendor those GitHub repos.

## 3. Console org chart — AI staff only (screenshot is a layout reference)

No real names, no real people, no Pixelcare roster. One tree, and those cards are who you meet.

**Layout (vanilla CSS, no org-chart npm):** same card language as the reference — initials blob, title, department, status chip, reporting lines — in GILVOR cyan/dark.

Suggested AI tree (fictional roles only):

- **You** — Manager (signed-in operator; highlight; not a cloned identity)
  - **GILVOR** — Chief of staff / meeting chair
    - **Architect** — Principal Software Architect
    - **Forge** — Senior Full-Stack Engineer
    - **Signal** — AI Systems Engineer
    - **Sentinel** — DevSecOps Engineer
    - **Quill** — Technical Documentation Lead

Call-sign names are clearly AI. Never use coworker legal names.

Local files: [jarvis/data/staff/](jarvis/data/staff/) (`id`, `callsign`, `role`, `reports_to`, `focus`, `style`). `GET /api/staff` includes live `status` plus any rename overlay. Console: **Org** view (toggle Org / Graph). Click a card → Inspector. Meet uses checked cards.

**Rename (you asked for this):**
- In Inspector, edit **display name** (callsign on the card). Optional second field: **role** line.
- Save → `PATCH /api/staff/{id}` writes only to `memory/staff-overrides.json` (allowed path). Defaults in `jarvis/data/staff/` stay as factory names. Reset restores the default.
- `id` never changes (meetings and prompts keep working). Initials on the card follow the new name.
- **You** (manager) is not renameable here. **GILVOR** chair may be given a nickname; the product brand in the topbar stays GILVOR.
- Names stay fictional AI labels. Do not store real coworker names in overrides; the UI copy says these are AI employees.
- No extra people, no delete, no drag-to-reorg in this pass.

**Presence (AI only — derived from GILVOR, not Outlook idle):**

| Chip | When |
|------|------|
| `idle` | Not in a meeting and no local job |
| `in meeting` | Attending the current in-app meeting |
| `speaking` | Their turn / TTS playing |
| `on job` | Chair asked them to draft the decision note (local `memory/` write) |
| `you` | The manager card while this console is open |

Do not map these cards to ClickUp assignees or calendar attendees. Real mail/calendar stay on Brief/Plan, not on org cards.

GitHub look, not code: card-tree + presence dots, implemented in [jarvis/ui/styles.css](jarvis/ui/styles.css) + `org.js`.

## 4. Call a meeting (in-app)

Files: [jarvis/agent/meeting.py](jarvis/agent/meeting.py) (new), [jarvis/agent/main.py](jarvis/agent/main.py), [jarvis/ui/index.html](jarvis/ui/index.html) / `app.js`, [jarvis/agent/conversation.py](jarvis/agent/conversation.py) (`call a meeting` / `meet with …`).

Flow:

1. You name a **topic** and pick AI cards (default: all). GILVOR is chair.
2. Round 1: each attendee one short turn, grounded in **their profile + current tool findings** (vault/Outlook/ClickUp if live). If a source is empty, they say so — no invented mail, prices, or meetings.
3. You can type or speak (VoiceStudio) into the room at any time; next round sees it. Org cards flip `idle` → `in meeting` → `speaking`.
4. Chair writes a short **decision note** into `memory/` only (allowed write). Not Outlook, not ClickUp.
5. UI: meeting dock (speakers + transcript). Not a Graph calendar event.

Reuse [jarvis/agent/llm.py](jarvis/agent/llm.py) `chat_complete` per turn with that employee’s system prompt, pointed at **Ollama Qwen3** on loopback when configured. If the LLM is missing, the meeting says so and does not fake speech.

Ask-bar **Meet** button next to Brief / Plan.

## 5. Live console — Outlook, favicon, health

Same as before: favicon; clearer Outlook OAuth/`AADSTS` text; `outlook_detail` on `/api/health`; WhatsApp empty until env is set.

## 6. Verify

- Restart existing `python -m agent.main` on 8765 only.
- Welcome: About, AI org snapshot, VoiceStudio language, Guardrails. No real names.
- Console: AI org tree (You / GILVOR / Architect / Forge / Signal / Sentinel / Quill), idle→speaking during Meet, Graph toggle still works.
- Rename one AI card in Inspector; reload still shows the new name; Reset brings back the default.
- Confirm no Graph send, no calendar create.
- Voice: local 3900 if running (KittenTTS/Whisper-tiny); otherwise text-only meeting still works.
- LLM: Ollama `qwen3:8b` (or 4b) on 11434 if installed; otherwise honest “model missing”.
- No secrets in logs or git.

No `content/releases.ts` / `package.json`. No commit unless you ask.
