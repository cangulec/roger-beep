"""Write the four marker samples (1.wav .. 4.wav) into firmware/markers/."""
import os
import sys
import wave

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from roger_beep.markers import MARKERS, SAMPLE_RATE, TONE_S  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "..", "firmware", "markers")
os.makedirs(OUT, exist_ok=True)

t = np.arange(int(SAMPLE_RATE * TONE_S)) / SAMPLE_RATE
fade = int(SAMPLE_RATE * 0.005)
env = np.ones_like(t)
env[:fade] = np.linspace(0, 1, fade)
env[-fade:] = np.linspace(1, 0, fade)

for name, (slot, (f1, f2)) in MARKERS.items():
    x = 0.35 * (np.sin(2 * np.pi * f1 * t) + np.sin(2 * np.pi * f2 * t)) * env
    path = os.path.join(OUT, f"{slot + 1}.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes((x * 32767).astype(np.int16).tobytes())
    print(f"{path}: {name} {f1:.0f}+{f2:.0f} Hz, {os.path.getsize(path)} bytes")
