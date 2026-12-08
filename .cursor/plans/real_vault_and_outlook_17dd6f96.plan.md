---
name: Real vault and Outlook
overview: Turn off demo mode, point the vault at a new folder you own, and read Outlook mail plus today’s calendar through Microsoft Graph. Nothing is sent, and the Work tree is not indexed.
todos:
  - id: vault-dirs
    content: Create D:/Pixelcare Consulting/GILVOR Clients, Notes, Extra, and .secrets; set JARVIS_DEMO=0 and the three vault paths in jarvis/.env
    status: pending
  - id: graph-client
    content: Add stdlib read-only Microsoft Graph device-code client and route inbox/calendar through it when demo is off
    status: pending
  - id: no-demo-copy
    content: Remove fixture fallback and demo-only labels/suggestions from real-mode brief, inbox, plan, and greeting
    status: pending
  - id: docs
    content: Document vault paths, Graph keys, and the one-time Azure sign-in in .env.example, README, CLAUDE.md, and prompt.md
    status: pending
isProject: false
---

# Real vault and read-only Outlook

Demo stays off. Notes come from a new vault. Mail and calendar come from your Microsoft 365 account (`gilbert@pixelcareconsulting.com`), read-only. GILVOR still cannot send mail, messages, or invites.

```mermaid
flowchart LR
  env["jarvis/.env JARVIS_DEMO=0"]
  vault["GILVOR Clients Notes Extra"]
  graph["Microsoft Graph Mail.Read Calendars.Read"]
  tools["brief inbox plan search"]
  env --> vault
  env --> graph
  vault --> tools
  graph --> tools
```

## Vault paths

Create these empty folders (no sample notes, no Work tree, no Personal or My Documents):

- `D:/Pixelcare Consulting/GILVOR/Clients`
- `D:/Pixelcare Consulting/GILVOR/Notes`
- `D:/Pixelcare Consulting/GILVOR/Extra`

In [jarvis/.env](jarvis/.env) set `JARVIS_DEMO=0` and uncomment the three vault keys with those paths (forward slashes). Drop `.md`, `.txt`, or `.pdf` files in later; [jarvis/agent/vault.py](jarvis/agent/vault.py) already indexes those and skips `.git` and `node_modules`.

`GILVOR_INBOX_PATH` and `GILVOR_CALENDAR_PATH` stay unused. Live mode does not read the deleted demo JSON under `data/fixtures/Day/`.

## Read-only Outlook

New stdlib module `jarvis/agent/live_day.py` (no new packages):

- Device-code sign-in against `login.microsoftonline.com`.
- Delegated scopes only: `User.Read`, `Mail.Read`, `Calendars.Read`, `offline_access`. No send or write scopes.
- Refresh token stored at `D:/Pixelcare Consulting/GILVOR/.secrets/graph-token.json` (outside the git repo).
- Inbox: latest messages mapped to the existing item shape (`source`, `from`, `subject`, `preview`, `received`, `priority`).
- Calendar: today’s events in `Asia/Manila` mapped to the existing event shape.
- Short in-memory cache so brief and plan do not hammer Graph.
- If the client id is missing or sign-in is not finished, tools say so and return no items. They never fall back to demo fixtures.

You still create the Azure app once (I cannot register it in your tenant):

1. Azure portal, App registrations, new public client named GILVOR.
2. Allow public client flows.
3. Delegated Graph permissions: `Mail.Read`, `Calendars.Read`, `User.Read`, `offline_access`.
4. Put the Application (client) ID in `.env` as `GILVOR_GRAPH_CLIENT_ID`. Tenant default `organizations`.

On startup, if there is no token, the server prints the device code and `https://microsoft.com/devicelogin`. You sign in once in the browser.

## Code that must stop saying “demo”

- [jarvis/agent/data.py](jarvis/agent/data.py): when `JARVIS_DEMO=0`, `load_inbox` / `load_calendar` call Graph. Remove the fallback to `data/fixtures/Day/*.json`.
- [jarvis/agent/tools.py](jarvis/agent/tools.py): inbox, brief, and day-plan labels follow the live source. Drop the hardcoded demo suggestions (workshop room, ClickUp overdue, Trellis cards) unless demo mode is on. Suggestions in live mode come only from the messages and events just loaded.
- [jarvis/agent/conversation.py](jarvis/agent/conversation.py): greeting no longer says “demo day stack” when demo is off.

## Docs

Update [jarvis/.env.example](jarvis/.env.example), [jarvis/README.md](jarvis/README.md), [jarvis/CLAUDE.md](jarvis/CLAUDE.md), and [jarvis/prompt.md](jarvis/prompt.md) so real mode is: local vault plus read-only Outlook, and unsigned Graph is stated honestly. `.env.example` gets the new keys with empty values. No secrets in git. There is no `content/releases.ts` in this repo, so no release file change.
