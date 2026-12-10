"""Paste text into the focused window via clipboard + Ctrl+V."""
import ctypes
import logging
import os
import time
from ctypes import wintypes

import pyperclip

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]

VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN = 0x11, 0x10, 0x12, 0x5B, 0x5C
VK_V, VK_RETURN = 0x56, 0x0D
KEYEVENTF_KEYUP = 0x2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def foreground():
    """(hwnd, exe_name)"""
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if h:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            exe = os.path.basename(buf.value)
        kernel32.CloseHandle(h)
    return hwnd, exe


def _key(vk, up=False):
    user32.keybd_event(vk, 0, KEYEVENTF_KEYUP if up else 0, 0)


def _release_modifiers():
    for vk in (VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            _key(vk, up=True)


def is_allowed(exe, cfg):
    if not cfg["terminal_only"]:
        return True
    return exe.lower() in {a.lower() for a in cfg["allowed_apps"]}


def paste(text, cfg):
    """Returns (pasted: bool, hwnd, exe). If the focused app isn't allowed the
    text is left on the clipboard instead."""
    hwnd, exe = foreground()
    if not is_allowed(exe, cfg):
        pyperclip.copy(text)
        log.info("Not pasting into %s; left on clipboard", exe or "?")
        return False, hwnd, exe

    try:
        previous = pyperclip.paste()
    except Exception:
        previous = None
    pyperclip.copy(text)
    time.sleep(0.03)
    _release_modifiers()
    _key(VK_CONTROL)
    _key(VK_V)
    _key(VK_V, up=True)
    _key(VK_CONTROL, up=True)
    time.sleep(0.35)  # let the terminal read the clipboard before restoring
    if previous:
        try:
            pyperclip.copy(previous)
        except Exception:
            pass
    log.info("Pasted %d chars into %s", len(text), exe)
    return True, hwnd, exe


def copy(text):
    pyperclip.copy(text)


VK_ESCAPE, VK_BACK, VK_LEFT, VK_RIGHT = 0x1B, 0x08, 0x25, 0x27
KEYEVENTF_EXTENDEDKEY = 0x1


def _tap(vk, extended=False):
    flag = KEYEVENTF_EXTENDEDKEY if extended else 0
    user32.keybd_event(vk, 0, flag, 0)
    user32.keybd_event(vk, 0, flag | KEYEVENTF_KEYUP, 0)


def press_enter():
    _tap(VK_RETURN)


def press_escape():
    _release_modifiers()
    _tap(VK_ESCAPE)


def alt_arrow(direction):
    """Alt+Left / Alt+Right (bind these to previous-/next-window in tmux)."""
    _release_modifiers()
    vk = VK_LEFT if direction == "left" else VK_RIGHT
    _key(VK_MENU)
    _tap(vk, extended=True)
    _key(VK_MENU, up=True)


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
GW_OWNER, SW_RESTORE = 4, 9


def _exe_of(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return ""
    buf = ctypes.create_unicode_buffer(1024)
    size = wintypes.DWORD(1024)
    exe = os.path.basename(buf.value) if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    kernel32.CloseHandle(h)
    return exe


def terminal_windows(cfg):
    """Visible top-level terminal windows, front-most first (EnumWindows is z-ordered)."""
    allowed = {a.lower() for a in cfg["allowed_apps"]}
    found = []

    def cb(hwnd, _):
        if (user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, GW_OWNER)
                and user32.GetWindowTextLengthW(hwnd) > 0 and _exe_of(hwnd).lower() in allowed):
            found.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def focus_terminal(cfg):
    """Bring the front-most terminal window forward; start Windows Terminal if none.
    Returns a short description for the log."""
    wins = terminal_windows(cfg)
    if not wins:
        import subprocess
        subprocess.Popen(["wt.exe"], creationflags=0x00000008)  # DETACHED_PROCESS
        return "started Windows Terminal"
    hwnd = wins[0]
    if user32.GetForegroundWindow() == hwnd:
        return "terminal already focused"
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    # Windows only lets the process that sent the last input change the
    # foreground window; a synthetic Alt press makes that us.
    _key(VK_MENU)
    ok = user32.SetForegroundWindow(hwnd)
    _key(VK_MENU, up=True)
    return f"focused {_exe_of(hwnd)}" + ("" if ok else " (refused by Windows)")


def window_title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


VK_TAB = 0x09


def ctrl_tab(direction):
    """Ctrl+Tab / Ctrl+Shift+Tab: next / previous Windows Terminal tab."""
    _release_modifiers()
    _key(VK_CONTROL)
    if direction == "left":
        _key(VK_SHIFT)
    _tap(VK_TAB)
    if direction == "left":
        _key(VK_SHIFT, up=True)
    _key(VK_CONTROL, up=True)


def backspaces(n):
    _release_modifiers()
    for _ in range(n):
        _tap(VK_BACK)
        time.sleep(0.002)
