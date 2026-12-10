# Roger Beep

**Squeeze-to-talk dictation for Claude Code on Windows, with a Teenage Engineering EP-2350 mic.**

Squeeze, talk, let go: your words are transcribed on your own PC and pasted into the
terminal. The mic's buttons switch tmux windows and terminal tabs, and interrupt Claude.

On a walkie-talkie, the roger beep is the tone that says "I'm done talking". This mic has
no way to tell a PC that you let go, so we taught it to beep, too high for speech
recognition to notice.

A personal project, not affiliated with or endorsed by Teenage Engineering or Anthropic.
Built on an idea from [fx-mic-claude](https://github.com/migueldelag/fx-mic-claude) (macOS).

**Tested on one setup only:** Windows 11, RTX 2060, Realtek Line In, mic firmware 1.0.9.
Reports from other setups are welcome.

## Controls

| Do this | Result |
|---|---|
| Squeeze, talk, release | Text is pasted. Pause as long as you like while squeezing |
| Shake while squeezing | Cancel, nothing is pasted |
| Squeeze briefly without talking | Bring the terminal to the front |
| Orange / white | Previous / next tmux window in an ssh tab, otherwise previous / next terminal tab |
| Orange / white, very fast double click | In tmux: leave for the previous / next terminal tab |
| Grey | Escape (interrupts Claude) |
| Grey, double tap | Delete the last paste |
| Grey, hold 0.7 s | Auto-submit on / off: press Enter after each paste |

These need the mic script (step 3). Without it you still get dictation: a message then
ends after 0.4 s of silence, and the buttons keep their normal functions.

## Setup

You need Windows 10 or 11, 64-bit Python 3.10+, and a 3.5 mm cable from the mic to a
**line input**. The mic's output is loud (2 Vrms): start with its volume knob low. An
NVIDIA GPU is recommended; without one the app uses a smaller model on the CPU.

**1. Install**

```
powershell -ExecutionPolicy Bypass -File install.ps1
```

**2. Try it.** Double-click `start.cmd`. The speech model downloads on first start (about
1.5 GB with a GPU). Test mode opens and never pastes anything. Pick your input under
*Change microphone / settings* if needed, select the clean voice (no effect) on the mic,
then squeeze and talk. When your words show up, close the window and left-click the tray
icon to start listening.

**3. Add the mic script** (optional, for the controls above). Connect the mic's USB-C port,
under the lower lid, with a data cable:

```
.venv\Scripts\python.exe tools\mic.py status
.venv\Scripts\python.exe tools\mic.py install
```

Then restart the mic: press the small button above the USB port and squeeze the handle.
The cable is not needed after that.

## What step 3 does to your mic

It adds files to the mic's USB drive. It does not change the firmware.

- The mic runs `main.py` from its drive at startup, if there is one. Ours loads a copy of
  the mic's own startup script with the button handling replaced.
- That script belongs to Teenage Engineering, so it is **not in this repository**. The
  installer reads it from your mic and patches it on your PC. Don't publish `build/` or
  `mic_backup/`.
- `1.wav` to `4.wav` and `config.json` on the mic are backed up to `mic_backup/` first.
- Choosing effects and samples with the buttons no longer works while it is installed.

**Undo:** `tools\mic.py remove` deletes the files and restores yours. Restart the mic after.

**If the mic won't start:** delete `main.py` from its drive. If the drive doesn't appear,
hold the handle and double-click the small button above the USB port to get the
`FX MIC BOOT` drive, then follow
[Teenage Engineering's guide](https://teenage.engineering/guides/ep-2350). Their firmware
file leaves the drive's contents alone; fx-mic-claude has a recovery file that blanks it.

Don't open the mic's serial port with `mpremote`: that is reported to reset it.

## How it works

The mic sends digital silence whenever you are quiet, squeezed or not, and only sound
travels down the cable. A PC can't tell a pause from a release. So the script plays a
90 ms pair of high tones for each event:

| Event | Tones |
|---|---|
| Handle released | 9.6 + 10.4 kHz |
| White | 11.2 + 12.0 kHz |
| Grey, or shake while squeezed | 12.8 + 13.6 kHz |
| Orange | 14.0 + 14.8 kHz |
| Grey held | grey, then white |

The app listens for those pairs and filters out everything above 7.6 kHz before
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) sees the audio.

## Good to know

- **Privacy:** audio is transcribed on your PC and not saved. The internet is only used to
  download a model. Dictated text is not logged unless you set `log_transcripts` to `true`.
- **Pasting** goes through the clipboard, and text that was there is put back. A copied image
  is lost. If no terminal is focused, the text stays on the clipboard instead.
- **Auto-submit** sends without letting you check the text. It is off by default.
- **tmux** is recognised by a tab title like `user@host: ~` or one containing `tmux`
  (`tmux_title_regex`). The buttons send Alt+Left / Alt+Right, so bind those:
  ```
  bind -n M-Left previous-window
  bind -n M-Right next-window
  ```
- **Other languages:** set the language in Settings and use `large-v3-turbo` or `large-v3`.
  The default models only know English.
- **Other microphones** mostly won't work well: detection relies on this mic's silent line.

Settings are in the tray menu and in `config.json`; every option is explained in
`roger_beep/config.py`.

## Troubleshooting

| Problem | Try |
|---|---|
| No reaction when talking | Test mode: does the bar pass the yellow line? If not, check the input and volume |
| Buttons do nothing | They only work with a terminal focused. `tools\marker_monitor.py 30` lists every tone heard |
| A quick squeeze isn't noticed | Squeeze past halfway and hold for a moment |
| Anything else | Tray menu, *Open log* |

Tests that need no mic: `.venv\Scripts\python.exe tests\test_all.py`

## License

[MIT](LICENSE). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the parts adapted
from fx-mic-claude.
