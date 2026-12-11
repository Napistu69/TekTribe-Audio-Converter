"""Shared set-up: offscreen Qt, real fonts on Windows, settings in a temporary folder (never your real ones),
real ffmpeg-made test media, and windows that are really freed after each test so the GUI suite stays fast.

ffmpeg: TEKSHIFT_TEST_FFMPEG if set, else the one TekShift would find (bundled folder, then PATH). The tests that
need it are skipped when there is none."""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["TEKSHIFT_LEGACY_CONFIG"] = ""          # before anything reads settings: never the real ones
if sys.platform == "win32":
    # Qt's offscreen mode on Windows only looks in its own (empty) font folder and falls back to a nameless wide
    # font, so layout tests would measure text no real screen shows. Use the Windows fonts (lesson from TekPad).
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    cfg.mkdir()
    monkeypatch.setenv("TEKSHIFT_CONFIG", str(cfg / "config.json"))
    monkeypatch.setenv("TEKSHIFT_LEGACY_CONFIG", "")
    yield cfg


def _find_ffmpeg():
    env = os.environ.get("TEKSHIFT_TEST_FFMPEG")
    if env:
        return env
    from tekshift import ffmpeg as ff
    return ff.locate().path


@pytest.fixture(scope="session")
def ffmpeg():
    path = _find_ffmpeg()
    if not path:
        pytest.skip("no ffmpeg on this computer")
    return path


@pytest.fixture(scope="session")
def ffprobe(ffmpeg):
    from tekshift.ffmpeg import ffprobe_for
    return ffprobe_for(ffmpeg)


def make(ffmpeg, *args):
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args], check=True,
                   capture_output=True, timeout=300)


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory, ffmpeg):
    """Test media made by ffmpeg once per run: audio in several formats, video in several codecs, cover art."""
    from PIL import Image
    from tekshift.ffmpeg import list_encoders
    d = tmp_path_factory.mktemp("media")
    make(ffmpeg, "-f", "lavfi", "-i", "sine=f=440:d=3", "-ac", "2", "-ar", "44100", "-c:a", "pcm_s16le",
         str(d / "01 First Song.wav"))
    make(ffmpeg, "-f", "lavfi", "-i", "sine=f=660:d=2", "-c:a", "flac", "-metadata", "title=Second Song",
         "-metadata", "track=2", str(d / "second.flac"))
    make(ffmpeg, "-f", "lavfi", "-i", "sine=f=220:d=2", "-c:a", "libmp3lame", "-b:a", "128k", str(d / "third.mp3"))
    enc = list_encoders(ffmpeg)
    h264 = "libx264" if "libx264" in enc else "libopenh264"
    make(ffmpeg, "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=4", "-f", "lavfi", "-i", "sine=f=330:d=4",
         "-c:v", h264, "-b:v", "3M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(d / "clip.mp4"))
    make(ffmpeg, "-f", "lavfi", "-i", "testsrc=s=640x360:r=25:d=3", "-f", "lavfi", "-i", "sine=f=500:d=3",
         "-c:v", "libvpx-vp9", "-c:a", "libopus", "-shortest", str(d / "clip_vp9.mkv"))
    make(ffmpeg, "-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=2", "-c:v", "libvpx-vp9", str(d / "silent.webm"))
    Image.new("RGB", (800, 800), (217, 164, 65)).save(d / "cover.jpg", quality=90)
    Image.new("RGB", (300, 300), (229, 87, 59)).save(d / "cover.png")
    (d / "notes.txt").write_text("not media")
    return d


@pytest.fixture(scope="session")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    a = QApplication.instance() or QApplication([])
    a.setStyle("Fusion")
    return a


def pump(secs: float = 0.1):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    end = time.monotonic() + secs
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def wait_for(cond, timeout: float = 120.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        pump(0.05)
        if cond():
            return True
    return False


def flush_deletes():
    """Really delete widgets queued with deleteLater() (processEvents() alone doesn't outside an event loop)."""
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def look(isolated_config, font_size=10, ui_scale=100, theme="tektribe"):
    from tekshift.gui.theme import Appearance, ThemeManager, set_manager
    set_manager(ThemeManager(Appearance(theme=theme, font_size=font_size, ui_scale=ui_scale),
                             isolated_config / "appearance.json"))


@pytest.fixture
def make_window(app, isolated_config, ffmpeg, monkeypatch):
    """make_window(width=1400, height=900, font_size=10, ui_scale=100, **settings). ffmpeg is the test one."""
    made = []
    monkeypatch.setenv("PATH", os.path.dirname(ffmpeg) + os.pathsep + os.environ.get("PATH", ""))

    def build(width=1400, height=900, font_size=10, ui_scale=100, **settings):
        from tekshift.gui.theme.wheel import install_wheel_router
        from tekshift.gui.window import TekShiftWindow
        from tekshift.settings import Settings
        look(isolated_config, font_size, ui_scale)
        s = Settings()
        for k, v in settings.items():
            setattr(s, k, v)
        win = TekShiftWindow(s, interactive=False, startup_checks=False, background_probe=False)
        win.opened, win.urls = [], []
        win.open_path = win.opened.append
        win.open_url = win.urls.append
        win.resize(width, height)
        win.show()
        install_wheel_router()
        pump(0.05)
        made.append(win)
        return win

    yield build
    import shiboken6
    for w in made:
        if not shiboken6.isValid(w):
            continue
        if w.runner is not None:
            w.runner.stop()
            wait_for(lambda: not w.running, 30)
        w.close()
        w.deleteLater()
    flush_deletes()
    pump(0.02)
    flush_deletes()
