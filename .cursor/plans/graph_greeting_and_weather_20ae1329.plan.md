---
name: Graph greeting and weather
overview: The center of the console becomes the knowledge graph, the AI org moves to the top of the right rail, GILVOR greets you by time of day, and “check the weather” replaces the graph with a live local forecast it speaks aloud. Speech is silent because VoiceStudio audio is not requested as MP3.
todos:
  - id: fix-playback
    content: Request MP3 from VoiceStudio and start the Speaking state only when playback starts
    status: pending
  - id: layout-graph-org
    content: Default the center to the graph and move the AI org to the top of the right rail
    status: pending
  - id: greeting
    content: Greet Gilbert by Manila time of day, spoken once
    status: pending
  - id: weather-view
    content: "Weather intent: geolocation, Open-Meteo panel in the center, spoken explanation, return to graph"
    status: pending
isProject: false
---

# Graph in the middle, org on the right, spoken greeting and weather

## Why there is no sound

The reactor shows **Speaking** as soon as text is ready, before audio starts ([jarvis/ui/voice.js](jarvis/ui/voice.js) emits `speaking` and the caption first). `/api/speak` then labels the bytes `audio/mpeg`, but [jarvis/agent/voice.py](jarvis/agent/voice.py) `speak()` no longer sends `output_format=mp3_44100_128`. VoiceStudio’s KittenTTS reply is not an MP3 the browser can play, so the state says speaking and the speakers stay quiet.

Fix: request `output_format=mp3_44100_128` on the loopback TTS URL, and only then mark speaking when `audio.play()` actually starts. If playback fails, show the existing voice banner instead of staying on Speaking.

## Layout

Today Org is the default center and the graph canvas is `hidden` ([jarvis/ui/index.html](jarvis/ui/index.html)).

- Center stage is the **graph** on load. Remove the Org/Graph toggle from the middle.
- Move the AI org (You, GILVOR, Architect, Forge, Signal, Sentinel, Quill) into the **top of the right rail**, above Filters. Compact cards, same click-to-inspect and rename. Status chips stay.
- Conversation card stays over the bottom of the graph, not instead of it.

## Greeting

On first paint of the console, using **Asia/Manila**:

- Morning before 12, afternoon before 17, evening after that.
- Spoken line and the dock: `Hi sir Gilbert. Good morning. What can I do for you today?` (afternoon / evening swapped in).
- Speak it once through the fixed VoiceStudio path. Text still shows if voice fails.

## Weather like JARVIS

New intent in [jarvis/agent/conversation.py](jarvis/agent/conversation.py) for phrases such as “check the weather today”.

- Browser asks for **current location** once. If you deny it, GILVOR says it needs location and does not invent a forecast.
- Server calls **Open-Meteo** (no API key, no spend) for that lat/lon: today’s condition, temperature, and a short hourly strip. Not demo fixtures.
- Center view swaps from the graph to a weather panel. GILVOR speaks a short explanation grounded in those numbers. A **Graph** control on that panel returns to the knowledge graph. Org stays on the right the whole time.

Outlook sign-in and blank WhatsApp are unchanged.

## Check

Reload [http://127.0.0.1:8765/](http://127.0.0.1:8765/). You should hear the greeting, see the graph in the middle and the org at the top right. Ask “Check the weather today”, allow location, and hear the forecast while the middle shows the weather panel. Restart the one process on 8765 only if Python voice code changed.
