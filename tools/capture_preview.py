"""Render the real GUI under Xvfb with sample masters + cover loaded and save ui_preview.png.

Run:  xvfb-run -s "-screen 0 1600x1000x24" python tools/capture_preview.py
The sample WAVs are sparse (silent) 48 kHz / 24-bit stereo files in a temp dir; a real conversion
is started so the screenshot shows live progress and the status log.
"""
import os
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ["TEKTRIBE_CONVERTER_CONFIG"] = os.path.join(tempfile.gettempdir(), "taconv-preview-config.json")

import tkinter as tk  # noqa: E402

from PIL import Image, ImageDraw, ImageGrab  # noqa: E402

from tektribe_converter.gui import App  # noqa: E402

TRACKS = [("01 Illuminate the Masses (Master).wav", 214), ("02 Consent Manufacturing Pipeline (Master).wav", 251),
          ("03 Music Chairs (Master).wav", 198), ("04 Corporate Collegia (Master).wav", 236),
          ("05 The Continuum (Instrumental Master).wav", 302)]


def sparse_wav(path, seconds, sr=48000, ch=2, bits=24):
    data = int(seconds * sr) * ch * bits // 8
    hdr = b"RIFF" + struct.pack("<I", 36 + data) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, ch, sr, sr * ch * bits // 8, ch * bits // 8, bits) + b"data" + struct.pack("<I", data)
    with open(path, "wb") as fh:
        fh.write(hdr)
        fh.truncate(len(hdr) + data)  # silent, takes no disk space


def cover(path):
    s = 1400
    img = Image.new("RGB", (s, s), "#07090C")
    d = ImageDraw.Draw(img)
    for r, c in ((560, "#0E1318"), (470, "#151C23")):
        d.ellipse((s / 2 - r, s / 2 - r, s / 2 + r, s / 2 + r), fill=c)
    d.ellipse((260, 260, s - 260, s - 260), outline="#D9A441", width=36)
    pts = [(0.25, 0.5), (0.36, 0.5), (0.43, 0.3), (0.52, 0.7), (0.6, 0.38), (0.66, 0.5), (0.75, 0.5)]
    d.line([(x * s, y * s) for x, y in pts], fill="#1FB5A8", width=30, joint="curve")
    img.save(path, "PNG")


def main():
    tmp = tempfile.mkdtemp(prefix="taconv-preview-")
    src = os.path.join(tmp, "Masters")
    out = os.path.join(tmp, "TekTribe Music PWA")
    os.makedirs(src)
    for name, secs in TRACKS:
        sparse_wav(os.path.join(src, name), secs)
    cov = os.path.join(tmp, "TekTribe Singles cover.png")
    cover(cov)

    root = tk.Tk()
    app = App(root)
    root.geometry(os.environ.get("PREVIEW_GEOMETRY", "1280x780") + "+0+0")
    app.add_paths(sorted(os.path.join(src, n) for n, _ in TRACKS))
    titles = ["Illuminate the Masses", "Consent Manufacturing Pipeline", "Music Chairs", "Corporate Collegia", "The Continuum (Instrumental)"]
    for t, title in zip(app.tracks, titles):
        t.title = title
    app.tracks[0].lyrics = "\n".join(f"line {i}" for i in range(1, 25))
    app.refresh_tree(select=0)
    for k, v in dict(artist="TekTribe", album="TekTribe Music Singles", album_artist="TekTribe", year="2026",
                     genre="Tribecore", comment="Sovereign release · overseer.ae").items():
        app.album_vars[k].set(v)
    app.set_cover(cov)
    app.cover_size.set("Max 1000 px (JPEG)")
    app.out_var.set(out)
    shot = os.path.join(HERE, "ui_preview.png")
    idle = os.path.join(HERE, "ui_preview_idle.png")

    def grab(path):
        root.update()
        x, y = root.winfo_rootx(), root.winfo_rooty()
        w, h = root.winfo_width(), root.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=os.environ.get("DISPLAY")).save(path)
        print("saved", path, w, h)

    def snap_idle():
        grab(idle)
        app.start()
        wait_progress()

    def wait_progress():
        if app.progress["value"] >= 380 or not (app.worker and app.worker.is_alive()):
            grab(shot)
            app.cancel()
            root.after(800, finish)
        else:
            root.after(100, wait_progress)

    def finish():
        root.destroy()
        shutil.rmtree(tmp, ignore_errors=True)

    root.after(1200, snap_idle)
    root.mainloop()


if __name__ == "__main__":
    main()
