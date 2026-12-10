"""Build the mic script: TE's startup script, read from YOUR mic, with its button
handling replaced by marker tones. Used by tools/mic.py.

TE's script is copyrighted and not part of this repository. The built file
contains it, so keep it on your own mic and don't publish it.

Handle and shake detection adapted from fx-mic-claude,
Copyright (c) 2026 Miguel de la Garza, MIT (see THIRD_PARTY_NOTICES.md).

Mic behaviour after install:
  grey button   -> grey marker on release (app: Escape / double tap: clear last paste)
  grey held 0.7s-> grey + white markers back to back (app: toggle auto-submit)
  white button  -> white marker     (app: next window / tab)
  orange button -> orange marker    (app: previous window / tab)
  handle release-> release marker   (app: paste now, no silence wait)
  shake while squeezed -> grey marker (app: cancel the recording)
The FX preset stays on clean voice; the sample/FX select functions are gone.
"""
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from roger_beep.markers import MARKERS  # noqa: E402

CUT = "def python_callback(message):"

ADDITIONS = '''
# ---- roger_beep: buttons, handle release and shake play marker tones ----
SLOT_RELEASE = {release}
SLOT_WHITE = {white}
SLOT_GREY = {grey}
SLOT_ORANGE = {orange}
BUTTON_SLOT = {{0: SLOT_GREY, 1: SLOT_WHITE, 2: SLOT_ORANGE}}
HANDLE_ON = 0.5
HANDLE_OFF = 0.3
ONE_G = 17400
SHAKE_DEV = 7000
SHAKE_EXCURSIONS = 3
SHAKE_WINDOW = 30
TONE_TICKS = 9          # ~150 ms per marker so two never overlap
LONG_TICKS = 42         # ~0.7 s grey hold = long press

handle_down = False
handle_count = 0
mq = []
playing = -1
play_ticks = 0
excursions = []
tick_no = 0
canceled = False
grey_down = -1          # tick when grey was pressed, -1 when up
grey_long = False

def marker(slot):
    if len(mq) < 4:
        mq.append(slot)

def tick_markers():
    global playing, play_ticks
    if play_ticks > 0:
        if play_ticks == TONE_TICKS and playing >= 0:
            spl.trigger(-1, playing, False)
        play_ticks -= 1
        return
    if mq:
        playing = mq.pop(0)
        spl.trigger(-1, playing, True)
        play_ticks = TONE_TICKS

def handle_update(v):
    global handle_down, handle_count, canceled
    if (not handle_down) and v > HANDLE_ON:
        handle_count += 1
        if handle_count >= 2:
            handle_down = True
            handle_count = 0
            canceled = False
    elif handle_down and v < HANDLE_OFF:
        handle_count += 1
        if handle_count >= 2:
            handle_down = False
            handle_count = 0
            marker(SLOT_RELEASE)
    else:
        handle_count = 0

def shake_update():
    global excursions, tick_no, canceled
    tick_no += 1
    if not handle_down:
        excursions = []
        return
    a = ui.acc()
    d = int((a[0]*a[0] + a[1]*a[1] + a[2]*a[2]) ** 0.5) - ONE_G
    if d > SHAKE_DEV or d < -SHAKE_DEV:
        sgn = 1 if d > 0 else -1
        if not excursions or excursions[-1][1] != sgn:
            excursions.append((tick_no, sgn))
    excursions = [e for e in excursions if tick_no - e[0] <= SHAKE_WINDOW]
    if len(excursions) >= SHAKE_EXCURSIONS and not canceled:
        canceled = True
        excursions = []
        marker(SLOT_GREY)

def python_callback(message):
    global grey_down, grey_long
    mess_type = message >> 16
    mess_val = message & 0xFFFF
    if mess_type == 1:
        if mess_val == 0:          # grey: decide tap vs long press later
            grey_down = tick_no
            grey_long = False
        else:
            s = BUTTON_SLOT.get(mess_val)
            if s is not None:
                marker(s)
    elif mess_type == 2:
        if mess_val == 0 and grey_down >= 0:
            if not grey_long:
                marker(SLOT_GREY)
            grey_down = -1
    elif mess_type == 3:
        handle_update(ui.handle())
        shake_update()
        if grey_down >= 0 and not grey_long and tick_no - grey_down >= LONG_TICKS:
            grey_long = True
            marker(SLOT_GREY)
            marker(SLOT_WHITE)
        tick_markers()
    elif mess_type == 4:
        if mess_val == 1:
            examine_drive(mount = True)
            fx.load_preset(fx_pos)

ui.callback(python_callback)
'''


def build(te_source):
    """Return the patched script, or raise ValueError if TE's layout is unfamiliar."""
    for needle in (CUT, "def examine_drive(", "spl.trigger(-1,sam_pos,True)", "fx.load_preset(fx_pos)"):
        if needle not in te_source:
            raise ValueError(f"unfamiliar mic firmware: {needle!r} not found in its startup script")
    slots = {k: v[0] for k, v in MARKERS.items()}
    return te_source[: te_source.index(CUT)] + ADDITIONS.format(**slots)
