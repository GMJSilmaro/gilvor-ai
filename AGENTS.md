## Learned User Preferences

- Run GILVOR in real mode (`JARVIS_DEMO=0`) with the live vault and read-only Outlook. Do not serve demo fixtures or invent mail, meetings, notes, quotes, or prices.
- When the LLM is configured and the call succeeds, spoken replies come from the model and stay grounded in tool results. Do not speak vault-score lines such as "Top vault hit … scored." If the call fails, show the real error. Say the model is missing only when it is unset.
- Do not start a second process if something is already listening on port 8765. After `jarvis/.env` edits, restart the existing `python -m agent.main` process so the new values load.
- Do not print, log, or commit secrets from `jarvis/.env` or the Graph token file.
- Outlook, WhatsApp, and ClickUp should be live sources in GILVOR. Delegated Outlook stays read-only. Never send email, messages, or calendar invites.

## Learned Workspace Facts

- GILVOR is a stdlib Python app in `jarvis/`. Run `python -m agent.main` from `jarvis/`. The UI is http://127.0.0.1:8765/. Identity and guardrails are in `jarvis/CLAUDE.md` (user: Gilbert Silmaro).
- Active real-mode vault folders are `D:/Pixelcare Consulting/GILVOR/Clients`, `D:/Pixelcare Consulting/GILVOR/Notes`, and `D:/Pixelcare Consulting/GILVOR/Extra`. Searchable notes are `.md`, `.txt`, and `.pdf`.
- Read-only Outlook mail and today's calendar come from Microsoft Graph in `jarvis/agent/live_day.py` (device login; scopes `User.Read`, `Mail.Read`, `Calendars.Read`, `offline_access`). The refresh token file is only under `D:/Pixelcare Consulting/GILVOR/.secrets`. Until sign-in finishes, inbox and calendar stay empty.
- Chat uses OpenRouter. `GILVOR_LLM_BASE_URL` is `https://openrouter.ai/api/v1`. `jarvis/agent/llm.py` appends `/chat/completions` unless the base already ends with that path. A doubled path returns HTTP 404 and the UI shows MODEL ERROR.
- `jarvis/agent/envfile.py` loads `.env` with `os.environ.setdefault`, so a running server keeps old values until that process is restarted.
