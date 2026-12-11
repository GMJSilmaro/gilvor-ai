---
name: Premium voice delivery
overview: Replace KittenTTS with VoiceStudio’s Sherpa-ONNX Piper British male voice, and speak one prepared sentence-level clip at conversational speed so GILVOR stops reading word by word.
todos:
  - id: speech-prep
    content: "Add speech.prepare: spoken wording, numbers, Markdown/URL stripping, delivery pace 0.95–1.05"
    status: pending
  - id: sherpa-alan
    content: Point speak() at sherpa-onnx, voice default, speed 1.0; loud error if that engine is not loaded
    status: pending
  - id: playback-keep
    content: Keep one-clip queued playback and barge-in; do not stream or split sentences
    status: pending
  - id: tests-docs
    content: Update voice tests, add speech tests for the five lines, document Alan setup, restart the existing GILVOR process
    status: pending
isProject: false
---

# Premium local voice delivery

The current voice is choppy because of the model, not because the browser splits words.

[jarvis/agent/voice.py](jarvis/agent/voice.py) sends one full string to VoiceStudio as `model_id=kittentts`, voice `expr-voice-5-m`, speed `0.9`. [jarvis/ui/voice.js](jarvis/ui/voice.js) already plays that reply as one MP3, queues the next line, and cuts playback when you speak. VoiceStudio applies **speed only**. Stability, similarity, and style are ignored. KittenTTS has eight English presets and no British accent, which is why it separates words and sounds thin.

Kokoro’s British males (`bm_george`, `bm_lewis`) are better, but VoiceStudio on Windows does not load Kokoro. Its Sherpa adapter runs VITS/Piper, and the native Kokoro engine is Apple-only. Cloud ElevenLabs stays rejected.

The voice that fits this machine is Piper **en_GB Alan medium**: a clear British male neural voice, one speaker, natural sentence prosody, local, no weights in this repo.

```mermaid
flowchart LR
  spoken[Spoken line] --> prep[speech.prepare]
  prep --> oneClip["POST one full line"]
  oneClip --> studio["VoiceStudio sherpa-onnx"]
  studio --> alan[Piper en_GB Alan]
  alan --> mp3[One MP3]
  mp3 --> play[Queued playback]
```

## Engine

In [jarvis/agent/voice.py](jarvis/agent/voice.py), [jarvis/.env.example](jarvis/.env.example), and the voice keys already in [jarvis/.env](jarvis/.env):

- `VOICESTUDIO_TTS_MODEL=sherpa-onnx`
- `VOICESTUDIO_VOICE_ID=default` (Alan is the loaded model; `expr-voice-5-m` would 404)
- `VOICESTUDIO_TTS_SPEED=1.0`

Keep loopback-only, the speak lock, and the single capped 429 retry. Do not send ignored cloud voice settings. Do not start, docker, or vendor VoiceStudio. Do not copy model files into this repo.

If Sherpa is not the active engine, speak fails with a short message that the British voice is not loaded. Do not fall back to KittenTTS.

You set this once in the VoiceStudio process, outside GILVOR, then leave that one process running:

- `pip install sherpa-onnx` in VoiceStudio’s environment
- Unpack [vits-piper-en_GB-alan-medium](https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-en_GB-alan-medium.tar.bz2) somewhere permanent, not in this repo
- `OMNIVOICE_SHERPA_MODEL` points at that unpacked folder (it contains `tokens.txt`, the voice `.onnx`, and `espeak-ng-data`)
- `OMNIVOICE_TTS_BACKEND=sherpa-onnx`
- Restart VoiceStudio yourself if it is not already on that engine. GILVOR will not start a second process on port 3900.

After the `.env` edit, restart the existing `python -m agent.main` on port 8765 so the new values load.

## Speech preparation

New [jarvis/agent/speech.py](jarvis/agent/speech.py), called inside `speak()` before the HTTP body. The on-screen reply stays as written. Only the audio text changes.

- Strip Markdown, code fences, and raw URLs. Keep link labels. Do not read fences or addresses unless the line is only a URL, in which case say “a link”.
- Turn headings, bullets, and label colons into spoken sentences. `CPU: 45%` becomes “C.P.U. utilization is at forty-five percent.” `RAM: 8GB` becomes “Eight gigabytes of R.A.M.” A leading count such as `3 tasks pending` becomes “three tasks are still pending.”
- Say numbers, clock times, dates, and simple currencies as words. Leave names and ordinary prose alone.
- Collapse whitespace. Em dashes become comma pauses. One space between words. A pause only at real punctuation.
- Drop nothing that changes the meaning, and do not add filler.

`Your system is operational. CPU: 45%. RAM: 8GB. 3 tasks pending.` becomes one connected line in that style, not three barked labels.

## Delivery

VoiceStudio cannot change emotion. Delivery is pace plus phrasing, clamped to **0.95–1.05**:

- Greeting: 0.98
- Normal: 1.00
- Serious or research: 0.97, slightly more deliberate commas, no extra wit
- Warning: 1.03, firmer wording, no shouting

`speak()` picks this from the prepared line (greeting, “serious mode”, warning words, “research” / “findings”). The whole line is still one request. No per-word chunks, no sentence streaming, and no robotic effect.

## Playback

Leave the single-clip queue in [jarvis/ui/voice.js](jarvis/ui/voice.js). Do not call `/stream`. Sentence streaming is what inserts audible gaps, and quality matters more than starting sooner.

What stays: one in-flight synthesis, play in order, finish before the next reply, and `stopSpeaking` aborts the fetch and the audio when you talk. Greetings, ask replies, meetings, and mute are unchanged.

## Tests

Update [jarvis/tests/test_staff_voice.py](jarvis/tests/test_staff_voice.py) for `sherpa-onnx`, voice `default`, and speed `1.0`. Add [jarvis/tests/test_speech.py](jarvis/tests/test_speech.py) for the telemetry example, Markdown and URL removal, and the five lines below passing through as connected sentences. Speed for every delivery stays inside 0.95–1.05.

After VoiceStudio is on Alan, POST these five lines to `/api/speak` and confirm each returns one playable MP3 with no error banner:

1. Good evening, Sir Gilbert. All systems are operational. I've been standing by and I'm ready to assist you.
2. Sir, I've completed the research. I found three important developments that deserve your attention. Allow me to walk you through the findings.
3. Serious mode activated. I'm analyzing the available information, verifying the sources, and preparing a comprehensive intelligence report.
4. Of course, sir. I've taken care of that. Is there anything else you'd like me to investigate?
5. Your processor utilization is currently at forty-five percent, and memory consumption is within normal operating limits.

Document the Alan setup in [jarvis/README.md](jarvis/README.md). This app has no `content/releases.ts`. Greeting text, Normal and Serious behavior, computer control, research, and memory stay as they are.
