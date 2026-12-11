"""Render the six README screenshots into docs/shots/ with real conversions (offscreen, Ember theme).

    python tools/make_shots.py            # ffmpeg from TEKSHIFT_TEST_FFMPEG, else the one TekShift finds

Shots: audio.png, video.png, album.png, narrow.png, settings.png, about.png. The sample music and video are
made by ffmpeg on the spot (tones and test patterns). Paths shown in the window are swapped for the ones a
Windows install shows, so the pictures match what you see on your PC."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
WORK = tempfile.mkdtemp(prefix="tekshift-shots-")
os.environ["TEKSHIFT_CONFIG"] = os.path.join(WORK, "config", "config.json")
os.environ["TEKSHIFT_LEGACY_CONFIG"] = ""
OUT = os.path.join(ROOT, "docs", "shots")
WIN_OUT = r"C:\Users\Weaver\Music\TekShift"
WIN_FFMPEG = (r"C:\Tools\TekShift-2.0.0\_internal\ffmpeg\bin\ffmpeg.exe" "\nLGPL build · found via bundled\n"
              "ffmpeg version n9.1-12-g79619c55e3 (BtbN win64 LGPL shared)")
WIN_SETTINGS = r"C:\Users\Weaver\AppData\Roaming\TekTribe\TekShift"


def ffmpeg_path() -> str:
    env = os.environ.get("TEKSHIFT_TEST_FFMPEG")
    if env:
        return env
    from tekshift import ffmpeg as ff
    p = ff.locate().path
    if not p:
        raise SystemExit("ffmpeg not found")
    return p


def make(ff, *args):
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def sample_media(ff) -> str:
    src = os.path.join(WORK, "Ember Sessions")
    os.makedirs(src)
    for name, freq, secs in (("01 Morning Raga", 220, 6), ("02 Ember Drift", 330, 5), ("03 The Weaver's Loom", 440, 7)):
        make(ff, "-f", "lavfi", "-i", f"sine=f={freq}:d={secs}", "-ac", "2", "-c:a", "flac", os.path.join(src, name + ".flac"))
    make(ff, "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=5", "-f", "lavfi", "-i", "sine=f=300:d=5",
         "-c:v", "libvpx-vp9", "-deadline", "realtime", "-c:a", "libopus", "-shortest",
         os.path.join(src, "Grove gathering.webm"))
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (600, 600), (26, 13, 7))
    d = ImageDraw.Draw(img)
    for r, col in ((260, (90, 30, 12)), (190, (229, 87, 59)), (120, (217, 164, 65))):
        d.ellipse((300 - r, 300 - r, 300 + r, 300 + r), fill=col)
    img.save(os.path.join(WORK, "cover.jpg"), quality=92)
    return src


def main() -> int:
    ff = ffmpeg_path()
    os.environ["PATH"] = os.path.dirname(ff) + os.pathsep + os.environ.get("PATH", "")
    src = sample_media(ff)
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    from tekshift.gui.theme import Appearance, ThemeManager, set_manager
    from tekshift.gui.theme.wheel import install_wheel_router
    from tekshift.gui.window import TekShiftWindow
    from tekshift.settings import Settings
    set_manager(ThemeManager(Appearance(), None))
    from tekshift.gui.theme.manager import manager
    manager().apply(app)
    install_wheel_router()

    def pump(secs=0.2):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    def window(w=1440, h=940, **kw) -> TekShiftWindow:
        win = TekShiftWindow(Settings(**kw), interactive=False, startup_checks=False, background_probe=False)
        win.open_path = win.open_url = lambda *_: None
        win.ffmpeg_text = lambda: WIN_FFMPEG
        real_info = win.about_info
        win.about_info = lambda: {**real_info(), "ffmpeg": WIN_FFMPEG, "settings": WIN_SETTINGS,
                                  "display": "3840×2160 at 150% · text 10 pt"}
        win.rebuild()                              # so Settings shows the Windows ffmpeg path too
        win.resize(w, h)
        win.show()
        pump(0.3)
        return win

    def run(win):
        win.start()
        while win.running:
            pump(0.1)
        pump(0.3)

    def windows_paths(win):
        win.out_dir = WIN_OUT
        win.refresh_pages()
        pump(0.2)

    def shot(win, name):
        pump(0.3)
        path = os.path.join(OUT, name + ".png")
        win.grab().save(path)
        print("wrote", path)

    os.makedirs(OUT, exist_ok=True)
    tracks = sorted(os.path.join(src, f) for f in os.listdir(src) if f.endswith(".flac"))

    # 1. Audio: three tracks to MP3 + FLAC with album tags, finished
    win = window(default_presets=["mp3_320", "flac_8"])
    win.add_paths(tracks)
    win.choose_out_dir(os.path.join(WORK, "out-audio"))
    win.choose_cover(os.path.join(WORK, "cover.jpg"))
    win.album.artist, win.album.album, win.album.year = "Napištu", "Ember Sessions", "2026"
    win.number_tracks()
    run(win)
    windows_paths(win)
    shot(win, "audio")

    # 3. Album tags (same window: tracks, cover, one lyrics box open)
    win.lyrics_open = {win.items[0].id}
    win.items[0].lyrics = "Morning light on the river,\nthe loom begins to sing."
    win.navigate("album")
    win.refresh_pages()
    win.pages["album"].cover_label.setText(WIN_OUT.replace("TekShift", "Ember Sessions") + "\\cover.jpg")
    shot(win, "album")

    # 6. About
    win.navigate("about")
    shot(win, "about")

    # 5. Settings: FFmpeg section
    win.open_settings("ffmpeg")
    shot(win, "settings")
    win.settings_panel.close_panel()
    win.close()

    # 2. Video: a clip sized for Discord (20 MB), finished
    win = window(mode="video", video_preset="discord_20")
    win.add_paths([os.path.join(src, "Grove gathering.webm")])
    win.choose_out_dir(os.path.join(WORK, "out-video"))
    run(win)
    windows_paths(win)
    shot(win, "video")
    win.close()

    # 4. Narrow window: the same page reflows instead of scrolling sideways
    win = window(900, 940, default_presets=["opus_160"])
    win.add_paths(tracks[:2])
    win.choose_out_dir(os.path.join(WORK, "out-narrow"))
    run(win)
    windows_paths(win)
    shot(win, "narrow")
    win.close()
    shutil.rmtree(WORK, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
