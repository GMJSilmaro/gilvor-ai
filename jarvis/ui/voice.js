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

  function rmsFrom(analyser) {
    if (!analyser) return 0;
    const data = new Uint8Array(analyser.fftSize);
    analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (let i = 0; i < data.length; i += 1) {
      const v = (data[i] - 128) / 128;
      sum += v * v;
    }
    return Math.sqrt(sum / data.length);
  }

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
    this._cancelPlay = null;
    this.mimeType = "";
    this.playbackCtx = null;
    this.playbackAnalyser = null;
    this.playbackSrc = null;
    this.playbackTimer = null;
    this.playbackLevel = 0;
    this._speakQueue = [];
    this._speakRunning = false;
    this._speakEpoch = 0;
    this._speakAbort = null;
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
    return rmsFrom(this.analyser);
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

  VoiceController.prototype._stopPlaybackMeter = function _stopPlaybackMeter() {
    if (this.playbackTimer) {
      clearInterval(this.playbackTimer);
      this.playbackTimer = null;
    }
  };

  VoiceController.prototype._teardownAnalyser = function _teardownAnalyser() {
    this._stopPlaybackMeter();
    if (this.playbackSrc) {
      try {
        this.playbackSrc.disconnect();
      } catch (_err) {
        /* ignore */
      }
      this.playbackSrc = null;
    }
    if (this.playbackAnalyser) {
      try {
        this.playbackAnalyser.disconnect();
      } catch (_err) {
        /* ignore */
      }
      this.playbackAnalyser = null;
    }
    this.playbackLevel = 0;
  };

  VoiceController.prototype._startPlaybackMeter = function _startPlaybackMeter() {
    const self = this;
    this._stopPlaybackMeter();
    this.playbackTimer = setInterval(function () {
      const level = rmsFrom(self.playbackAnalyser);
      self.playbackLevel = level;
      self._emit("playback", { level: level });
    }, LEVEL_INTERVAL_MS);
  };

  VoiceController.prototype._prepareAnalyser = async function _prepareAnalyser(audio) {
    this._teardownAnalyser();
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return false;
    try {
      if (!this.playbackCtx) this.playbackCtx = new Ctx();
      const ctx = this.playbackCtx;
      if (ctx.state === "suspended") {
        await Promise.race([
          ctx.resume().catch(function () {}),
          new Promise(function (resolve) {
            setTimeout(resolve, 180);
          }),
        ]);
      }
      if (ctx.state !== "running") return false;
      const src = ctx.createMediaElementSource(audio);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 1024;
      analyser.smoothingTimeConstant = 0.8;
      src.connect(analyser);
      analyser.connect(ctx.destination);
      this.playbackSrc = src;
      this.playbackAnalyser = analyser;
      return true;
    } catch (_err) {
      this._teardownAnalyser();
      return false;
    }
  };

  VoiceController.prototype.speakText = function speakText(text) {
    const self = this;
    const cleaned = (text || "").trim();
    if (this.muted || !cleaned) {
      if (!this._speakRunning) this._emit("state", { state: "idle" });
      return Promise.resolve();
    }
    return new Promise(function (resolve) {
      self._speakQueue.push({ text: cleaned, resolve: resolve });
      self._drainSpeak();
    });
  };

  VoiceController.prototype._drainSpeak = function _drainSpeak() {
    if (this._speakRunning) return;
    const job = this._speakQueue.shift();
    if (!job) return;
    this._speakRunning = true;
    const self = this;
    this._speakNow(job.text).then(function () {
      self._speakRunning = false;
      job.resolve();
      self._drainSpeak();
    }, function () {
      self._speakRunning = false;
      job.resolve();
      self._drainSpeak();
    });
  };

  VoiceController.prototype._speakNow = async function _speakNow(text) {
    const epoch = this._speakEpoch;
    const cleaned = (text || "").trim();
    if (this.muted || !cleaned || epoch !== this._speakEpoch) return;

    if (this.listening) this.stopListening(false);
    this.deaf = true;
    this._emit("state", { state: "thinking" });
    this._emit("caption", { text: cleaned, interim: false });

    const ac = new AbortController();
    this._speakAbort = ac;
    try {
      const res = await fetch("/api/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: cleaned }),
        signal: ac.signal,
      });
      if (epoch !== this._speakEpoch) return;
      if (!res.ok) {
        const payload = await res.json().catch(function () {
          return {};
        });
        throw new Error(payload.error || ("HTTP " + res.status));
      }
      const cache = res.headers.get("X-GILVOR-TTS-Cache");
      if (cache) this._emit("cache", { status: cache });
      const buf = await res.arrayBuffer();
      if (epoch !== this._speakEpoch) return;
      if (!buf || buf.byteLength < 1) {
        throw new Error("empty audio");
      }
      const blob = new Blob([buf], { type: "audio/mpeg" });
      const url = URL.createObjectURL(blob);
      try {
        await this._playUrl(url, epoch);
      } finally {
        URL.revokeObjectURL(url);
      }
    } catch (err) {
      if (epoch !== this._speakEpoch) return;
      if (err && err.name === "AbortError") return;
      const message = err && err.message ? err.message : String(err);
      const playback = /play|mp3|audio|blocked|not allowed|NotAllowed/i.test(message);
      this._loudError(
        "tts",
        (playback ? "VOICE PLAYBACK FAILED — " : "VOICE UNAVAILABLE — ") + message
      );
    } finally {
      if (this._speakAbort === ac) this._speakAbort = null;
      this._teardownAnalyser();
      this.speaking = false;
      this.deaf = false;
      if (
        this._speakQueue.length === 0
        && !this.listening
        && epoch === this._speakEpoch
      ) {
        this._emit("state", { state: "idle" });
      }
    }
  };

  VoiceController.prototype._playUrl = function _playUrl(url, epoch) {
    const self = this;
    return new Promise(function (resolve, reject) {
      if (self.audioEl) {
        try {
          self.audioEl.pause();
          self.audioEl.src = "";
        } catch (_err) {
          /* ignore */
        }
        self.audioEl = null;
      }
      const audio = new Audio(url);
      self.audioEl = audio;
      let settled = false;

      function finishOk() {
        if (settled) return;
        settled = true;
        self._cancelPlay = null;
        self._stopPlaybackMeter();
        if (self.audioEl === audio) self.audioEl = null;
        resolve();
      }

      function finishErr(err) {
        if (settled) return;
        settled = true;
        self._cancelPlay = null;
        self.speaking = false;
        self._stopPlaybackMeter();
        if (self.audioEl === audio) {
          try {
            audio.pause();
          } catch (_pauseErr) {
            /* ignore */
          }
          self.audioEl = null;
        }
        reject(err instanceof Error ? err : new Error("playback failed"));
      }

      self._cancelPlay = finishOk;
      audio.onended = finishOk;
      audio.onerror = function () {
        finishErr(new Error("cannot play mp3"));
      };

      function markSpeaking() {
        if (settled || epoch !== self._speakEpoch) return;
        self.speaking = true;
        self.deaf = true;
        self._emit("state", { state: "speaking" });
        self._startPlaybackMeter();
      }

      function beginPlayback() {
        if (settled || epoch !== self._speakEpoch) {
          finishOk();
          return;
        }
        const playPromise = audio.play();
        if (playPromise && typeof playPromise.then === "function") {
          playPromise.then(markSpeaking).catch(function (err) {
            const message = err && err.message ? err.message : "playback blocked";
            finishErr(new Error(message));
          });
        } else {
          markSpeaking();
        }
      }

      self._prepareAnalyser(audio).then(beginPlayback, beginPlayback);
    });
  };

  VoiceController.prototype.stopSpeaking = function stopSpeaking(emitIdle) {
    this._speakEpoch += 1;
    if (this._speakAbort) {
      try {
        this._speakAbort.abort();
      } catch (_err) {
        /* ignore */
      }
      this._speakAbort = null;
    }
    const queued = this._speakQueue.splice(0);
    queued.forEach(function (job) {
      job.resolve();
    });
    const cancel = this._cancelPlay;
    this._cancelPlay = null;
    if (typeof cancel === "function") cancel();
    if (this.audioEl) {
      try {
        this.audioEl.pause();
        this.audioEl.src = "";
      } catch (_err) {
        /* ignore */
      }
      this.audioEl = null;
    }
    this._teardownAnalyser();
    this.speaking = false;
    this.deaf = false;
    if (emitIdle) this._emit("state", { state: "idle" });
  };

  global.GilvorVoice = {
    VoiceController: VoiceController,
    SILENCE_MS: SILENCE_MS,
  };
})(window);
