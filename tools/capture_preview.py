"""Render the real GUI under Xvfb and save the documentation screenshots into docs/.

Run:  xvfb-run -a -s "-screen 0 3840x2160x24" python tools/capture_preview.py [outdir]

Produces ui_preview.png (main window at 100%, mid-conversion), ui_settings.png (Settings window),
ui_preview_4k.png (the same window after switching UI scale to 200% in Settings, as on a 4K monitor)
and ui_settings_max.png (Settings at font 28 / 200% scale, footer still on screen).
A real conversion of silent sparse WAVs runs for the main shot; the output path field then shows a neutral
display path so no temp folder appears in the picture.
"""
import os
import shutil
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ["TEKTRIBE_CONVERTER_CONFIG"] = os.path.join(tempfile.mkdtemp(prefix="taconv-cfg-"), "config.json")

import tkinter as tk  # noqa: E402

from PIL import Image, ImageDraw, ImageGrab  # noqa: E402

from tektribe_converter.gui import App  # noqa: E402
from tektribe_converter.settings import Settings  # noqa: E402

DISPLAY_OUT = r"D:\TekTribe Music\PWA Release"
TRACKS = [("01 Illuminate the Masses (Master).wav", 214), ("02 Consent Manufacturing Pipeline (Master).wav", 251),
          ("03 Music Chairs (Master).wav", 198), ("04 Corporate Collegia (Master).wav", 236),
          ("05 The Continuum (Instrumental Master).wav", 302)]
TITLES = ["Illuminate the Masses", "Consent Manufacturing Pipeline", "Music Chairs", "Corporate Collegia",
          "The Continuum (Instrumental)"]


def sparse_wav(path, seconds, sr=48000, ch=2, bits=24):
    data = int(seconds * sr) * ch * bits // 8
    hdr = b"RIFF" + struct.pack("<I", 36 + data) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, ch, sr, sr * ch * bits // 8, ch * bits // 8, bits) + b"data" + struct.pack("<I", data)
    with open(path, "wb") as fh:
        fh.write(hdr)
        fh.truncate(len(hdr) + data)


def cover(path):
    s = 1400
    img = Image.new("RGB", (s, s), "#05120D")
    d = ImageDraw.Draw(img)
    for r, c in ((560, "#0A1D15"), (470, "#10281E")):
        d.ellipse((s / 2 - r, s / 2 - r, s / 2 + r, s / 2 + r), fill=c)
    d.ellipse((260, 260, s - 260, s - 260), outline="#D9A441", width=36)
    pts = [(0.25, 0.5), (0.36, 0.5), (0.43, 0.3), (0.52, 0.7), (0.6, 0.38), (0.66, 0.5), (0.75, 0.5)]
    d.line([(x * s, y * s) for x, y in pts], fill="#3CE0B8", width=30, joint="curve")
    img.save(path, "PNG")


def grab(win, path):
    win.update()
    x, y, w, h = win.winfo_rootx(), win.winfo_rooty(), win.winfo_width(), win.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=os.environ.get("DISPLAY")).save(path, optimize=True)
    print("saved", path, f"{w}x{h}")


def main(outdir):
    os.makedirs(outdir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="taconv-preview-")
    src, out = os.path.join(tmp, "Masters"), os.path.join(tmp, "out")
    os.makedirs(src)
    for name, secs in TRACKS:
        sparse_wav(os.path.join(src, name), secs)
    cov = os.path.join(tmp, "cover.png")
    cover(cov)

    root = tk.Tk()
    root.geometry("+40+40")
    settings = Settings()
    settings.ui_scale = 100            # the docs show the 100% layout; Auto would pick 150% on this 3840 px screen
    app = App(root, settings)
    app.add_paths(sorted(os.path.join(src, n) for n, _ in TRACKS))
    for t, title in zip(app.tracks, TITLES):
        t.title = title
    app.tracks[0].lyrics = "\n".join(f"line {i}" for i in range(1, 25))
    app.refresh_tree(select=0)
    for k, v in dict(artist="TekTribe", album="TekTribe Music Singles", album_artist="TekTribe", year="2026",
                     genre="Tribecore", comment="Sovereign release · overseer.ae").items():
        app.album_vars[k].set(v)
    app.set_cover(cov)
    app.cover_size.set("Max 1000 px (JPEG)")
    app.out_var.set(out)
    state = {}

    def step_convert():
        app.start()
        wait_progress()

    def wait_progress():
        if app.progress_value >= 400 or not app.running:
            app.out_var.set(DISPLAY_OUT)            # neutral path for the picture; the run already has its real folder
            grab(root, os.path.join(outdir, "ui_preview.png"))
            app.cancel()
            root.after(900, step_settings)
        else:
            root.after(100, wait_progress)

    def step_settings():
        dlg = app.open_settings()
        state["dlg"] = dlg
        root.after(400, shot_settings)

    def shot_settings():
        dlg = state["dlg"]
        dlg.win.update()
        grab(dlg.win, os.path.join(outdir, "ui_settings.png"))
        dlg.v_scale.set("200%")
        dlg.ok()
        root.after(1200, shot_4k)

    def shot_4k():
        root.geometry("+40+40")
        root.update()
        grab(root, os.path.join(outdir, "ui_preview_4k.png"))
        root.after(400, step_max)

    def step_max():
        # Font 28 at 200% scale: the footer must stay visible (the 4K bug the Weaver hit).
        dlg = app.open_settings()
        state["dlg"] = dlg
        dlg.v_size.set("28")
        dlg.v_scale.set("200%")
        dlg.apply()
        root.after(800, shot_max)

    def shot_max():
        dlg = state["dlg"]
        dlg.win.update()
        grab(dlg.win, os.path.join(outdir, "ui_settings_max.png"))
        dlg.cancel()
        app.settings.remember_window = False
        root.after(200, finish)

    def finish():
        root.destroy()
        shutil.rmtree(tmp, ignore_errors=True)

    root.after(1200, step_convert)
    root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "docs"))
