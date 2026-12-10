"""Configuration: JSON file next to the app, with defaults for anything missing."""
import json
import logging
import shutil
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
LOG_DIR = ROOT / "logs"

MODELS = [
    "distil-large-v3",
    "large-v3-turbo",
    "large-v3",
    "medium.en",
    "small.en",
    "base.en",
    "tiny.en",
]

DEFAULTS = {
    # Audio input
    "device_name": "",            # empty = first Line In, else the Windows default input
    "host_api": "Windows WASAPI",
    "channel": "left",            # left | right | mix
    # Detection (sensitivity)
    "threshold_db": -70.0,        # level that counts as "sound"
    "min_sound_ms": 250,          # ignore blips shorter than this (button clicks)
    "silence_timeout_s": 0.4,     # stop after this much silence
    "preroll_ms": 200,            # audio kept from before the trigger
    "max_segment_s": 120,
    # Mic marker tones (needs the mic script, see firmware/)
    "markers_enabled": True,
    "mic_has_markers": False,         # set automatically when the mic's tones are heard
    "marker_backup_timeout_s": 8.0,  # silence timeout once release markers are heard
    "double_tap_s": 0.45,             # grey double tap
    "nav_double_tap_s": 0.2,          # white/orange double tap in tmux (mic spaces tones >= 0.15 s)
    # Window titles matching this are tmux-over-ssh tabs (white/orange = Alt+arrows);
    # anything else is a local tab (white/orange = Ctrl+Shift+Tab / Ctrl+Tab).
    "tmux_title_regex": r"^[^\s@]+@[^\s:]+|tmux",
    # Transcription
    "model": "distil-large-v3",
    "compute_device": "cuda",     # cuda | cpu
    "beam_size": 5,
    "language": "en",             # Whisper code; empty = detect. Non-English needs a large-v3 model
    # Behaviour
    "listening": False,           # off until you have checked Test mode
    "log_transcripts": False,     # write dictated text and window titles to the log
    "auto_submit": False,
    "submit_delay_s": 1.0,        # wait this long after the last chunk before Enter
    "terminal_only": True,
    "allowed_apps": [
        "WindowsTerminal.exe",
        "OpenConsole.exe",
        "conhost.exe",
        "powershell.exe",
        "pwsh.exe",
        "cmd.exe",
    ],
    "blocklist": [
        "you",
        "thank you",
        "thanks for watching",
        "thank you for watching",
        "thank you for watching!",
        "subtitles by the amara.org community",
        "bye",
    ],
}

_lock = threading.Lock()


class Config(dict):
    def save(self):
        with _lock:
            CONFIG_PATH.write_text(json.dumps(self, indent=2), encoding="utf-8")


def load() -> Config:
    cfg = Config(DEFAULTS)
    cfg.first_run = not CONFIG_PATH.exists()
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception:
            logging.exception("config.json unreadable, using defaults")
    else:
        if not shutil.which("nvidia-smi"):  # no NVIDIA GPU: pick a model a CPU can keep up with
            cfg.update(compute_device="cpu", model="small.en")
        cfg.save()
    return cfg
