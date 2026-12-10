r"""Line-In calibration: measures noise floor with PTT button released vs held.

Run:  .venv\Scripts\python.exe tools\calibrate.py
Follow the on-screen prompts. Saves calibration.wav and prints per-channel levels.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import time
import wave

import numpy as np
import sounddevice as sd

SR = 48000
CHANNELS = 2
BLOCK = int(SR * 0.03)  # 30 ms frames
PHASES = [
    ("RELEASED", "Do NOT press the button. Stay quiet.", 4),
    ("HELD_SILENT", "HOLD the button, but stay SILENT.", 4),
    ("HELD_SPEAKING", "HOLD the button and TALK normally.", 5),
]


def find_device():
    global SR, BLOCK
    from roger_beep import config
    from roger_beep.audio import resolve_device
    cfg = config.load()
    idx, _, _, chans, sr = resolve_device(cfg["device_name"], cfg["host_api"])
    if chans < 2:
        sys.exit("This tool needs a stereo input")
    SR = int(sr)
    BLOCK = int(SR * 0.03)
    return idx


def dbfs(x):
    rms = np.sqrt(np.mean(np.square(x), axis=0))
    return 20 * np.log10(np.maximum(rms, 1e-10))


def record(dev, seconds):
    frames = []
    with sd.InputStream(device=dev, samplerate=SR, channels=CHANNELS, dtype="float32", blocksize=BLOCK) as s:
        end = time.time() + seconds
        while time.time() < end:
            data, _ = s.read(BLOCK)
            frames.append(data.copy())
            lvl = dbfs(data)
            bar = "#" * int(max(0, (max(lvl) + 90) / 2))
            print(f"\r  L {lvl[0]:6.1f} dB  R {lvl[1]:6.1f} dB  {bar:<45}", end="", flush=True)
    print()
    return np.concatenate(frames)


def main():
    dev = find_device()
    print(f"Device: [{dev}] {sd.query_devices(dev)['name']} @ {SR} Hz\n")
    results = {}
    all_audio = []
    for name, instruction, secs in PHASES:
        print(f"== {name}: {instruction}")
        for c in (3, 2, 1):
            print(f"   starting in {c}...", end="\r", flush=True)
            time.sleep(1)
        print("   RECORDING" + " " * 20)
        audio = record(dev, secs)
        trim = audio[int(SR * 0.5):]  # drop first 0.5s (reaction time)
        results[name] = trim
        all_audio.append(audio)
        print()

    print("=" * 60)
    print(f"{'phase':<15}{'L mean':>9}{'R mean':>9}{'L p10':>9}{'R p10':>9}{'L p90':>9}{'R p90':>9}")
    for name, a in results.items():
        n = len(a) // BLOCK
        blocks = a[: n * BLOCK].reshape(n, BLOCK, CHANNELS)
        per = np.array([dbfs(b) for b in blocks])
        m = dbfs(a)
        p10 = np.percentile(per, 10, axis=0)
        p90 = np.percentile(per, 90, axis=0)
        print(f"{name:<15}{m[0]:9.1f}{m[1]:9.1f}{p10[0]:9.1f}{p10[1]:9.1f}{p90[0]:9.1f}{p90[1]:9.1f}")

    full = np.concatenate(all_audio)
    pcm = (np.clip(full, -1, 1) * 32767).astype(np.int16)
    with wave.open("calibration.wav", "wb") as w:
        w.setnchannels(CHANNELS)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print("\nSaved calibration.wav")


if __name__ == "__main__":
    main()
