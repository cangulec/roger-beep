# Roger Beep

**Squeeze-to-talk dictation for Claude Code on Windows, with a Teenage Engineering EP-2350 mic.**

![Animation of the mic's controls: squeeze and talk to paste text into the terminal, shake to cancel, orange and white to move between tabs, grey to interrupt, hold grey for auto-submit, quick squeeze to bring the terminal back](docs/demo.gif)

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
| Grey, double tap | Delete the last paste, if it hasn't been sent yet |
| Grey, hold 0.7 s | Auto-submit on / off: press Enter after each paste |

These need the mic script (step 3). Without it you still get dictation: a message then
ends after 0.4 s of silence, and the buttons keep their normal functions.

## Setup

You need Windows 10 or 11, 64-bit Python 3.10+, and a 3.5 mm cable from the mic to a
**line input**. The mic's output is loud (2 Vrms): start with its volume knob low. An
NVIDIA GPU is recommended (the default model takes about 1.5 GB of its memory); without
one the app uses a smaller model on the CPU.

**1. Download and install.** With git, in PowerShell:

```
git clone https://github.com/cangulec/roger-beep
cd roger-beep
powershell -ExecutionPolicy Bypass -File install.ps1
```

Without git: *Code > Download ZIP* on GitHub, extract it, open PowerShell in that folder and
run the last line. Put the folder where it can stay; the app runs from there.

**2. Try it.** Double-click `start.cmd`. The speech model downloads on first start (about
1.5 GB with a GPU). Test mode opens and never pastes anything. Pick your input under
*Change microphone / settings* if needed, select the clean voice (no effect) on the mic,
then squeeze and talk. When your words show up, close the window and left-click the tray
icon to start listening. Click into your terminal, squeeze and talk: the text is pasted there.

**3. Add the mic script** (optional, for the controls above). Read the next section first. Connect the mic's USB-C port,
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
- `1.wav` to `4.wav` and `config.json` on the mic are backed up to `mic_backup/` first. Keep
  that folder: `remove` restores your files from it.
- Choosing effects and samples with the buttons no longer works while it is installed.

**Undo:** this deletes our files and restores yours. Restart the mic afterwards.

```
.venv\Scripts\python.exe tools\mic.py remove
```

**If the mic won't start:** delete `main.py` from its drive. If the drive doesn't appear,
hold the handle and double-click the small button above the USB port to get the
`FX MIC BOOT` drive, then follow
[Teenage Engineering's guide](https://teenage.engineering/guides/ep-2350). Their firmware
file leaves the drive's contents alone; fx-mic-claude has a recovery file that blanks it.

Don't open the mic's serial port with `mpremote`: that is reported to reset it.

## The tray icon

Left-click turns listening on and off. Right-click has auto-submit, Test mode, settings,
*Start with Windows*, the log and *Quit*. If you can't see the icon, look behind the **^**
next to the clock.

| Color | Meaning |
|---|---|
| Green | Listening |
| Red / orange | Recording / transcribing |
| Blue | Loading the speech model |
| Purple | Test mode is open, nothing is pasted |
| Grey with a slash | Off, the microphone is closed |
| Black | Error, see the log |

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
- **Other terminals and editors:** only Windows Terminal, PowerShell and cmd windows are
  accepted at first. Add yours under *Settings > Allowed apps*, for example `wezterm-gui.exe`
  or `Code.exe`. Outside Windows Terminal, the tab buttons do whatever Ctrl+Tab does there.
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

The common settings are in the tray menu. The rest are in `config.json`, with their defaults
in `roger_beep/config.py`. Quit the app before editing that file, or it may overwrite your changes.

## Troubleshooting

| Problem | Try |
|---|---|
| No reaction when talking | Test mode: does the bar pass the yellow line? If not, check the input and volume |
| Text isn't pasted | Is the icon green and a terminal focused? Is your terminal under *Allowed apps*? |
| Buttons do nothing | Most only work with a terminal focused. `.venv\Scripts\python.exe tools\marker_monitor.py 30` lists every tone heard in 30 seconds |
| A quick squeeze isn't noticed | Squeeze past halfway and hold for a moment |
| Messages are split at pauses | The mic script isn't installed, or the mic wasn't restarted after installing it |
| Slow transcription | The log says `cuda` or `cpu`. On `cpu`, update the NVIDIA driver or pick a smaller model |
| Mic not found by `mic.py` | Squeeze the handle to turn it on, and use a cable that carries data, not just power |
| Anything else | Tray menu, *Open log* |

Tests that need no mic: `.venv\Scripts\python.exe tests\test_all.py`

## Update or uninstall

**Update:** quit the app, run `git pull` and `install.ps1` again, then `start.cmd`. If the mic
script changed, run `tools\mic.py install` again as well.

**Uninstall:** remove the mic script (see *Undo* above), turn off *Start with Windows*, quit the
app and delete the folder. The speech models are in `%USERPROFILE%\.cache\huggingface`, which
other AI tools may share.

## License

[MIT](LICENSE). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the parts adapted
from fx-mic-claude.
