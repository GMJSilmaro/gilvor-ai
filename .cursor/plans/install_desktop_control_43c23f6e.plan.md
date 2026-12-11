---
name: Install desktop control
overview: Install pyautogui and pygetwindow into the current Python, then restart the single GILVOR process so Serious Mode can focus, type, and send hotkeys. Scheduled briefings stay off.
todos:
  - id: pip-install
    content: pip install pyautogui and pygetwindow with the GILVOR Python
    status: pending
  - id: restart-check
    content: Restart the single server on 8765 and confirm computer_available is true while schedule_enabled stays false
    status: pending
isProject: false
---

# Install desktop control

GILVOR already treats desktop control as optional. [jarvis/agent/computer.py](jarvis/agent/computer.py) sets `COMPUTER_AVAILABLE` only when both imports succeed. The process on port 8765 started without them, so focus, typing, and hotkeys still report that the packages are missing.

## Install

From `jarvis/`, using the same interpreter that runs the app (`python` on this machine):

```bash
python -m pip install pyautogui pygetwindow
```

No requirements file will be added. [jarvis/README.md](jarvis/README.md) and [jarvis/.env.example](jarvis/.env.example) already document this command. Scheduled briefings stay disabled. Do not write `memory/schedule.json` and do not call `schedule.enable()`.

## Reload the one server

The running process will not see new packages until it is restarted. Stop only the existing listener on `127.0.0.1:8765`, then start one `python -m agent.main` from `jarvis/`. Do not leave a second process on that port.

## Check

- `python -c "import pyautogui, pygetwindow"` succeeds.
- `GET /api/status` reports `computer_available: true` and `schedule_enabled: false`.
- Do not move the mouse or send a hotkey during this check. Availability is the import flag, not a desktop action.
