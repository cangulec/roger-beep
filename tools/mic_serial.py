"""Run Python on the EP-2350 through MicroPython's raw REPL (Windows).

The control lines are set once when the port opens and never changed: toggling
DTR/RTS (what mpremote does) resets the mic.
usage: python tools/mic_serial.py [-p COM3] [-t secs] -c "code" | file.py
"""
import sys
import time

import serial
from serial.tools import list_ports

TE_VID = 0x2367


def find_port():
    for p in list_ports.comports():
        if p.vid == TE_VID:
            return p.device
    sys.exit("EP-2350 serial port not found (mic on, USB-C data cable in?)")


def open_port(port=None):
    s = serial.Serial()
    s.port = port or find_port()
    s.baudrate = 115200
    s.timeout = 0.05
    s.dtr = True   # like macOS open(): asserted once, never toggled
    s.rts = True
    s.open()
    return s


def read_until(s, marker, timeout):
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        chunk = s.read(65536)
        if chunk:
            buf += chunk
            if marker in buf:
                return buf, True
    return buf, False


def raw_exec(s, code, timeout=20):
    s.reset_input_buffer()
    s.write(b"\r\x01")  # enter raw REPL
    buf, ok = read_until(s, b"raw REPL; CTRL-B to exit\r\n>", 3)
    if not ok:
        return None, "no raw REPL prompt: " + buf[-300:].decode("utf-8", "replace")
    data = code.encode()
    for i in range(0, len(data), 256):
        s.write(data[i:i + 256])
        time.sleep(0.01)
    s.write(b"\x04")
    # Reply: OK <stdout> \x04 <stderr> \x04 >   (read it all in one buffer)
    out, done = b"", False
    end = time.time() + timeout
    while time.time() < end:
        chunk = s.read(65536)
        if chunk:
            out += chunk
            if out.count(b"\x04") >= 2 and out.endswith(b"\x04>"):
                done = True
                break
    if not out.startswith(b"OK"):
        s.write(b"\x02")
        return None, "no OK after submit: " + out[-300:].decode("utf-8", "replace")
    s.write(b"\x02")  # back to the friendly REPL
    text = out.decode("utf-8", "replace")
    if text.startswith("OK"):
        text = text[2:]
    parts = text.split("\x04")
    stdout = parts[0] if parts else text
    stderr = parts[1] if len(parts) > 1 else ""
    if not done:
        stderr += "\n[timeout waiting for completion]"
    return stdout, stderr


def main():
    args = sys.argv[1:]
    port, timeout = None, 20.0
    while args and args[0] in ("-p", "-t"):
        if args[0] == "-p":
            port = args[1]
        else:
            timeout = float(args[1])
        args = args[2:]
    code = args[1] if args and args[0] == "-c" else open(args[0]).read()
    s = open_port(port)
    try:
        out, err = raw_exec(s, code, timeout)
    finally:
        s.close()
    if out is None:
        sys.exit(err)
    sys.stdout.write(out)
    if err.strip():
        sys.stderr.write("\n[device stderr]\n" + err)


if __name__ == "__main__":
    main()
