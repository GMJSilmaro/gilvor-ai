---
name: Fix local voice queue
overview: Stop GILVOR from knocking VoiceStudio over while it is still loading, move the talking orb to the center with an original particle ring, and show today’s weather as a live Himawari satellite map.
todos:
  - id: ready-probe
    content: Treat VoiceStudio status starting as not ready, with a PyTorch-loading detail
    status: pending
  - id: serialize-retry
    content: Serialize speak() and retry HTTP 429 once with a capped wait
    status: pending
  - id: jarvis-voice
    content: Send Kitten male preset expr-voice-5-m and speed 0.9; do not send cloud voice settings that VoiceStudio ignores
    status: pending
  - id: console-wait
    content: Poll while VoiceStudio is loading, then greet once; do not overlap speak fetches
    status: pending
  - id: tests-restart
    content: Cover starting, 429-then-ok, and busy; restart the single GILVOR process and check the greeting
    status: pending
  - id: satellite-weather
    content: On a weather ask, fill the stage with a live Himawari satellite map, white coastlines, and a HUD of the real Open-Meteo numbers
    status: pending
  - id: center-orb
    content: While GILVOR is speaking, listening, or thinking, show a center-stage particle ring and the spoken line; leave a small status on the right rail
    status: pending
  - id: studio-crash
    content: Do not speak or retry while VoiceStudio is starting or the socket is dead; one kitten request only after health is ready
    status: pending
isProject: false
---

# Fix the local voice refusal

The banner in your screenshot is not a cloud timeout. VoiceStudio on `127.0.0.1:3900` answered immediately with **HTTP 429**: its local worker pool is saturated (`0 running, 1 already queued on 1 worker`). That request never started. A check just now still gets **HTTP 503** — VoiceStudio 0.6.0 is on `Loading ML runtime (PyTorch)`.

Local does not mean instant. The whole VoiceStudio process loads PyTorch before any engine can speak. KittenTTS itself is a small CPU model and is quick only after that startup finishes. This PC has one worker, so a second speak is refused instead of waiting in line.

```mermaid
flowchart LR
  boot["Console load"]
  probe["GET health"]
  speak["POST /api/speak"]
  vs["VoiceStudio one worker"]
  boot --> probe
  probe -->|"503 still counts as ready"| speak
  speak --> vs
  vs -->|"429 queue full"| banner["Red VOICE UNAVAILABLE"]
```

## Why it keeps happening

- [jarvis/agent/voice.py](jarvis/agent/voice.py) `_probe_reachable` treats any HTTP response, including “still starting”, as ready. The console then speaks the greeting at once.
- [jarvis/agent/main.py](jarvis/agent/main.py) uses `ThreadingHTTPServer`, and [jarvis/ui/voice.js](jarvis/ui/voice.js) does not mark speech in flight until audio starts playing. A reload, or a greeting plus Brief, sends two TTS calls. The second one is the 429 you see. GILVOR prints the raw JSON and does not retry, even though VoiceStudio says the request is safe to retry.
- [jarvis/.env](jarvis/.env) already pins `VOICESTUDIO_TTS_MODEL=kittentts` and `VOICESTUDIO_VOICE_ID=default`. `default` is the active engine’s own voice. The saved ElevenLabs voice id is a cloud British voice. VoiceStudio returns `voice_not_found` for that id, and GILVOR stays on loopback.

## Voice character

VoiceStudio’s ElevenLabs-compatible API applies **speed** only. `stability`, `similarity_boost`, and `style` are accepted and ignored. KittenTTS has eight English presets and no British accent. We will not download another model and we will not call ElevenLabs.

Use the deeper male preset `expr-voice-5-m` and `speed` about `0.9` so the line is measured rather than bright. That is the local stand-in for a high-stability, low-style JARVIS read.

## Changes

1. **Ready means finished starting** in [jarvis/agent/voice.py](jarvis/agent/voice.py). `GET /health` with `status: starting` is not configured. The detail says VoiceStudio is still loading PyTorch.
2. **One speak at a time, and do not poke a dying process.** A lock around `speak()` so two console requests cannot hit the single worker together. On HTTP 429, wait once (cap the wait) and retry the same body only if `/health` is still up. If the socket closes, stop. Say VoiceStudio stopped. Do not retry in a loop, and do not start VoiceStudio from GILVOR.
3. **Preset and pace** in the TTS JSON: `model_id=kittentts`, voice id `expr-voice-5-m`, `voice_settings.speed=0.9`. New env keys `VOICESTUDIO_VOICE_ID` and `VOICESTUDIO_TTS_SPEED` in [jarvis/.env](jarvis/.env) and [jarvis/.env.example](jarvis/.env.example). Do not send the ElevenLabs key or cloud voice id.
4. **Console** in [jarvis/ui/app.js](jarvis/ui/app.js) and [jarvis/ui/voice.js](jarvis/ui/voice.js): while VoiceStudio is still loading, show that status instead of “not reachable”, poll health a few times, then speak the greeting once. Do not start a second fetch while one speak is in flight.
5. **Tests** in [jarvis/tests/test_staff_voice.py](jarvis/tests/test_staff_voice.py): starting health is not configured; a 429 then a 200 returns audio and sends the male preset plus speed; a second 429 becomes the short busy message.
6. **Satellite weather stage**, described below. Restart the existing `python -m agent.main` on port 8765 after the `.env` edit. Do not start a second GILVOR or a second VoiceStudio.

## Weather stage

The center stage today is a text list: condition, one temperature line, and hour chips on a flat dark panel ([jarvis/ui/index.html](jarvis/ui/index.html) `#weatherStage`, filled by `showWeather` in [jarvis/ui/app.js](jarvis/ui/app.js)). The numbers are real Open-Meteo readings. The picture you want is the Zoom Earth satellite: black ocean, live cloud, white coastlines, and a small readout on top. That view stays inside GILVOR. We will not iframe Zoom Earth and we will not pull its tiles.

```mermaid
flowchart LR
  ask["how's the weather today"]
  meteo["Open-Meteo"]
  stage["Center stage"]
  gibs["NASA GIBS Himawari"]
  ask --> meteo
  meteo -->|"temp, condition, lat, lon"| stage
  gibs -->|"latest cloud tiles"| stage
```

What the picture is made of:

- **Clouds:** NASA GIBS Himawari AHI, Web Mercator, latest frame. Himawari covers the Philippines. No API key. This is the same satellite family Zoom Earth credits (JMA / Himawari), not a ground photo.
- **Coastlines and place names:** a small Natural Earth coastline file in thin white, plus Natural Earth populated places whose names are in that file (Cebu, Davao, and the rest only when the dataset has them). Nothing is typed in by hand. The browser point gets a crosshair even when it is not a listed city.
- **HUD:** crosshair on that lat/lon, mono coordinates, condition and temperature from the report we already speak, and the existing hourly strip along the bottom. A corner line says the imagery source. The frame stays in the current cyan console, full-bleed in the center stage, with the Graph control still returning to the vault graph.
- **Zoom:** regional, about the width of Mindanao, not a street roof. Scroll can zoom, but the first frame is the weather picture.

[jarvis/agent/weather.py](jarvis/agent/weather.py) `fetch_forecast` does not return lat/lon today. Add them to the report so the map can center without guessing a city. Widen the weather phrase in [jarvis/agent/conversation.py](jarvis/agent/conversation.py) and `isWeatherAsk` so “how’s the weather” and “hows the weather today” open this view.

If GIBS does not answer, leave the map area empty, keep the Open-Meteo HUD, and say the satellite layer failed. Do not substitute a painted cloud or a stock photo.

Leaflet stays as two local files under `jarvis/ui/` (no build, no CDN required for the library). Tiles themselves need the network, same as Open-Meteo. No second server. [jarvis/tests/test_weather.py](jarvis/tests/test_weather.py) should assert the report includes the coordinates that were asked for, and that “how’s the weather today” still routes to `check_weather`.

The satellite map and the talking orb share the center stage. The orb is an overlay. When speech ends it leaves, and the map or the vault graph is still there underneath.

## Center orb while GILVOR talks

The circle, the greeting, and the idle / listening / thinking / speaking chips sit in the right rail ([jarvis/ui/index.html](jarvis/ui/index.html) `#reactor`, caption in `#liveCaption`). The rings are static CSS. While GILVOR is speaking, listening, or thinking, that moment moves to the middle of the stage.

- A canvas in the center of [jarvis/ui/index.html](jarvis/ui/index.html) `.stage`, above the graph and above the weather map. Concentric rings, a bright core, and particles orbiting the circle. Speaking draws them out with the playback level. Listening uses the mic level already measured in [jarvis/ui/voice.js](jarvis/ui/voice.js). Thinking keeps a slow orbit. Idle returns the big orb to the rail and leaves the small circle there as status.
- The spoken line sits under the orb, in the middle, including the greeting. The right rail keeps the four state chips so you can still see the mode, without a second copy of the sentence.
- The animation is original, in the existing cyan. No Iron Man frames, logos, or sound. The canvas runs only while the orb is up, and it stops when the tab is hidden.
- Fix the greeting string in [jarvis/ui/app.js](jarvis/ui/app.js) from `Greeting's` to `Greetings,` while that line moves.

## Why VoiceStudio keeps crashing

The process is not timing out. It is exiting. A few minutes ago `GET /health` was HTTP 503, step `ml_imports`, label `Loading ML runtime (PyTorch)`. The speak that landed during that startup came back HTTP 429: one local worker, one job already queued, zero running. The console now says VoiceStudio is not reachable, which means that process is gone and port 3900 is closed.

VoiceStudio 0.6.0 boots PyTorch for its default GPU engine even when GILVOR asks for KittenTTS. Submitting speech while that load is in progress is the crash class their own notes describe: one worker, a queued job that never starts, and the process dies with the GPU still held. A second GILVOR tab or a greeting plus Brief makes it worse, because [jarvis/agent/main.py](jarvis/agent/main.py) is a threaded server and both speaks go out at once. Ollama on the same card makes the heavy engine more likely to die. KittenTTS itself is a small CPU model and is not what needs the GPU.

What GILVOR will do:

- Treat `status: starting` and a refused socket as down. Do not speak, and do not retry, until `/health` is actually ready.
- After it is ready, send one `kittentts` request at a time. One capped retry on 429 only. A dropped connection ends the attempt.
- Do not start, docker, or vendor VoiceStudio. Do not raise `OMNIVOICE_GPU_WORKERS`. That setting is what overflows a small GPU.

What you do in the VoiceStudio window, once: set the TTS engine to KittenTTS and leave that one process running. If it has already quit, start it yourself a single time and wait until health is no longer `Loading ML runtime`. GILVOR will stay quiet until then.

## Check

Reload the console after VoiceStudio’s health is no longer `starting`. The greeting should play in the male preset without the red 429 banner. While that line is spoken, the particle ring and the sentence are in the center of the stage, and the right rail only shows the state. When speech ends, the center orb leaves. If PyTorch is still loading, or the process has quit, the status says so once and GILVOR does not keep calling port 3900. A second speak while the first is in flight waits instead of painting VOICE UNAVAILABLE.

Ask “how’s the weather today” with location allowed. The center stage should be a regional satellite picture centered on that point, with clouds from the latest Himawari frame, white coastlines, a crosshair, and the same Open-Meteo temperature already spoken. Graph returns to the vault graph. If the satellite tiles fail, the HUD still shows the forecast and says the imagery failed. Do not draw stand-in clouds.
