"""Tray app wiring: audio gate -> whisper -> paste."""
import ctypes
import logging
import os

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
import queue
import re
import sys
import threading
import time
import tkinter as tk
import winreg
from logging.handlers import RotatingFileHandler

from PIL import Image, ImageDraw
import pystray

from . import config, paster
from .audio import AudioEngine
from .transcriber import Transcriber
from .ui import SettingsWindow, TestWindow, Toast

log = logging.getLogger("roger_beep")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "RogerBeep"

COLORS = {
    "off": (90, 90, 90),
    "loading": (70, 120, 200),
    "listening": (40, 170, 70),
    "recording": (220, 40, 40),
    "transcribing": (230, 150, 20),
    "test": (150, 80, 200),
    "error": (0, 0, 0),
}


def make_icon(color, slash=False):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=color + (255,))
    d.rounded_rectangle((24, 12, 40, 38), radius=8, fill="white")
    d.arc((17, 22, 47, 46), start=0, end=180, fill="white", width=3)
    d.line((32, 46, 32, 52), fill="white", width=3)
    d.line((24, 52, 40, 52), fill="white", width=3)
    if slash:
        d.line((14, 14, 50, 50), fill="white", width=5)
    return img


def setup_logging():
    config.LOG_DIR.mkdir(exist_ok=True)
    h = RotatingFileHandler(config.LOG_DIR / "app.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)
    if sys.stderr is not None:
        root.addHandler(logging.StreamHandler())


def startup_command():
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    main = config.ROOT / "roger_beep_tray.pyw"
    return f'"{pyw}" "{main}"'


def startup_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def set_startup(enabled):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass


class App:
    def __init__(self):
        self.cfg = config.load()
        self.root = tk.Tk()
        self.root.withdraw()
        self.toast = Toast(self.root)
        self._grey_timer = None
        self._ui_q = queue.Queue()
        self.level = -90.0
        self.model_status = "loading"
        self.audio_error = None
        self.test_window = None
        self.settings_window = None
        self.last_text = ""
        self._submit_timer = None
        self._submit_hwnd = None
        self._unpasted = []
        self._unpasted_at = 0.0
        self._last_paste = None      # (text, hwnd) of the most recent paste, for "clear"
        self._last_grey = 0.0
        self._last_nav = (None, 0.0)   # (button, time) of the last tmux window move

        self.engine = AudioEngine(self.cfg, self.on_segment, self.on_audio_state, self.on_level,
                                  self.on_marker)
        self.transcriber = Transcriber(self.cfg, self.on_text, self.on_model_status)

        self.icon = pystray.Icon(APP_NAME, make_icon(COLORS["loading"]), "Roger Beep", menu=self._menu())

    # -- menu --------------------------------------------------------------
    def _menu(self):
        M = pystray.MenuItem
        return pystray.Menu(
            M("Listening", self.toggle_listening, checked=lambda i: self.cfg["listening"], default=True),
            M("Auto-submit (Enter)", self.toggle_autosubmit, checked=lambda i: self.cfg["auto_submit"]),
            M("Paste only into terminals", self.toggle_terminal_only, checked=lambda i: self.cfg["terminal_only"]),
            pystray.Menu.SEPARATOR,
            M("Test mode…", lambda i, it: self.ui(self.open_test)),
            M("Settings…", lambda i, it: self.ui(self.open_settings)),
            M("Start with Windows", self.toggle_startup, checked=lambda i: startup_enabled()),
            M("Open log", lambda i, it: os.startfile(config.LOG_DIR / "app.log")),
            pystray.Menu.SEPARATOR,
            M("Quit", lambda i, it: self.ui(self.quit)),
        )

    def toggle_listening(self, *_):
        self.cfg["listening"] = not self.cfg["listening"]
        self.cfg.save()
        self.ui(self.sync_audio)

    def toggle_autosubmit(self, *_):
        self.cfg["auto_submit"] = not self.cfg["auto_submit"]
        self.cfg.save()
        self._cancel_submit()
        on = self.cfg["auto_submit"]
        log.info("Auto-submit %s", "on" if on else "off")
        self.ui(self.toast.show, "Auto-submit: ON  (sends on release)" if on else "Auto-submit: OFF  (paste only)",
                "#2a7a3a" if on else "#555555")
        self.refresh_icon()

    def toggle_terminal_only(self, *_):
        self.cfg["terminal_only"] = not self.cfg["terminal_only"]
        self.cfg.save()

    def toggle_startup(self, *_):
        set_startup(not startup_enabled())

    # -- thread hop to Tk --------------------------------------------------
    def ui(self, fn, *args):
        self._ui_q.put((fn, args))

    def _pump(self):
        try:
            while True:
                fn, args = self._ui_q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    log.exception("ui task")
        except queue.Empty:
            pass
        self.root.after(40, self._pump)

    # -- state -------------------------------------------------------------
    def listening_active(self):
        return self.cfg["listening"] or self.test_window is not None

    def sync_audio(self):
        want = self.listening_active()
        if want and not self.engine.running:
            try:
                self.engine.start()
                self.audio_error = None
            except Exception as e:
                log.exception("audio start")
                self.audio_error = str(e)
                self.icon.notify(f"Could not open microphone: {e}", "Roger Beep")
        elif not want and self.engine.running:
            self.engine.stop()
            self.level = -90.0
        self.refresh_icon()

    def status_text(self):
        if self.audio_error:
            return "ERROR (audio): " + self.audio_error
        if self.model_status.startswith("error"):
            return "ERROR (model): " + self.model_status[6:]
        if self.model_status == "loading":
            return "LOADING model " + self.cfg["model"]
        if not self.engine.running:
            return "OFF"
        if self.engine.recording:
            return "RECORDING"
        if self.model_status == "busy":
            return "TRANSCRIBING"
        return "LISTENING"

    def refresh_icon(self):
        st = self.status_text().split()[0]
        key = {"RECORDING": "recording", "TRANSCRIBING": "transcribing", "LOADING": "loading",
               "LISTENING": "listening", "OFF": "off", "ERROR": "error"}[st]
        if key == "listening" and self.test_window is not None:
            key = "test"
        self.icon.icon = make_icon(COLORS[key], slash=(key == "off"))
        tip = f"Roger Beep – {self.status_text()}" + (" · auto-submit" if self.cfg["auto_submit"] else "")
        if self.last_text:
            tip += f"\nLast: {self.last_text}"
        self.icon.title = tip[:127]

    # -- callbacks (worker threads) ----------------------------------------
    def on_level(self, v):
        self.level = v

    def on_audio_state(self, s):
        if s == "recording":
            self._cancel_submit()
            threading.Thread(target=self._keep_gpu_warm, daemon=True).start()
        self.refresh_icon()

    def _keep_gpu_warm(self):
        """The GPU drops to a low clock within a few seconds of idle, which
        doubles transcription time. Nudge it while the user is talking."""
        while self.engine.recording:
            self.transcriber.prewarm()
            time.sleep(1.0)

    GREY_CODE_S = 0.25  # long grey press = grey then white within this window

    def on_marker(self, name):
        """Mic button / gesture markers (engine thread)."""
        if self.test_window is not None:
            self.ui(lambda: self.test_window and self.test_window.add_text(f"[button: {name}]"))
            return
        if name == "cancel":
            self.ui(self.toast.show, "Recording canceled", "#a33a3a", 1200)
            return
        # Grey is held back briefly: a white right after it means "long press".
        if name == "grey":
            if self._grey_timer is not None:  # second grey while waiting: double tap
                self._grey_timer.cancel()
                self._grey_timer = None
                self._grey_action()
            self._grey_timer = threading.Timer(self.GREY_CODE_S, self._grey_fire)
            self._grey_timer.daemon = True
            self._grey_timer.start()
            return
        if name == "white" and self._grey_timer is not None:
            self._grey_timer.cancel()
            self._grey_timer = None
            log.info("Grey long press")
            self.toggle_autosubmit()
            return
        if name == "squeeze":
            if self.cfg["listening"]:
                log.info("Quick squeeze: %s", paster.focus_terminal(self.cfg))
            return
        self._button_action(name)

    def _grey_fire(self):
        self._grey_timer = None
        self._grey_action()

    def _grey_action(self):
        self._button_action("grey")

    def _button_action(self, name):
        if not self.cfg["listening"]:
            return
        hwnd, exe = paster.foreground()
        if not paster.is_allowed(exe, self.cfg):
            log.info("Button %s ignored: focus is %s", name, exe or "?")
            return
        if name in ("white", "orange"):
            direction = "left" if name == "orange" else "right"
            title = paster.window_title(hwnd)
            now = time.time()
            last_name, last_t = self._last_nav
            if re.search(self.cfg["tmux_title_regex"], title):
                if last_name == name and now - last_t <= self.cfg["nav_double_tap_s"]:
                    # Double tap in tmux: undo the first tap's window move,
                    # then leave this tab for the previous/next terminal tab.
                    paster.alt_arrow("right" if direction == "left" else "left")
                    time.sleep(0.03)
                    paster.ctrl_tab(direction)
                    self._last_nav = (None, 0.0)
                    log.info("Button %s double tap -> leave tmux, terminal tab %s", name, direction)
                    return
                paster.alt_arrow(direction)          # tmux window (ssh tab)
                self._last_nav = (name, now)
                where = "tmux"
            else:
                paster.ctrl_tab(direction)           # Windows Terminal tab (local tab)
                self._last_nav = (None, 0.0)
                where = "terminal tab"
            log.info("Button %s -> %s %s%s", name, where, direction,
                     f" (title {title!r})" if self.cfg["log_transcripts"] else "")
            return
        elif name == "grey":
            self._cancel_submit()
            now = time.time()
            if now - self._last_grey <= self.cfg["double_tap_s"]:
                self._last_grey = 0.0
                if self._last_paste and self._last_paste[1] == hwnd:
                    n = len(self._last_paste[0])
                    paster.backspaces(n)
                    log.info("Cleared last paste (%d chars)", n)
                    self._last_paste = None
            else:
                self._last_grey = now
                paster.press_escape()
        log.info("Button %s -> action", name)

    def on_model_status(self, s):
        self.model_status = s
        if s.startswith("error"):
            self.icon.notify(f"Model failed to load: {s[6:]}", "Roger Beep")
        self.refresh_icon()

    def on_segment(self, audio):
        self.transcriber.submit(audio)

    def on_text(self, text):
        self.last_text = text
        if self.test_window is not None:
            self.ui(lambda: self.test_window and self.test_window.add_text(text))
            self.refresh_icon()
            return
        if not self.cfg["listening"]:
            return
        hwnd, exe = paster.foreground()
        if not paster.is_allowed(exe, self.cfg):
            # Accumulate unpasted chunks (within 60 s) so nothing is overwritten.
            now = time.time()
            if now - self._unpasted_at > 60:
                self._unpasted = []
            self._unpasted.append(text)
            self._unpasted_at = now
            joined = " ".join(self._unpasted)
            paster.copy(joined)
            log.info("Not pasting into %s; clipboard now holds %d chunk(s)", exe or "?", len(self._unpasted))
            self.icon.notify(f"Not a terminal ({exe or 'unknown'}) — copied to clipboard:\n{joined[-200:]}", "Roger Beep")
            self.refresh_icon()
            return
        self._unpasted = []
        pasted, hwnd, exe = paster.paste(text + " ", self.cfg)
        if pasted:
            self._last_paste = (text + " ", hwnd)
        if pasted and self.cfg["auto_submit"]:
            self._schedule_submit(hwnd)
        self.refresh_icon()

    # -- auto-submit -------------------------------------------------------
    def _schedule_submit(self, hwnd):
        self._cancel_submit()
        self._submit_hwnd = hwnd
        # With release markers we know the message is complete: send right away.
        delay = 0.15 if self.engine.markers_seen else self.cfg["submit_delay_s"]
        self._submit_timer = threading.Timer(delay, self._submit_fire)
        self._submit_timer.daemon = True
        self._submit_timer.start()

    def _cancel_submit(self):
        if self._submit_timer is not None:
            self._submit_timer.cancel()
            self._submit_timer = None

    def _submit_fire(self):
        if self.engine.recording or self.transcriber.pending:
            return  # more speech coming; the next paste reschedules
        hwnd, _ = paster.foreground()
        if hwnd != self._submit_hwnd:
            log.info("Auto-submit skipped: focus changed")
            return
        paster.press_enter()
        self._last_paste = None  # submitted: nothing left to clear
        log.info("Auto-submitted")

    # -- windows -----------------------------------------------------------
    def open_test(self):
        if self.test_window is None:
            self.test_window = TestWindow(self)
            self.sync_audio()
        self.test_window.top.lift()

    def open_settings(self):
        if self.settings_window is None:
            self.settings_window = SettingsWindow(self)
        self.settings_window.top.lift()

    def apply_settings(self, new):
        restart_audio = any(k in new and new[k] != self.cfg.get(k) for k in ("device_name", "host_api"))
        reload_model = any(new.get(k) != self.cfg.get(k) for k in ("model", "compute_device"))
        self.cfg.update(new)
        self.cfg.save()
        if restart_audio and self.engine.running:
            self.engine.stop()
        self.sync_audio()
        if reload_model:
            self.transcriber.reload()

    # -- run ---------------------------------------------------------------
    def quit(self):
        self._cancel_submit()
        self.engine.stop()
        self.icon.stop()
        self.root.quit()

    def run(self):
        self.icon.run_detached()
        self.root.after(40, self._pump)
        self.ui(self.sync_audio)
        if self.cfg.first_run:
            self.ui(self.open_test)
        self.root.mainloop()


def single_instance():
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, "Local\\RogerBeepMutex")
    return kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def main():
    setup_logging()
    if not single_instance():
        log.info("Already running; exiting")
        return
    log.info("Starting Roger Beep")
    try:
        App().run()
    except Exception:
        log.exception("fatal")
        raise
