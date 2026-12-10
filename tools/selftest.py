"""Offline self-test: runs calibration.wav through the gate + whisper (no pasting).

Record calibration.wav first with tools/calibrate.py.
Usage: .venv/Scripts/python.exe tools/selftest.py [file.wav]
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import time
import wave

import numpy as np

from roger_beep import config
from roger_beep.audio import AudioEngine, BLOCK_S

path = sys.argv[1] if len(sys.argv) > 1 else "calibration.wav"
cfg = config.load()

with wave.open(path) as w:
    sr, ch = w.getframerate(), w.getnchannels()
    a = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, ch).astype(np.float32) / 32768

segments = []
eng = AudioEngine(cfg, segments.append, lambda s: print("  state:", s))
eng.sr, eng._running = sr, True
blk = int(sr * BLOCK_S)
for i in range(0, len(a) - blk, blk):
    eng._q.put(a[i:i + blk])
# feed trailing silence so the last segment closes
for _ in range(int(3 / BLOCK_S)):
    eng._q.put(np.zeros((blk, ch), np.float32))
import threading
t = threading.Thread(target=eng._run, daemon=True)
t.start()
while not eng._q.empty():
    time.sleep(0.05)
time.sleep(0.2)
eng._running = False
print(f"Gate produced {len(segments)} segment(s): {[round(len(s)/16000, 2) for s in segments]}s")

from roger_beep.transcriber import Transcriber

done = threading.Event()
status = {}
tr = Transcriber(cfg, lambda txt: print("  TEXT:", repr(txt)), lambda s: status.update(s=s))
while status.get("s") in (None, "loading"):
    time.sleep(0.2)
print("Model status:", status["s"], "on", tr.device_used)
for s in segments:
    tr.submit(s)
time.sleep(0.5)
while tr.pending:
    time.sleep(0.1)
