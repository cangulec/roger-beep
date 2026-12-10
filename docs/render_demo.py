"""Render docs/demo.html to docs/demo.gif.

Needs ffmpeg, Microsoft Edge and `pip install playwright` (not part of the app).
usage: python docs/render_demo.py                 write demo.gif
       python docs/render_demo.py 3.5 10.2 out/   save single frames to a folder
"""
import base64
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
FPS = 20


def frames(times, folder):
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1200, "height": 675})
        page.on("pageerror", lambda e: sys.exit(f"demo.html: {e}"))
        page.goto((HERE / "demo.html").as_uri() + "#render")
        for i, t in enumerate(times(page) if callable(times) else times):
            url = page.evaluate("t => { draw(t); return document.getElementById('c').toDataURL('image/png') }", t)
            (folder / f"{i:04d}.png").write_bytes(base64.b64decode(url.split(",")[1]))
        browser.close()


def main():
    if len(sys.argv) > 2:
        out = Path(sys.argv[-1])
        out.mkdir(parents=True, exist_ok=True)
        frames([float(a) for a in sys.argv[1:-1]], out)
        return
    with tempfile.TemporaryDirectory() as d:
        frames(lambda page: [i / FPS for i in range(round(page.evaluate("DUR") * FPS))], Path(d))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", f"{d}/%04d.png", "-filter_complex",
                        "split[a][b];[a]palettegen=max_colors=96:stats_mode=full[p];"
                        "[b][p]paletteuse=dither=none:diff_mode=rectangle",
                        "-loop", "0", str(HERE / "demo.gif")], check=True)
    print(f"demo.gif: {(HERE / 'demo.gif').stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
