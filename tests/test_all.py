"""Hardware-free tests: tone detection, the recording gate, the mic script and its
installer. Run: .venv/Scripts/python.exe tests/test_all.py"""
import builtins
import contextlib
import io
import sys
import tempfile
import threading
import time
import types
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import build_mic_script  # noqa: E402
import mic  # noqa: E402
from roger_beep import config  # noqa: E402
from roger_beep.audio import BLOCK_S, AudioEngine  # noqa: E402
from roger_beep.markers import MARKERS  # noqa: E402

REAL_VERIFY = mic.verify
SR = 48000
BLK = int(SR * BLOCK_S)
rng = np.random.default_rng(1)


class Cfg(config.Config):
    def save(self):
        pass


def tone(name, db=-30):
    with wave.open(str(ROOT / "firmware" / "markers" / f"{MARKERS[name][0] + 1}.wav")) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), np.int16) / 32768
    return x * 10 ** (db / 20) / 0.7


def silence(secs):
    return rng.normal(0, 3e-5, int(SR * secs))


def voice(secs):
    t = np.arange(int(SR * secs)) / SR
    return 0.03 * sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 20))


def run_engine(parts, has_markers=True):
    cfg = Cfg(config.DEFAULTS, mic_has_markers=has_markers)
    segments, events = [], []
    eng = AudioEngine(cfg, segments.append, on_marker=events.append)
    eng.sr, eng._running = SR, True
    x = np.concatenate(parts).astype(np.float32)
    for i in range(0, len(x) - BLK, BLK):
        eng._q.put(x[i:i + BLK, None])
    th = threading.Thread(target=eng._run, daemon=True)
    th.start()
    while not eng._q.empty():
        time.sleep(0.01)
    time.sleep(0.1)
    eng._running = False
    th.join()
    return [len(s) / 16000 for s in segments], events


def test_pause_stays_one_message():
    segs, ev = run_engine([silence(1), voice(1), silence(3), voice(1), silence(.1), tone("release"), silence(1)])
    assert len(segs) == 1 and segs[0] > 4.9 and ev == [], (segs, ev)


def test_silence_timeout_without_script():
    segs, _ = run_engine([silence(1), voice(1), silence(2), voice(1), silence(1)], has_markers=False)
    assert len(segs) == 2, segs


def test_cancel():
    segs, ev = run_engine([silence(1), voice(1), tone("grey"), silence(.3), tone("release"), silence(1)])
    assert segs == [] and ev == ["cancel"], (segs, ev)


def test_squeeze_without_speech():
    segs, ev = run_engine([silence(1), tone("release"), silence(1)])
    assert segs == [] and ev == ["squeeze"], (segs, ev)


def test_rapid_buttons_never_record():
    for name in ("white", "orange", "grey"):
        segs, ev = run_engine([silence(.5)] + [p for _ in range(15) for p in (tone(name, -25), silence(.13))] + [silence(1)])
        assert segs == [] and ev == [name] * 15, (name, segs, ev)


# A stand-in with the same landmarks as TE's startup script (which we can't ship).
FAKE_TE = '''import ui, spl, fx
fx_pos = -1
sam_pos = 0
def examine_drive(mount):
    pass
fx.load_preset(fx_pos)
def python_callback(message):
    spl.trigger(-1,sam_pos,True)
'''


class FakeMic:
    def __init__(self):
        self.h, self.a, self.played, self.cb = 0.0, (0, 0, 17400), [], None
        ui = types.SimpleNamespace(handle=lambda: self.h, acc=lambda: self.a, callback=lambda f: setattr(self, "cb", f))
        spl = types.SimpleNamespace(trigger=lambda _, slot, on: on and self.played.append(slot))
        fx = types.SimpleNamespace(load_preset=lambda p: None)
        real = builtins.__import__
        fake = {"ui": ui, "spl": spl, "fx": fx}
        env = {"__builtins__": {**vars(builtins), "__import__": lambda n, *a, **k: fake.get(n) or real(n, *a, **k)}}
        exec(build_mic_script.build(FAKE_TE), env)

    def ticks(self, n):
        for _ in range(n):
            self.cb(3 << 16)

    def press(self, button, ticks):
        self.cb(1 << 16 | button)
        self.ticks(ticks)
        self.cb(2 << 16 | button)
        self.ticks(30)


def test_mic_script():
    slot = {k: v[0] for k, v in MARKERS.items()}
    m = FakeMic(); m.press(0, 5); assert m.played == [slot["grey"]], m.played
    m = FakeMic(); m.press(0, 60); assert m.played == [slot["grey"], slot["white"]], m.played
    m = FakeMic(); m.press(1, 5); m.press(2, 5); assert m.played == [slot["white"], slot["orange"]], m.played
    m = FakeMic(); m.h = 1.0; m.ticks(30); m.h = 0.0; m.ticks(30); assert m.played == [slot["release"]], m.played
    m = FakeMic(); m.h = 1.0; m.ticks(5)
    for i in range(8):
        m.a = (0, 0, 30000 if i % 2 else 5000); m.ticks(3)
    m.a = (0, 0, 17400); m.ticks(20); m.h = 0.0; m.ticks(30)
    assert m.played == [slot["grey"], slot["release"]], m.played


def test_unknown_firmware_is_refused():
    try:
        build_mic_script.build("print('something else')")
    except ValueError:
        return
    raise AssertionError("accepted an unfamiliar script")


def installer(tmp, answer="y", corrupt=None):
    """Point tools/mic.py at folders instead of a mic."""
    drive = tmp / "drive"
    drive.mkdir(exist_ok=True)
    mic.find_drive = lambda: drive
    mic.run = lambda code, timeout=30: FAKE_TE
    mic.verify = lambda name, data: name != corrupt and (drive / name).read_bytes() == data
    mic.BUILD, mic.ORIGINAL = tmp / "build", tmp / "backup" / "original"
    builtins.input = lambda *_: answer
    return drive


def call(fn):
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            fn()
            return None
        except SystemExit as e:
            return str(e)


def snapshot(d):
    return {f.name: f.read_bytes() for f in d.iterdir()}


def test_installer():
    for existing in ({}, {"1.wav": b"my sample", "config.json": b"{}", "other.wav": b"keep"}):
        with tempfile.TemporaryDirectory() as t:
            d = installer(Path(t))
            for n, b in existing.items():
                (d / n).write_bytes(b)
            assert call(mic.install) is None
            assert {"main.py", "fxmic.py", "1.wav", "4.wav"} <= set(snapshot(d)) and "config.json" not in snapshot(d)
            assert call(mic.install) is None, "updating an existing install"
            assert call(mic.remove) is None
            assert snapshot(d) == existing, "remove must restore the original files"
            assert call(mic.install) is None and call(mic.remove) is None and snapshot(d) == existing, "second round"


def test_installer_refuses_safely():
    with tempfile.TemporaryDirectory() as t:
        d = installer(Path(t), answer="n")
        assert call(mic.install) and snapshot(d) == {}, "declined"
        (d / "main.py").write_bytes(b"someone else's")
        installer(Path(t))
        assert call(mic.install) and snapshot(d) == {"main.py": b"someone else's"}, "foreign main.py"
        assert call(mic.remove) and snapshot(d) == {"main.py": b"someone else's"}
    for bad in ("fxmic.py", "3.wav", "main.py"):
        with tempfile.TemporaryDirectory() as t:
            d = installer(Path(t), corrupt=bad)
            assert call(mic.install) and "main.py" not in snapshot(d), f"bad {bad} must leave the mic bootable"


def test_mic_error_while_verifying_leaves_it_bootable():
    with tempfile.TemporaryDirectory() as t:
        d = installer(Path(t))

        def run(code, timeout=30):
            if "/rom/main.py" in code:
                return FAKE_TE
            if "/fat/fxmic.py" in code and not (d / "main.py").exists():
                return " ".join(map(str, mic.checksum((d / "fxmic.py").read_bytes())))
            sys.exit("cable pulled")

        mic.run, mic.verify = run, REAL_VERIFY
        assert call(mic.install) and "main.py" not in snapshot(d)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok  ", name)
