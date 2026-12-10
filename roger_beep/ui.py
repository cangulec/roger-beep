"""Tk windows: Test mode (level meter + live transcripts) and Settings."""
import tkinter as tk
from tkinter import ttk

from . import audio
from .config import MODELS

DB_MIN, DB_MAX = -90.0, 0.0


class Toast:
    """Small banner at the bottom of the screen that never takes focus.
    Shown/hidden with Win32 calls (SWP_NOACTIVATE) so typing is never interrupted."""

    def __init__(self, root):
        import ctypes
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        # Declare types: on 64-bit, untyped HWND args (e.g. HWND_TOPMOST = -1) get mangled.
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wintypes.UINT]
        u.SetWindowPos.restype = wintypes.BOOL
        u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongW.restype = ctypes.c_long
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        self.u = u
        self.root = root
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.93)
        self.win.geometry("+-3000+-3000")
        self.lbl = tk.Label(self.win, font=("Segoe UI", 15, "bold"), fg="white", padx=26, pady=12)
        self.lbl.pack()
        self.win.update()
        self.hwnd = int(self.win.wm_frame(), 16)
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x00000080
        self.u.SetWindowLongW(self.hwnd, GWL_EXSTYLE,
                              self.u.GetWindowLongW(self.hwnd, GWL_EXSTYLE) | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        self.u.ShowWindow(self.hwnd, 0)  # SW_HIDE
        self._after = None

    def show(self, text, bg="#2a7a3a", ms=1600):
        self.lbl.config(text=text, bg=bg)
        self.win.config(bg=bg)
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        x, y = (sw - w) // 2, sh - h - 110
        HWND_TOPMOST, SWP_NOACTIVATE, SWP_SHOWWINDOW = -1, 0x0010, 0x0040
        self.u.SetWindowPos(self.hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        if self._after:
            self.root.after_cancel(self._after)
        self._after = self.root.after(ms, self.hide)

    def hide(self):
        self._after = None
        self.u.ShowWindow(self.hwnd, 0)


class TestWindow:
    """Shows live level vs threshold and transcriptions. Nothing is pasted
    while this window is open."""

    W, H = 460, 34

    def __init__(self, app):
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.title("Roger Beep – Test mode (no pasting)")
        self.top.geometry("520x460")
        self.top.attributes("-topmost", True)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.peak = DB_MIN

        f = ttk.Frame(self.top, padding=10)
        f.pack(fill="both", expand=True)

        self.dev = ttk.Label(f, text="", foreground="#666")
        self.dev.pack(anchor="w")
        ttk.Button(f, text="Change microphone / settings…", command=app.open_settings).pack(anchor="w", pady=(2, 0))

        self.canvas = tk.Canvas(f, width=self.W, height=self.H, bg="#111", highlightthickness=0)
        self.canvas.pack(pady=(6, 2), anchor="w")
        self.bar = self.canvas.create_rectangle(0, 0, 0, self.H, fill="#3a3", width=0)
        self.thr = self.canvas.create_line(0, 0, 0, self.H, fill="#fc0", width=2)
        self.lvl_lbl = ttk.Label(f, text="", font=("Consolas", 10))
        self.lvl_lbl.pack(anchor="w")

        self.state = tk.Label(f, text="", font=("Segoe UI", 14, "bold"))
        self.state.pack(anchor="w", pady=4)

        g = ttk.Frame(f)
        g.pack(fill="x", pady=4)
        ttk.Label(g, text="Threshold (dB)").grid(row=0, column=0, sticky="w")
        self.thr_var = tk.DoubleVar(value=app.cfg["threshold_db"])
        ttk.Scale(g, from_=-85, to=-30, variable=self.thr_var, length=260,
                  command=self._thr_changed).grid(row=0, column=1, padx=6)
        self.thr_val = ttk.Label(g, width=8)
        self.thr_val.grid(row=0, column=2)
        ttk.Label(g, text="Silence timeout (s)").grid(row=1, column=0, sticky="w")
        self.sil_var = tk.DoubleVar(value=app.cfg["silence_timeout_s"])
        ttk.Scale(g, from_=0.3, to=3.0, variable=self.sil_var, length=260,
                  command=self._sil_changed).grid(row=1, column=1, padx=6)
        self.sil_val = ttk.Label(g, width=8)
        self.sil_val.grid(row=1, column=2)
        ttk.Button(g, text="Save", command=self._save).grid(row=0, column=3, rowspan=2, padx=6)

        ttk.Label(f, text="Transcriptions:").pack(anchor="w", pady=(8, 0))
        self.log = tk.Text(f, height=8, wrap="word", font=("Segoe UI", 10))
        self.log.pack(fill="both", expand=True)

        self._thr_changed()
        self._sil_changed()
        self.alive = True
        self._tick()

    def _thr_changed(self, *_):
        v = round(self.thr_var.get(), 1)
        self.app.cfg["threshold_db"] = v
        self.thr_val.config(text=f"{v:.1f}")

    def _sil_changed(self, *_):
        v = round(self.sil_var.get(), 2)
        self.app.cfg["silence_timeout_s"] = v
        self.sil_val.config(text=f"{v:.2f}")

    def _save(self):
        self.app.cfg.save()
        self.add_text("[settings saved]")

    def _x(self, d):
        return int((min(max(d, DB_MIN), DB_MAX) - DB_MIN) / (DB_MAX - DB_MIN) * self.W)

    def _tick(self):
        if not self.alive:
            return
        lvl = self.app.level
        self.peak = max(lvl, self.peak - 1.5)
        self.canvas.coords(self.bar, 0, 0, self._x(lvl), self.H)
        x = self._x(self.app.cfg["threshold_db"])
        self.canvas.coords(self.thr, x, 0, x, self.H)
        loud = lvl > self.app.cfg["threshold_db"]
        self.canvas.itemconfig(self.bar, fill="#e33" if loud else "#3a3")
        self.lvl_lbl.config(text=f"level {lvl:6.1f} dB   peak {self.peak:6.1f} dB")
        st = self.app.status_text()
        color = {"RECORDING": "#d22", "TRANSCRIBING": "#d80", "LISTENING": "#2a2"}.get(st.split()[0], "#666")
        self.state.config(text=st, fg=color)
        self.dev.config(text=self.app.engine.device_label or "(audio stopped)")
        self.top.after(50, self._tick)

    def add_text(self, text):
        self.log.insert("end", text + "\n")
        self.log.see("end")

    def close(self):
        self.alive = False
        self.top.destroy()
        self.app.test_window = None
        self.app.sync_audio()


class SettingsWindow:
    def __init__(self, app):
        self.app = app
        c = app.cfg
        self.top = tk.Toplevel(app.root)
        self.top.title("Roger Beep – Settings")
        self.top.attributes("-topmost", True)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        f = ttk.Frame(self.top, padding=12)
        f.pack(fill="both", expand=True)
        r = 0

        def row(label, widget):
            nonlocal r
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3)
            widget.grid(row=r, column=1, sticky="we", pady=3, padx=(8, 0))
            r += 1

        self.devices = audio.list_input_devices()
        labels = [f"{d[1]}  [{d[2]}]" for d in self.devices]
        self.dev_var = tk.StringVar(value="" if c["device_name"] else "(automatic)")
        for d, lab in zip(self.devices, labels):
            if d[1] == c["device_name"] and d[2] == c["host_api"]:
                self.dev_var.set(lab)
        row("Microphone", ttk.Combobox(f, textvariable=self.dev_var, values=labels, width=55, state="readonly"))

        self.ch_var = tk.StringVar(value=c["channel"])
        row("Channel", ttk.Combobox(f, textvariable=self.ch_var, values=["left", "right", "mix"], state="readonly"))

        self.thr_var = tk.StringVar(value=str(c["threshold_db"]))
        row("Sensitivity threshold (dB)", ttk.Spinbox(f, textvariable=self.thr_var, from_=-90, to=-20, increment=1))
        self.min_var = tk.StringVar(value=str(c["min_sound_ms"]))
        row("Min sound length (ms)", ttk.Spinbox(f, textvariable=self.min_var, from_=0, to=2000, increment=50))
        self.sil_var = tk.StringVar(value=str(c["silence_timeout_s"]))
        row("Silence timeout (s)", ttk.Spinbox(f, textvariable=self.sil_var, from_=0.2, to=5, increment=0.1))
        self.pre_var = tk.StringVar(value=str(c["preroll_ms"]))
        row("Pre-roll (ms)", ttk.Spinbox(f, textvariable=self.pre_var, from_=0, to=1000, increment=50))

        self.model_var = tk.StringVar(value=c["model"])
        row("Model", ttk.Combobox(f, textvariable=self.model_var, values=MODELS))
        self.lang_var = tk.StringVar(value=c["language"])
        row("Language (en, es, … empty = detect)", ttk.Entry(f, textvariable=self.lang_var))
        self.cd_var = tk.StringVar(value=c["compute_device"])
        row("Compute device", ttk.Combobox(f, textvariable=self.cd_var, values=["cuda", "cpu"], state="readonly"))
        self.beam_var = tk.StringVar(value=str(c["beam_size"]))
        row("Beam size", ttk.Spinbox(f, textvariable=self.beam_var, from_=1, to=10, increment=1))

        self.as_var = tk.BooleanVar(value=c["auto_submit"])
        row("Auto-submit (press Enter)", ttk.Checkbutton(f, variable=self.as_var))
        self.sd_var = tk.StringVar(value=str(c["submit_delay_s"]))
        row("Submit delay after last chunk (s)", ttk.Spinbox(f, textvariable=self.sd_var, from_=0.2, to=5, increment=0.1))
        self.to_var = tk.BooleanVar(value=c["terminal_only"])
        row("Paste only into allowed apps", ttk.Checkbutton(f, variable=self.to_var))
        self.apps_var = tk.StringVar(value=", ".join(c["allowed_apps"]))
        row("Allowed apps", ttk.Entry(f, textvariable=self.apps_var, width=58))

        self.err = ttk.Label(f, text="", foreground="#c00")
        self.err.grid(row=r, column=0, columnspan=2, sticky="w")
        r += 1
        b = ttk.Frame(f)
        b.grid(row=r, column=0, columnspan=2, sticky="e", pady=(8, 0))
        ttk.Button(b, text="Cancel", command=self.close).pack(side="right")
        ttk.Button(b, text="Save", command=self.save).pack(side="right", padx=6)
        f.columnconfigure(1, weight=1)

    def save(self):
        c = self.app.cfg
        try:
            new = dict(
                channel=self.ch_var.get(),
                threshold_db=float(self.thr_var.get()),
                min_sound_ms=int(float(self.min_var.get())),
                silence_timeout_s=float(self.sil_var.get()),
                preroll_ms=int(float(self.pre_var.get())),
                model=self.model_var.get().strip(),
                language=self.lang_var.get().strip().lower(),
                compute_device=self.cd_var.get(),
                beam_size=int(float(self.beam_var.get())),
                auto_submit=self.as_var.get(),
                submit_delay_s=float(self.sd_var.get()),
                terminal_only=self.to_var.get(),
                allowed_apps=[a.strip() for a in self.apps_var.get().split(",") if a.strip()],
            )
        except ValueError as e:
            self.err.config(text=f"Invalid value: {e}")
            return
        sel = self.dev_var.get()
        for d in self.devices:
            if f"{d[1]}  [{d[2]}]" == sel:
                new["device_name"], new["host_api"] = d[1], d[2]
        self.app.apply_settings(new)
        self.close()

    def close(self):
        self.top.destroy()
        self.app.settings_window = None
