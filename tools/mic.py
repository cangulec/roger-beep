"""Install or remove the marker script on an EP-2350 (mic on, USB-C data cable in).

  python tools/mic.py status     what is on the mic (changes nothing)
  python tools/mic.py build      read TE's startup script from the mic, build build/fxmic.py (changes nothing)
  python tools/mic.py install    back up, copy the script and tones to the mic, verify
  python tools/mic.py remove     delete them again and restore what was there before

Files are written through the Windows drive, never over serial while Windows has
the drive mounted: two writers on one FAT disk can corrupt it.
"""
import ctypes
import os
import shutil
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_mic_script  # noqa: E402
from mic_serial import open_port, raw_exec  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"                      # git-ignored: contains TE's code
ORIGINAL = ROOT / "mic_backup" / "original"  # git-ignored: the user's own files
BOOT = ROOT / "firmware" / "boot_main.py"
WAVS = [f"{i}.wav" for i in range(1, 5)]
LABEL = "FX MIC DISK"
# The mic caches the last disk sector it read, so after Windows changes the drive it
# can still see old contents. Re-mount first, as TE's script does on eject.
REFRESH = """import os, vfs, rp2
vfs.umount('/fat')
vfs.mount(vfs.VfsFat(rp2.Flash()), '/fat')
"""


def run(code, timeout=30):
    s = open_port()
    try:
        out, err = raw_exec(s, code, timeout)
    finally:
        s.close()
    if out is None or err.strip():
        sys.exit(f"The mic reported an error: {err.strip()}")
    return out.replace("\r\n", "\n")


def find_drive():
    for letter in string.ascii_uppercase[3:]:
        root = f"{letter}:\\"
        buf = ctypes.create_unicode_buffer(261)
        if ctypes.windll.kernel32.GetVolumeInformationW(root, buf, 261, None, None, None, None, 0) \
                and buf.value.upper() == LABEL:
            return Path(root)
    sys.exit(f'Drive "{LABEL}" not found. Turn the mic on and unplug/replug its USB-C cable.')


def same_text(path, text):
    return path.exists() and path.read_bytes().replace(b"\r\n", b"\n") == text.replace("\r\n", "\n").encode()


def is_ours(drive):
    return (drive / "fxmic.py").exists() and same_text(drive / "main.py", BOOT.read_text())


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def checksum(data):
    return len(data), sum(data), sum(i * b for i, b in enumerate(data)) % 1000003


def verify(name, data):
    """Compare with what the mic itself reads back. Any error counts as a mismatch,
    so install() always gets to clean up."""
    try:
        got = run(REFRESH + f"""f=open('/fat/{name}','rb')
n=0;s=0;w=0
while True:
    b=f.read(512)
    if not b: break
    for c in b:
        s+=c; w=(w+n*c)%1000003; n+=1
f.close()
print(n,s,w)""", 60)
        return tuple(int(v) for v in got.split()) == checksum(data)
    except (SystemExit, Exception) as e:
        print(f"could not check {name}: {e}")
        return False


def status():
    print(run(REFRESH + """import sys, ui
print('firmware:      ', sys.implementation[2] if len(sys.implementation) > 2 else '?')
print('needed sensors:', 'ok' if hasattr(ui, 'handle') and hasattr(ui, 'acc') else 'MISSING')
print('marker script: ', 'running' if 'fxmic' in sys.modules else 'not running')
print('files on disk: ', os.listdir('/fat'))""").rstrip())


def build():
    te = run("""f=open('/rom/main.py')
while True:
    b=f.read(512)
    if not b: break
    print(b, end='')
f.close()""")
    try:
        script = build_mic_script.build(te)
    except ValueError as e:
        sys.exit(f"Stopped, nothing was changed: {e}")
    compile(script, "fxmic.py", "exec")
    BUILD.mkdir(exist_ok=True)
    write(BUILD / "fxmic.py", script.encode())
    print(f"Built {BUILD / 'fxmic.py'} ({len(script)} bytes)")
    return script.encode()


def install():
    drive = find_drive()
    script = build()
    ours = is_ours(drive)
    if (drive / "main.py").exists() and not ours:
        sys.exit("The mic already has a different main.py. Move it off the drive first; nothing was changed.")

    print(f"\nThis writes main.py, fxmic.py and 1-4.wav to {drive} and replaces the mic's button functions.")
    if (drive / "config.json").exists():
        print("Your config.json will be moved off the mic (with it, the mic ignores 1-4.wav).")
    print("Existing files are backed up first; 'remove' puts them back.")
    if input("Continue? [y/N] ").strip().lower() != "y":
        sys.exit("Nothing was changed.")

    if not ours:
        if ORIGINAL.exists() and any(ORIGINAL.iterdir()):
            sys.exit(f"{ORIGINAL} already holds a backup. Move it somewhere safe, then run this again.")
        ORIGINAL.mkdir(parents=True, exist_ok=True)
        for name in (*WAVS, "config.json"):
            if (drive / name).exists():
                shutil.copy2(drive / name, ORIGINAL / name)
                if (ORIGINAL / name).read_bytes() != (drive / name).read_bytes():
                    sys.exit(f"Backup of {name} failed; nothing was changed.")
                print(f"backed up {name}")

    files = {n: (ROOT / "firmware" / "markers" / n).read_bytes() for n in WAVS}
    files["fxmic.py"] = script
    files["main.py"] = BOOT.read_bytes().replace(b"\r\n", b"\n")
    reclaim = sum((drive / n).stat().st_size for n in files if (drive / n).exists())
    if shutil.disk_usage(drive).free + reclaim < sum(map(len, files.values())) + 16384:
        sys.exit("Not enough free space on the mic; nothing was changed.")

    # main.py goes last: until it exists the mic boots its built-in script.
    (drive / "main.py").unlink(missing_ok=True)
    (drive / "config.json").unlink(missing_ok=True)
    for name, data in files.items():
        if name == "main.py" and not verify("fxmic.py", script):
            sys.exit("fxmic.py did not verify, so main.py was not written. The mic still starts normally.")
        write(drive / name, data)
        print(f"wrote {name}")
    bad = [n for n, d in files.items() if not verify(n, d)]
    if bad:
        (drive / "main.py").unlink(missing_ok=True)
        sys.exit(f"Verification failed for {bad}; main.py removed, so the mic still starts normally.")
    print("\nInstalled and verified. Restart the mic: press the small button above the USB port, "
          "then squeeze the handle.")


def remove():
    drive = find_drive()
    if not is_ours(drive):
        sys.exit("The marker script is not installed on this mic; nothing was changed.")
    for name in ("main.py", "fxmic.py", *WAVS):
        (drive / name).unlink(missing_ok=True)
        print(f"deleted {name}")
    if ORIGINAL.exists():
        for f in ORIGINAL.iterdir():
            write(drive / f.name, f.read_bytes())
            print(f"restored {f.name}")
        done = ORIGINAL.with_name("restored")
        n = 1
        while done.exists():
            n += 1
            done = ORIGINAL.with_name(f"restored-{n}")
        ORIGINAL.rename(done)
    seen = run(REFRESH + "for f in os.listdir('/fat'): print(f)").split("\n")
    left = sorted({"main.py", "fxmic.py"} & set(seen))
    if left:
        sys.exit(f"The mic still sees {left}. Eject the drive, replug the cable and check again.")
    print("\nRemoved. Restart the mic to go back to its normal buttons.")


if __name__ == "__main__":
    commands = {"status": status, "build": build, "install": install, "remove": remove}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]]()
