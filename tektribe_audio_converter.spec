# PyInstaller spec for TekTribe Audio Converter & Tagger.
#
#   pyinstaller --noconfirm --clean tektribe_audio_converter.spec
#
# ffmpeg bundling (optional):
#   set TT_FFMPEG_INSIDE=C:\path\to\ffmpeg.exe   -> ffmpeg.exe is packed INSIDE the one-file .exe
#                                                   (unpacked to %TEMP%\_MEIxxxx at launch).
#   Leave it unset to ship ffmpeg.exe BESIDE the .exe instead (build_windows.ps1 -FfmpegMode beside),
#   or rely on a saved path / PATH. The app finds ffmpeg in that order at runtime.
import os
import sys

block_cipher = None
here = os.path.abspath(SPECPATH)
is_win = sys.platform.startswith("win")

binaries = []
inside = os.environ.get("TT_FFMPEG_INSIDE", "").strip()
if inside:
    if not os.path.isfile(inside):
        raise SystemExit(f"TT_FFMPEG_INSIDE points to a missing file: {inside}")
    binaries.append((inside, "."))

a = Analysis(
    [os.path.join(here, "app.py")],
    pathex=[here],
    binaries=binaries,
    datas=[(os.path.join(here, "assets", "icon.png"), "assets")],
    hiddenimports=["PIL._tkinter_finder"],
    excludes=["numpy", "scipy", "pandas", "matplotlib", "PyQt5", "PyQt6", "PySide2", "PySide6",
              "IPython", "pytest", "unittest", "pydoc", "test", "lib2to3", "setuptools", "pkg_resources"],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="TekTribeAudioConverter",
    console=False,               # GUI app, no console window
    upx=False,                   # UPX-packed exes trip far more antivirus false positives
    icon=os.path.join(here, "assets", "icon.ico") if is_win else None,
    version=os.path.join(here, "version_info.txt") if is_win else None,
    runtime_tmpdir=None,
)
