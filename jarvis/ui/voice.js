/**
 * GILVOR voice — MediaRecorder + AnalyserNode VAD.
 * SILENCE_MS named constant (~900). Level loop uses setInterval (not rAF).
 * Mic is deaf while TTS plays; barge-in via Mic, Space, or Esc.
 */
(function (global) {
  "use strict";

  const SILENCE_MS = 900;
  const LEVEL_INTERVAL_MS = 50;
  const SPEECH_THRESHOLD = 0.045;
  const MIN_SPEECH_MS = 280;

  function VoiceController(hooks) {
    this.hooks = hooks || {};
    this.stream = null;
    this.recorder = null;
    this.chunks = [];
    this.audioCtx = null;
    this.analyser = null;
    this.levelTimer = null;
    this.silenceStartedAt = null;
    this.speechStartedAt = null;
    this.heardSpeech = false;
    this.listening = false;
    this.speaking = false;
    this.deaf = false;
    this.muted = false;
    this.audioEl = null;
    this.mimeType = "";
  }

  VoiceController.prototype.setMuted = function setMuted(muted) {
    this.muted = !!muted;
    if (this.muted) this.stopSpeaking(true);
  };

  VoiceController.prototype._emit = function _emit(name, payload) {
    const fn = this.hooks[name];
    if (typeof fn === "function") fn(payload);
  };

  VoiceController.prototype._loudError = function _loudError(kind, message) {
    this._emit("error", { kind: kind, message: message });
  };

  VoiceController.prototype._pickMime = function _pickMime() {
    const candidates = [
      "audio/webm;codecs=opus",
      "audio/webm",
      "audio/ogg;codecs=opus",
      "audio/mp4",
    ];
    for (let i = 0; i < candidates.length; i += 1) {
      if (window.MediaRecorder && MediaRecorder.isTypeSupported(candidates[i])) {
        return candidates[i];
      }
    }
    return "";
  };

  VoiceController.prototype._ensureMic = async function _ensureMic() {
    if (this.stream) return this.stream;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error("Microphone API unavailable in this browser.");
    }
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        channelCount: 1,
      },
    });
    this.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const source = this.audioCtx.createMediaStreamSource(this.stream);
    this.analyser = this.audioCtx.createAnalyser();
    this.analyser.fftSize = 2048;
    source.connect(this.analyser);
    return this.stream;
  };

  VoiceController.prototype._level = function _level() {
    if (!this.analyser) return 0;
    const data = new Uint8Array(this.analyser.fftSize);
    this.analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (let i = 0; i < data.length; i += 1) {
      const v = (data[i] - 128) / 128;
      sum += v * v;
    }
    return Math.sqrt(sum / data.length);
  };

  VoiceController.prototype._startLevelLoop = function _startLevelLoop() {
    const self = this;
    this._stopLevelLoop();
    this.levelTimer = setInterval(function () {
      if (!self.listening || self.deaf) {
        self._emit("level", { level: 0, listening: false });
        return;
      }
      const level = self._level();
      self._emit("level", { level: level, listening: true });

      const now = Date.now();
      if (level >= SPEECH_THRESHOLD) {
        if (!self.heardSpeech) {
          self.speechStartedAt = now;
        }
        self.heardSpeech = true;
        self.silenceStartedAt = null;
        self._emit("caption", { text: "Listening…", interim: true });
      } else if (self.heardSpeech) {
        if (!self.silenceStartedAt) self.silenceStartedAt = now;
        const silentFor = now - self.silenceStartedAt;
        const spokeFor = now - (self.speechStartedAt || now);
        if (spokeFor >= MIN_SPEECH_MS && silentFor >= SILENCE_MS) {
          self.stopListening(true);
        }
      }
    }, LEVEL_INTERVAL_MS);
  };

  VoiceController.prototype._stopLevelLoop = function _stopLevelLoop() {
    if (this.levelTimer) {
      clearInterval(this.levelTimer);
      this.levelTimer = null;
    }
  };

  VoiceController.prototype.bargeIn = function bargeIn() {
    this.stopSpeaking(true);
    this.startListening();
  };

  VoiceController.prototype.toggleListening = function toggleListening() {
    if (this.speaking) {
      this.bargeIn();
      return;
    }
    if (this.listening) {
      this.stopListening(true);
      return;
    }
    this.startListening();
  };

  VoiceController.prototype.startListening = async function startListening() {
    if (this.listening) return;
    if (this.speaking) this.stopSpeaking(true);
    this.deaf = false;
    try {
      await this._ensureMic();
      if (this.audioCtx && this.audioCtx.state === "suspended") {
        await this.audioCtx.resume();
      }
    } catch (err) {
      this._loudError(
        "mic",
        "MIC UNAVAILABLE — " + (err && err.message ? err.message : String(err))
      );
      return;
    }

    this.mimeType = this._pickMime();
    if (!window.MediaRecorder) {
      this._loudError("mic", "MIC UNAVAILABLE — MediaRecorder not supported.");
      return;
    }

    this.chunks = [];
    this.heardSpeech = false;
    this.silenceStartedAt = null;
    this.speechStartedAt = null;
    try {
      this.recorder = this.mimeType
        ? new MediaRecorder(this.stream, { mimeType: this.mimeType })
        : new MediaRecorder(this.stream);
    } catch (err) {
      this._loudError("mic", "MIC UNAVAILABLE — cannot start recorder: " + err.message);
      return;
    }

    const self = this;
    this.recorder.ondataavailable = function (ev) {
      if (ev.data && ev.data.size > 0) self.chunks.push(ev.data);
    };
    this.recorder.onerror = function () {
      self._loudError("mic", "MIC ERROR — MediaRecorder failed.");
      self.stopListening(false);
    };
    this.recorder.start(200);
    this.listening = true;
    this._emit("state", { state: "listening" });
    this._emit("caption", { text: "Listening — pause to send (~900ms silence)", interim: true });
    this._startLevelLoop();
  };

  VoiceController.prototype.stopListening = function stopListening(submit) {
    if (!this.listening && !this.recorder) return;
    const self = this;
    const shouldSubmit = !!submit;
    this.listening = false;
    this._stopLevelLoop();
    this._emit("level", { level: 0, listening: false });

    const recorder = this.recorder;
    this.recorder = null;
    if (!recorder) {
      this._emit("state", { state: "idle" });
      return;
    }

    recorder.onstop = function () {
      const type = self.mimeType || recorder.mimeType || "audio/webm";
      const blob = new Blob(self.chunks, { type: type });
      self.chunks = [];
      if (!shouldSubmit || blob.size < 256) {
        self._emit("state", { state: "idle" });
        self._emit("caption", { text: "", interim: false });
        return;
      }
      self._transcribe(blob, type);
    };
    try {
      if (recorder.state !== "inactive") recorder.stop();
      else recorder.onstop();
    } catch (_err) {
      this._emit("state", { state: "idle" });
    }
  };

  VoiceController.prototype._transcribe = async function _transcribe(blob, type) {
    this._emit("state", { state: "thinking" });
    this._emit("caption", { text: "Transcribing…", interim: true });
    try {
      const res = await fetch("/api/listen", {
        method: "POST",
        headers: { "Content-Type": type || "audio/webm" },
        body: blob,
      });
      const payload = await res.json().catch(function () {
        return {};
      });
      if (!res.ok) {
        throw new Error(payload.error || ("HTTP " + res.status));
      }
      const text = (payload.text || "").trim();
      if (!text) {
        throw new Error("Empty transcript.");
      }
      this._emit("caption", { text: text, interim: false });
      this._emit("transcript", { text: text });
    } catch (err) {
      this._loudError(
        "transcriber",
        "TRANSCRIBER UNAVAILABLE — " + (err && err.message ? err.message : String(err))
      );
      this._emit("state", { state: "idle" });
      this._emit("caption", { text: "", interim: false });
    }
  };

  VoiceController.prototype.speakText = async function speakText(text) {
    if (this.muted) {
      this._emit("state", { state: "idle" });
      return;
    }
    const cleaned = (text || "").trim();
    if (!cleaned) {
      this._emit("state", { state: "idle" });
      return;
    }

    // Deaf while speaking
    if (this.listening) this.stopListening(false);
    this.deaf = true;
    this.speaking = true;
    this._emit("state", { state: "speaking" });
    this._emit("caption", { text: cleaned, interim: false });

    try {
      const res = await fetch("/api/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: cleaned }),
      });
      if (!res.ok) {
        const payload = await res.json().catch(function () {
          return {};
        });
        throw new Error(payload.error || ("HTTP " + res.status));
      }
      const buf = await res.arrayBuffer();
      const blob = new Blob([buf], { type: "audio/mpeg" });
      const url = URL.createObjectURL(blob);
      await this._playUrl(url);
      URL.revokeObjectURL(url);
    } catch (err) {
      this._loudError(
        "tts",
        "VOICE UNAVAILABLE — " + (err && err.message ? err.message : String(err))
      );
    } finally {
      this.speaking = false;
      this.deaf = false;
      if (!this.listening) this._emit("state", { state: "idle" });
    }
  };

  VoiceController.prototype._playUrl = function _playUrl(url) {
    const self = this;
    return new Promise(function (resolve) {
      self.stopSpeaking(false);
      const audio = new Audio(url);
      self.audioEl = audio;
      audio.onended = function () {
        self.audioEl = null;
        resolve();
      };
      audio.onerror = function () {
        self.audioEl = null;
        self._loudError("tts", "VOICE PLAYBACK FAILED — cannot play mp3.");
        resolve();
      };
      const playPromise = audio.play();
      if (playPromise && typeof playPromise.catch === "function") {
        playPromise.catch(function (err) {
          self._loudError("tts", "VOICE PLAYBACK BLOCKED — " + err.message);
          resolve();
        });
      }
    });
  };

  VoiceController.prototype.stopSpeaking = function stopSpeaking(emitIdle) {
    if (this.audioEl) {
      try {
        this.audioEl.pause();
        this.audioEl.src = "";
      } catch (_err) {
        /* ignore */
      }
      this.audioEl = null;
    }
    this.speaking = false;
    this.deaf = false;
    if (emitIdle) this._emit("state", { state: "idle" });
  };

  global.GilvorVoice = {
    VoiceController: VoiceController,
    SILENCE_MS: SILENCE_MS,
  };
})(window);
