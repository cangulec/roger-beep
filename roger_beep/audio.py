"""Audio capture + level gate.

The EP-2350 sends nothing unless the button is held AND there is sound, so a
simple level gate is enough: start when the level crosses the threshold, stop
after `silence_timeout_s` below it.
"""
import logging
import queue
import threading
import time
from collections import deque

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

BLOCK_S = 0.03
TARGET_SR = 16000


def list_input_devices():
    """[(index, name, hostapi_name, channels, default_sr)]"""
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            out.append((i, d["name"], sd.query_hostapis(d["hostapi"])["name"],
                        d["max_input_channels"], d["default_samplerate"]))
    return out


def resolve_device(name, host_api):
    devs = list_input_devices()
    if not name:
        for d in devs:
            if "line in" in d[1].lower() and d[2] == host_api:
                return d
        for d in devs:
            if d[0] == sd.default.device[0]:
                return d
        raise RuntimeError("No input device found")
    for d in devs:
        if d[1] == name and d[2] == host_api:
            return d
    for d in devs:  # same name, any API
        if d[1] == name:
            return d
    for d in devs:  # partial match
        if name.lower() in d[1].lower():
            return d
    raise RuntimeError(f"Input device not found: {name} [{host_api}]")


def db(x):
    return 20.0 * np.log10(max(float(np.sqrt(np.mean(x * x))), 1e-10))


def db_voice(x, sr, cutoff=7500.0):
    """Level of the voice band only (below `cutoff`). The marker tones sit
    above 9 kHz, so they can never open the gate."""
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / sr)
    p = np.abs(X[f < cutoff]) ** 2
    p[1:] *= 2
    return 10.0 * np.log10(p.sum() / len(x) ** 2 + 1e-20)


def to_whisper(x, sr):
    """Low-pass, resample to 16 kHz, normalise. Returns float32 mono."""
    x = x.astype(np.float32)
    if sr != TARGET_SR:
        n = 101
        fc = 7600.0 / sr
        t = np.arange(n) - (n - 1) / 2
        h = np.sinc(2 * fc * t) * np.hamming(n)
        h /= h.sum()
        x = np.convolve(x, h, mode="same")
        if sr % TARGET_SR == 0:
            x = x[:: sr // TARGET_SR]
        else:
            n_out = int(len(x) * TARGET_SR / sr)
            x = np.interp(np.linspace(0, len(x) - 1, n_out), np.arange(len(x)), x)
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    if peak > 0:
        x = x * min(0.9 / peak, 31.6)  # up to +30 dB
    return x.astype(np.float32)


class MarkerDetector:
    """Goertzel-style detector for the mic's marker tone pairs (see markers.py).
    A pair counts when both its tones stand well above the other marker bins
    (broadband sounds like 's' raise all bins together and are rejected)."""

    MIN_DB = -72.0     # absolute floor for each tone
    MARGIN_DB = 15.0   # each tone above the median of the other bins
    DEBOUNCE_S = 0.13   # > one tone (90 ms + a block); mic spaces markers 150 ms
    PURITY = 0.5       # share of 8-16 kHz energy that must sit in the pair

    def __init__(self, sr):
        from .markers import MARKERS
        self.sr = sr
        self.names = list(MARKERS)
        self.freqs = np.array([f for n in self.names for f in MARKERS[n][1]])
        self._n = 0
        self._last = {n: -1e9 for n in self.names}
        self._t = 0.0

    def _build(self, n):
        t = np.arange(n) / self.sr
        w = np.hanning(n)
        self._C = np.cos(2 * np.pi * self.freqs[:, None] * t) * w
        self._S = np.sin(2 * np.pi * self.freqs[:, None] * t) * w
        self._norm = (w.sum() / 2) ** 2
        self._n = n

    def detect(self, x):
        """Returns a marker name or None. Call once per block, in order."""
        n = len(x)
        if n != self._n:
            self._build(n)
        self._t += n / self.sr
        p = (self._C @ x) ** 2 + (self._S @ x) ** 2
        db_ = 10 * np.log10(p / self._norm + 1e-20)
        best, best_score = None, 0.0
        for i, name in enumerate(self.names):
            a, b = db_[2 * i], db_[2 * i + 1]
            others = np.delete(db_, [2 * i, 2 * i + 1])
            score = min(a, b) - np.median(others)
            if min(a, b) > self.MIN_DB and score > self.MARGIN_DB and score > best_score:
                best, best_score = name, score
        if best is None or self._t - self._last[best] < self.DEBOUNCE_S:
            return None
        # A real marker concentrates the 8-16 kHz energy in its two tones;
        # clicks and sibilants spread it out (measured: click 0.09, tone ~0.9).
        spec = np.abs(np.fft.rfft(x * np.hanning(n))) ** 2
        f = np.fft.rfftfreq(n, 1 / self.sr)
        band = spec[(f > 8000) & (f < 16000)].sum() + 1e-20
        i = self.names.index(best)
        f1, f2 = self.freqs[2 * i], self.freqs[2 * i + 1]
        pair = spec[(np.abs(f - f1) < 70) | (np.abs(f - f2) < 70)].sum()
        if pair / band < self.PURITY:
            return None
        self._last[best] = self._t
        log.info("Marker: %s (%.0f dB above others)", best, best_score)
        return best


class AudioEngine:
    """Callbacks are invoked from the engine thread:
    on_state(str)            'idle' | 'recording'
    on_segment(np.ndarray)   16 kHz float32 audio
    on_level(float)          dB per block
    """

    def __init__(self, cfg, on_segment, on_state=None, on_level=None, on_marker=None):
        self.cfg = cfg
        self.on_segment = on_segment
        self.on_state = on_state or (lambda s: None)
        self.on_level = on_level or (lambda v: None)
        self.on_marker = on_marker or (lambda m: None)
        self.recording = False
        # Once the mic's tones have been heard, recordings end on the release
        # marker. Remembered in config so it holds from the first clip.
        self.markers_seen = bool(cfg.get("mic_has_markers", False))
        self._q = queue.Queue()
        self._stream = None
        self._thread = None
        self._running = False
        self.sr = 48000
        self.device_label = ""

    # -- lifecycle ---------------------------------------------------------
    def start(self):
        if self._running:
            return
        idx, name, api, chans, dsr = resolve_device(self.cfg["device_name"], self.cfg["host_api"])
        self.sr = int(dsr)
        self.channels = min(2, chans)
        self.device_label = f"{name} [{api}]"
        self._stream = sd.InputStream(
            device=idx, samplerate=self.sr, channels=self.channels, dtype="float32",
            blocksize=int(self.sr * BLOCK_S), callback=self._callback)
        self._running = True
        self._thread = threading.Thread(target=self._run, name="audio", daemon=True)
        self._thread.start()
        self._stream.start()
        log.info("Audio started: %s @ %d Hz", self.device_label, self.sr)

    def stop(self):
        self._running = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                log.exception("stream close")
            self._stream = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        if self.recording:
            self.recording = False
            self.on_state("idle")
        log.info("Audio stopped")

    @property
    def running(self):
        return self._running

    def _callback(self, indata, frames, t, status):
        if status:
            log.debug("stream status: %s", status)
        self._q.put(indata.copy())

    # -- gate --------------------------------------------------------------
    def _mono(self, block):
        if block.ndim == 1 or block.shape[1] == 1:
            return block.reshape(-1)
        ch = self.cfg.get("channel", "left")
        if ch == "right":
            return block[:, 1]
        if ch == "mix":
            return block.mean(axis=1)
        return block[:, 0]

    def _run(self):
        preroll = deque()
        frames = []
        loud_ms = 0.0
        last_loud_idx = 0
        silence_s = 0.0
        block_ms = BLOCK_S * 1000
        detector = MarkerDetector(self.sr) if self.cfg.get("markers_enabled", True) else None
        suppress = 0  # blocks after a marker that must not open the gate
        last_cancel = 0.0

        def finish(emit=True):
            nonlocal frames
            self.recording = False
            self.on_state("idle")
            if emit and loud_ms >= self.cfg["min_sound_ms"]:
                keep = frames[: last_loud_idx + int(0.15 / BLOCK_S)]  # 150 ms tail
                audio = np.concatenate(keep)
                log.info("Segment: %.2fs (sound %.0f ms)", len(audio) / self.sr, loud_ms)
                try:
                    self.on_segment(to_whisper(audio, self.sr))
                except Exception:
                    log.exception("on_segment")
            elif emit:
                log.debug("Discarded blip (%.0f ms)", loud_ms)
            frames = []

        while self._running:
            try:
                block = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            mono = self._mono(block)
            level = db_voice(mono, self.sr)
            self.on_level(level)

            mk = detector.detect(mono) if detector is not None else None
            if mk:
                if not self.markers_seen:
                    self.markers_seen = True
                    self.cfg["mic_has_markers"] = True
                    self.cfg.save()
                    log.info("Mic marker tones detected: release-to-paste enabled")
                suppress = 5
                if mk == "release":
                    if self.recording and loud_ms >= self.cfg["min_sound_ms"]:
                        finish()
                    elif self.recording:
                        finish(emit=False)  # only handle noise: treat as a quick squeeze
                        self.on_marker("squeeze")
                    elif time.time() - last_cancel > 1.5:
                        # Released with no speech: a quick squeeze.
                        self.on_marker("squeeze")
                elif mk == "grey" and self.recording:
                    log.info("Recording canceled (grey/shake)")
                    last_cancel = time.time()
                    finish(emit=False)
                    self.on_marker("cancel")
                else:
                    if self.recording and len(frames) * BLOCK_S < 0.6:
                        log.info("Dropped recording opened by a button tone")
                        finish(emit=False)
                    self.on_marker(mk)
                continue
            if suppress:
                suppress -= 1
                if not self.recording:
                    continue
            loud = level > self.cfg["threshold_db"]

            if not self.recording:
                preroll.append(mono)
                while len(preroll) * block_ms > self.cfg["preroll_ms"] + block_ms:
                    preroll.popleft()
                if loud:
                    self.recording = True
                    frames = list(preroll)
                    preroll.clear()
                    loud_ms = block_ms
                    last_loud_idx = len(frames)
                    silence_s = 0.0
                    self.on_state("recording")
                continue

            frames.append(mono)
            if loud:
                loud_ms += block_ms
                last_loud_idx = len(frames)
                silence_s = 0.0
            else:
                silence_s += BLOCK_S

            too_long = len(frames) * BLOCK_S >= self.cfg["max_segment_s"]
            timeout = (self.cfg["marker_backup_timeout_s"] if self.markers_seen
                       else self.cfg["silence_timeout_s"])
            if silence_s >= timeout or too_long:
                if self.markers_seen and not too_long and loud_ms >= 1000:
                    # No release tone arrived: the mic script may be gone.
                    log.warning("No release marker; falling back to silence timeout")
                    self.markers_seen = False
                    self.cfg["mic_has_markers"] = False
                    self.cfg.save()
                finish()
