# PyInstaller spec for TekShift: a one-folder build, dist\TekShift\TekShift.exe with its _internal\ folder.
#
#   pyinstaller tekshift.spec --noconfirm
#
# The LGPL ffmpeg is bundled when tools\fetch_ffmpeg.py has put it in vendor\ffmpeg\ (it lands in
# _internal\ffmpeg\, where TekShift looks first). Nothing GPL goes in: no mutagen, no GPL ffmpeg.
import os
import sys

here = os.path.abspath(SPECPATH)
sys.path.insert(0, os.path.join(here, "tools"))
import version_info as _vi  # noqa: E402

os.makedirs(workpath, exist_ok=True)          # workpath is injected by PyInstaller
version_file = os.path.join(workpath, "version_info.generated.txt")
with open(version_file, "w", encoding="utf-8") as fh:
    fh.write(_vi.render())

# Left out on purpose: GPL code (mutagen), things TekShift never uses (Tk, networking in Qt, PIL's Tk bridge),
# and heavy Qt parts. The update check uses Python's own urllib, so Qt's network module is not needed.
EXCLUDES = ["tkinter", "_tkinter", "mutagen", "PIL.ImageTk", "PIL._tkinter_finder",
            "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtWebEngineCore",
            "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtOpenGL", "PySide6.QtSvg",
            "numpy", "pytest", "unittest", "pydoc", "lib2to3", "setuptools", "pkg_resources"]
# Qt files that come along anyway but are not needed: the software OpenGL fallback (20 MB), the touch-screen
# input plug-in, and Qt's network library.
DROP_FILES = {"opengl32sw.dll", "qtuiotouchplugin.dll", "qt6network.dll"}

datas = [(os.path.join(here, "assets", "icon.png"), "assets"),
         (os.path.join(here, "assets", "icon.ico"), "assets"),
         (os.path.join(here, "LICENSE"), "."),
         (os.path.join(here, "NOTICE"), ".")]
vendor_ffmpeg = os.path.join(here, "vendor", "ffmpeg")
if os.path.isdir(vendor_ffmpeg):
    datas.append((vendor_ffmpeg, "ffmpeg"))

a = Analysis([os.path.join(here, "app.py")], pathex=[here], datas=datas, excludes=EXCLUDES, noarchive=False)
a.binaries = [b for b in a.binaries if os.path.basename(b[0]).lower() not in DROP_FILES]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="TekShift", console=False, upx=False,
          icon=os.path.join(here, "assets", "icon.ico"), version=version_file)
coll = COLLECT(exe, a.binaries, a.datas, name="TekShift", strip=False, upx=False)
