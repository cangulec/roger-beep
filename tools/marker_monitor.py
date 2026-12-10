"""Listen on the Line-In and print every marker tone and sound burst.

usage: python tools/marker_monitor.py [seconds]
"""
import os
import sys
import time

import numpy as np
import sounddevice as sd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from roger_beep import config  # noqa: E402
from roger_beep.audio import BLOCK_S, MarkerDetector, db, resolve_device  # noqa: E402

secs = float(sys.argv[1]) if len(sys.argv) > 1 else 60
cfg = config.load()
idx, name, api, chans, dsr = resolve_device(cfg["device_name"], cfg["host_api"])
sr = int(dsr)
blk = int(sr * BLOCK_S)
det = MarkerDetector(sr)
t0 = time.time()
loud = False
print(f"Listening on {name} for {secs:.0f}s", flush=True)
with sd.InputStream(device=idx, samplerate=sr, channels=min(2, chans), dtype="float32", blocksize=blk) as s:
    while time.time() - t0 < secs:
        x, _ = s.read(blk)
        x = x[:, 0]
        t = time.time() - t0
        m = det.detect(x)
        lvl = db(x)
        if m:
            print(f"{t:6.2f}s  MARKER {m:<8} level {lvl:.1f} dB", flush=True)
        if lvl > -70 and not loud:
            loud = True
            print(f"{t:6.2f}s  sound on  ({lvl:.1f} dB)", flush=True)
        elif lvl <= -70 and loud:
            loud = False
            print(f"{t:6.2f}s  sound off", flush=True)
print("done", flush=True)
