---
name: GILVOR Jarvis Upgrade
overview: "Upgrade GILVOR in place: a 27-line time-aware greeting service whose audio is cached, JARVIS-style personality and idle prompts, Serious Mode, real web research with a local knowledge store, and Windows desktop control that only runs after policy checks and confirmation."
todos:
  - id: greeting-cache
    content: Add the dynamic greeting service and cache each spoken line by text, voice, model, and speed so a refresh replays it
    status: completed
  - id: persona-idle
    content: Add Normal/Serious persona, deterministic lines, and idle timers that only run while a reply is expected
    status: completed
  - id: computer-control
    content: Add Serious Mode desktop and shell actions with policy, confirm, cancel, and an operations log
    status: completed
  - id: research-knowledge
    content: Add live research reports, SQLite knowledge with FTS, and optional Ollama embeddings
    status: completed
  - id: schedule-ui
    content: Add opt-in scheduled briefings and the console status, history, and confirm UI
    status: completed
  - id: verify
    content: Run unit tests for all four greeting periods, cache replay, mode, and a refused computer action, then check the console in the browser
    status: completed
isProject: false
---

# GILVOR personal assistant upgrade

## Dynamic greetings

Replace `manilaGreeting()` in [jarvis/ui/app.js](jarvis/ui/app.js) with a small greeting service, [jarvis/agent/greeting.py](jarvis/agent/greeting.py). The page asks `GET /api/greeting` once on load. Serious Mode, desktop control, and the rest of the voice path stay as already planned. The only voice change is the TTS cache below, which applies to whatever line was chosen.

The clock is the browser's local time, sent as an hour `0–23`. Buckets:

- Morning: 05:00–11:59
- Afternoon: 12:00–17:59
- Evening: 18:00–21:59
- Late night: 22:00–04:59

The service ships these 27 lines and does not paraphrase them.

Morning:

- "Good morning, Sir Gilbert. I trust you've had a productive rest. Shall we get started?"
- "Morning, sir. All systems are operational. What are we accomplishing today?"
- "Good morning, sir Gilbert. Another day, another opportunity to make something extraordinary."
- "Rise and shine, sir. I've been standing by and awaiting your instructions."
- "Good morning, sir. Your assistant is online and ready to serve."

Afternoon:

- "Good afternoon, Sir Gilbert. I hope the day has been treating you well."
- "Welcome back, sir. Shall we continue where we left off?"
- "Good afternoon, sir. All systems are ready. What's our next objective?"
- "Afternoon, sir Gilbert. I trust we're not planning to waste another productive day?"
- "Good afternoon, sir. At your service. What requires our attention?"

Evening:

- "Good evening, Sir Gilbert. What can I do for you today?"
- "Evening, sir. I've been standing by. What shall we work on tonight?"
- "Welcome back, sir Gilbert. The evening is still young. What's the plan?"
- "Good evening, sir. Shall we tackle something productive, or are we simply exploring?"
- "Good evening, sir. All systems operational. Awaiting your instructions."

Late night:

- "Still awake, Sir Gilbert? I see we're not quite finished for today."
- "Good evening, sir. Burning the midnight oil again, I see."
- "Welcome back, sir. The rest of the world may be asleep, but I'm always available."
- "Sir Gilbert, working late again? I do hope there's a good reason."
- "At this hour, sir? Very well. Let's make this time worthwhile."

Personality, used only on a return visit:

- "Ah, Sir Gilbert. I was beginning to wonder when you'd need me again."
- "There you are, sir. I was starting to enjoy the silence."
- "Welcome back, sir. Your computer and I have been getting along quite well."
- "At your service, sir. I assume we're doing something interesting today?"
- "Finally, sir. I was beginning to think you'd replaced me."
- "Good to see you again, sir. Shall we make some questionable decisions... strategically, of course?"
- "Sir Gilbert. Excellent timing. Well, depending on what you're about to ask."

Selection:

- First visit, no saved greeting and no conversation turns: draw only from the current time bucket.
- Return visit: with probability `GILVOR_GREETING_WIT_RATE` (default `0.25`) draw from the personality list. Otherwise draw from the time bucket. If the saved mode is already Serious, skip the personality list.
- Resume: if this browser session already has conversation turns, do not introduce GILVOR again. Pick an unused welcome-back line (afternoon 2, evening 3, late-night 3, personality 1–3). Speak it only on a fresh load.
- Ongoing conversation, playback, listening, a meeting, research, or a computer operation: return no greeting.
- `GILVOR_GREET_ON_LOAD=0` disables the spoken greeting. The dock stays quiet.
- One shuffle bag per pool. No line repeats inside that bag until every line in it has been used. The last spoken id is stored in `jarvis/memory/greeting-state.json` and is never chosen next, including across restarts.
- A refresh in the same time bucket replays the line already chosen for this page (`sessionStorage`). It does not roll again.

Voice stays VoiceStudio (`expr-voice-5-m` / KittenTTS unless `VOICESTUDIO_VOICE_ID` is changed). This repo will not download a British voice. [jarvis/agent/voice.py](jarvis/agent/voice.py) caches each exact line under `jarvis/cache/tts/`, keyed by text, voice id, TTS model, and speed. The first time a line is spoken, VoiceStudio generates it. Every later play of that same line, including refresh, is a cache hit (`X-GILVOR-TTS-Cache: hit|miss`). A new clip is generated only for a line that has not been heard with the current voice settings. Delivery stays calm and dry. No extra cheer, no chatbot cadence, and no change to barge-in, mute, or the speak queue.

## What stays

- Real mode, read-only Outlook, ClickUp, and WhatsApp. No sends, invites, or channel writes.
- No second process on port 8765. No Docker. No VoiceStudio vendoring.
- No invented mail, citations, prices, or operation results.
- Vault search, brief, plan, weather, staff, and meetings stay as they are.
- No `content/releases.ts`. This app has no release log. [jarvis/package.json](jarvis/package.json) is only the MSAL browser dependency and will not be turned into an app manifest.

## Architecture

```mermaid
flowchart TD
  ask[Ask or voice] --> router[conversation router]
  router --> persona[persona and mode]
  router --> research[research engine]
  router --> computer[computer policy]
  persona --> speak[TTS cache then VoiceStudio]
  research --> web[public search and page fetch]
  research --> report[memory/research markdown]
  report --> knowledge[SQLite knowledge store]
  computer --> policy{policy}
  policy -->|blocked| refuse[spoken refusal]
  policy -->|confirm| pending[authorize prompt]
  policy -->|allowed| tools[pyautogui or shell]
  tools --> oplog[operations log]
```

Three states, not three apps:

- **Normal:** current assistant, with "Sir", short dry humor, and the deterministic lines below. Humor never runs in Serious Mode.
- **Serious:** exact phrase `GILVOR, serious mode.` Reply: `Serious mode activated, sir. Switching to operational intelligence. What would you like me to investigate?` No jokes. Research and computer tools unlock.
- **Idle:** a browser timer, not a personality. It runs only while GILVOR asked a question or is waiting for "authorize". It does not run during playback, listening, meetings, research, or a computer operation. Steps default to 15s, 15s, 20s, 30s (`GILVOR_IDLE_STEPS`), then silence. The first cycle uses the four lines you specified. Later cycles draw from a pool and do not repeat until the pool is exhausted. Speech, mic activity, or `GILVOR, stop` clears it. `GILVOR, stop` is an intentional end, so idle does not resume until the next question.

Deterministic lines, before the LLM, so they do not depend on the model: "I'm back", "Are you bored?", "What are you doing?", "Good night", the disappear/stealth line, and the mode commands. "What are you doing?" speaks the real operation or research step when one is running.

## Computer control

New optional packages, imported at module top and reported honestly if missing: `pyautogui` and `pygetwindow`. Setup line in [jarvis/README.md](jarvis/README.md): `pip install pyautogui pygetwindow`. If they are missing, Serious Mode still researches, and computer actions say the dependency is missing.

Real actions, each logged under `jarvis/memory/operations/` with time, action, redacted arguments, and the tool result:

- Open an approved app and confirm a matching window or process appeared.
- Open an `http` or `https` URL in the default browser.
- Focus a window by title, type text, or send an allowlisted hotkey (enter, escape, ctrl+l, ctrl+f, ctrl+a, ctrl+c). Alt+F4 requires "authorize".
- Run a shell command through `powershell -NoProfile -Command`, with a timeout and a cancel event checked between steps.

Web pages are read by fetching the URL, not by photographing the screen. No screenshot is sent to a model.

Policy in code, not only in the prompt:

- Always refuse: reading `jarvis/.env`, the Graph token file, the WhatsApp spool, browser cookies, or credential stores; sending mail or messages; disk format, shutdown, encoded PowerShell, and download-and-execute.
- Require a spoken "authorize" before delete, move, overwrite, install, registry writes, or any write outside `memory/` and `GILVOR_WORK_ROOT`. The pending action expires. "No" or `GILVOR, cancel operation` drops it.
- If `GILVOR_WORK_ROOT` is unset, file writes stay inside `memory/`. Opening apps and read-only commands still work.
- Default approved apps: Notepad, Explorer, Calculator, Edge, Chrome, and VS Code / Cursor. `memory/approved-apps.json` can add a resolved executable. Raw paths outside Program Files, that list, or the work root are refused.
- Success is spoken only from the process exit code, window title, or HTTP status. A failed launch is a failure.

`GILVOR, cancel operation` and `GILVOR, stop` set the cancel event immediately.

## Research and memory

Replace the current refusal in `research_web` ([jarvis/agent/tools.py](jarvis/agent/tools.py)) with a real pipeline:

1. Parse the objective from commands such as "research the latest AI developments" and "compare the latest AI coding agents".
2. Search the public DuckDuckGo HTML endpoint with stdlib `urllib` and `html.parser`. No API key. If the search fails, say so and do not invent links.
3. Fetch the top pages, keep the real URL, title, and an excerpt.
4. Ask the existing LLM to write the report only from those excerpts. If the model is missing or the call fails, show the excerpts and the real error.
5. Write `jarvis/memory/research/<stamp>-<slug>.md` with objective, executive summary, findings, sources, analysis, recommendations, and Manila date-time. Label each point as fact, opinion, or assumption. The spoken line is the short summary. The card holds the report path.
6. Do not save into the knowledge store until the user says to save it.

Knowledge store: stdlib `sqlite3` at `jarvis/memory/knowledge.sqlite`, with FTS5, category, source URL, retrieved time, confidence, content hash, and version. Duplicate hash updates the existing row instead of inserting another. Categories: Technology and AI, Software Development, Cybersecurity, Business Intelligence, Personal Preferences, Research History, Important Discoveries.

Semantic rank uses Ollama embeddings only when `http://127.0.0.1:11434/api/embeddings` succeeds. Otherwise search is keyword FTS and the status says so. No fake similarity scores.

Voice commands: `what have you learned`, `show my research history`, `forget this information` (deletes the active item after the existing memory path checks). `GET /api/knowledge` and `DELETE /api/knowledge/<id>` let the console inspect and remove rows.

Scheduled briefings are off until a voice command enables them (`memory/schedule.json`). A single thread in the existing server checks every 15 minutes and runs at most one due job: daily technology, daily AI, weekly software, cybersecurity alerts, or a refresh of a saved topic. Each report is dated. Old copy is never labeled breaking news. The UI shows the pending briefing. It is spoken only when nothing else is playing or running.

## UI

Extend the console, do not replace the graph. A slim status row in [jarvis/ui/index.html](jarvis/ui/index.html): mode, mic, listening/speaking (the reactor already tracks this), research step, computer operation, and knowledge count. Recent research sits in the left panel under the inspector. Destructive confirms use a small dialog plus the voice "authorize" path. Styling stays in [jarvis/ui/styles.css](jarvis/ui/styles.css): dark, quiet, no extra motion.

## Files

- Create: [jarvis/agent/greeting.py](jarvis/agent/greeting.py), [jarvis/agent/persona.py](jarvis/agent/persona.py), [jarvis/agent/knowledge.py](jarvis/agent/knowledge.py), [jarvis/agent/research.py](jarvis/agent/research.py), [jarvis/agent/computer.py](jarvis/agent/computer.py), [jarvis/agent/computer_policy.py](jarvis/agent/computer_policy.py), [jarvis/agent/schedule.py](jarvis/agent/schedule.py)
- Modify: [jarvis/agent/voice.py](jarvis/agent/voice.py), [jarvis/agent/conversation.py](jarvis/agent/conversation.py), [jarvis/agent/guardrails.py](jarvis/agent/guardrails.py), [jarvis/agent/main.py](jarvis/agent/main.py), [jarvis/agent/tools.py](jarvis/agent/tools.py), [jarvis/prompt.md](jarvis/prompt.md), [jarvis/CLAUDE.md](jarvis/CLAUDE.md), [jarvis/README.md](jarvis/README.md), [jarvis/.env.example](jarvis/.env.example), [AGENTS.md](AGENTS.md), [jarvis/ui/index.html](jarvis/ui/index.html), [jarvis/ui/app.js](jarvis/ui/app.js), [jarvis/ui/voice.js](jarvis/ui/voice.js), [jarvis/ui/styles.css](jarvis/ui/styles.css)
- Tests: greeting selection at 08:00, 14:00, 19:00, 23:00, and 02:00. Assert the 27 lines, no immediate repeat, bag exhaustion, first visit versus resume, and no greeting during an ongoing turn. A second speak of the same line is a TTS cache hit. Also persona routing, Serious Mode humor block, idle non-repeat, command policy refuse/confirm, research report rejects missing sources, knowledge dedup and delete, and schedule stays off by default.

## Verification

- `python -m unittest` from `jarvis/` for the new tests, including all four greeting periods.
- With the existing server on 8765, restart that process only if env keys change. In the browser: load the console, confirm one time-appropriate greeting plays, refresh and confirm the same line returns with a TTS cache hit, then start a message and confirm a second load does not talk over that conversation. Switch Serious Mode from the ask box, and confirm the mode chip and a refused destructive command. Research is checked against a live search only when DuckDuckGo is reachable. Otherwise the UI must show the real failure.
