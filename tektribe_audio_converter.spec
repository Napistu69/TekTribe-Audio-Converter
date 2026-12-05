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

# One version for everything: tektribe_converter/__init__.py -> the exe's Windows version resource.
sys.path.insert(0, os.path.join(here, "tools"))
import version_info as _vi  # noqa: E402

_workpath = workpath          # injected by PyInstaller into the spec namespace
os.makedirs(_workpath, exist_ok=True)
version_file = os.path.join(_workpath, "version_info.generated.txt")
with open(version_file, "w", encoding="utf-8") as _fh:
    _fh.write(_vi.render())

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
    version=version_file if is_win else None,
    runtime_tmpdir=None,
)
