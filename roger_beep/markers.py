"""Marker tones played by the mic script (see firmware/) and detected by the app.

Each marker is a pair of tones in the 9-15 kHz band: above anything Whisper
uses (our pipeline low-passes at 7.6 kHz) and inside what the Line-In carries.
Slot = the mic's sample slot (file <slot+1>.wav on the mic's disk).

Buttons (TE callback value): grey = 0 (play), white = 1 (sample select),
orange = 2 (fx select).
"""

MARKERS = {
    #  name       slot   (f1, f2) Hz
    "release": (0, (9600.0, 10400.0)),
    "white":   (1, (11200.0, 12000.0)),
    "grey":    (2, (12800.0, 13600.0)),   # also played on shake-while-held (= cancel)
    "orange":  (3, (14000.0, 14800.0)),
}

TONE_S = 0.09
SAMPLE_RATE = 48000
