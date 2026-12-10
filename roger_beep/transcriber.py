"""faster-whisper wrapper running on its own thread."""
import glob
import logging
import os
import queue
import re
import site
import sys
import threading
import time

import numpy as np

log = logging.getLogger(__name__)


def _add_cuda_dll_dirs():
    """pip's nvidia-* wheels put DLLs in site-packages/nvidia/*/bin; expose them."""
    roots = set(site.getsitepackages()) | {os.path.join(sys.prefix, "Lib", "site-packages")}
    for root in roots:
        for d in glob.glob(os.path.join(root, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(d)
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


_add_cuda_dll_dirs()


_WARM = object()


def _norm(s):
    return re.sub(r"[^a-z0-9' ]", "", s.lower()).strip()


class Transcriber:
    """on_text(text: str)   called on the worker thread after each segment.
    on_status(str)          'loading' | 'ready' | 'busy' | 'error:<msg>'
    """

    def __init__(self, cfg, on_text, on_status=None):
        self.cfg = cfg
        self.on_text = on_text
        self.on_status = on_status or (lambda s: None)
        self.model = None
        self.device_used = None
        self._q = queue.Queue()
        self._busy = False
        self._warming = False
        self._reload = threading.Event()
        self._thread = threading.Thread(target=self._run, name="whisper", daemon=True)
        self._thread.start()

    @property
    def pending(self):
        return self._q.qsize() + (1 if self._busy else 0)

    def submit(self, audio: np.ndarray):
        self._q.put(audio)

    def prewarm(self):
        """Wake the GPU from its idle power state while the user is still
        talking (an idle GPU roughly doubles transcription time)."""
        if self.model is not None and not self._busy and not self._warming and self._q.empty():
            self._warming = True
            self._q.put(_WARM)

    def reload(self):
        self._reload.set()
        self._q.put(None)  # wake worker

    # ---------------------------------------------------------------------
    def _load(self):
        from faster_whisper import WhisperModel

        self.on_status("loading")
        self.model = None
        name = self.cfg["model"]
        attempts = []
        if self.cfg["compute_device"] == "cuda":
            attempts.append(("cuda", "float16"))
        attempts.append(("cpu", "int8"))
        for device, ctype in attempts:
            try:
                t = time.time()
                try:  # use the local cache; only hit the network on first download
                    m = WhisperModel(name, device=device, compute_type=ctype, local_files_only=True)
                except Exception:
                    log.info("Model %s not cached; downloading", name)
                    m = WhisperModel(name, device=device, compute_type=ctype)
                # warm-up (also verifies CUDA libs actually load)
                list(m.transcribe(np.zeros(16000, np.float32), language=self.cfg["language"] or None, beam_size=1)[0])
                self.model, self.device_used = m, f"{device}/{ctype}"
                log.info("Model %s loaded on %s in %.1fs", name, self.device_used, time.time() - t)
                self.on_status("ready")
                return
            except Exception as e:
                log.exception("Model load failed on %s", device)
                err = str(e)
        self.on_status(f"error:{err}")

    def _transcribe(self, audio):
        t = time.time()
        segments, _ = self.model.transcribe(
            audio,
            language=self.cfg["language"] or None,
            beam_size=self.cfg["beam_size"],
            condition_on_previous_text=False,
            without_timestamps=True,
            vad_filter=False,
        )
        parts = []
        for s in segments:
            if s.no_speech_prob > 0.6 and s.avg_logprob < -0.7:
                continue
            if s.avg_logprob < -1.2:
                continue
            parts.append(s.text)
        text = " ".join(" ".join(parts).split())  # single line, collapsed spaces
        log.info("Transcribed %.2fs audio in %.2fs: %s", len(audio) / 16000, time.time() - t,
                 repr(text) if self.cfg["log_transcripts"] else f"{len(text)} chars")
        if _norm(text) in {_norm(b) for b in self.cfg["blocklist"]}:
            log.info("Dropped (blocklist)")
            return ""
        return text

    def _run(self):
        self._load()
        while True:
            audio = self._q.get()
            if self._reload.is_set():
                self._reload.clear()
                self._load()
                continue
            if audio is None or self.model is None:
                continue
            if audio is _WARM:
                try:
                    list(self.model.transcribe(np.zeros(8000, np.float32), language=self.cfg["language"] or None,
                                               beam_size=1, without_timestamps=True)[0])
                except Exception:
                    log.exception("prewarm")
                finally:
                    self._warming = False
                continue
            self._busy = True
            self.on_status("busy")
            try:
                text = self._transcribe(audio)
                if text:
                    self.on_text(text)
            except Exception as e:
                log.exception("transcribe")
            finally:
                self._busy = False
                self.on_status("ready")
