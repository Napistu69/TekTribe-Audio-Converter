"""Find ffmpeg without any network access.

Search order:
  1. Bundled: inside the PyInstaller one-file bundle (sys._MEIPASS) or beside the .exe / app.
  2. Saved path in config.json (set by the "Locate ffmpeg.exe" button).
  3. System PATH.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass

from . import config

EXE = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"


def no_window_flags() -> int:
    """Stop a console window flashing up for every ffmpeg call on Windows."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


@dataclass
class FfmpegInfo:
    path: str | None
    source: str          # "bundled", "beside app", "config", "PATH", or "missing"
    version: str = ""

    @property
    def ok(self) -> bool:
        return self.path is not None


def _candidates_bundled():
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        yield os.path.join(meipass, EXE), "bundled"
        yield os.path.join(meipass, "ffmpeg", EXE), "bundled"
    base = config.app_dir()
    yield os.path.join(base, EXE), "beside app"
    yield os.path.join(base, "ffmpeg", EXE), "beside app"
    yield os.path.join(base, "ffmpeg", "bin", EXE), "beside app"


def probe_version(path: str) -> str | None:
    try:
        out = subprocess.run([path, "-hide_banner", "-version"], capture_output=True, text=True,
                             timeout=10, creationflags=no_window_flags())
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    first = (out.stdout or "").splitlines()[:1]
    return first[0] if first else "ffmpeg"


def locate() -> FfmpegInfo:
    for path, source in _candidates_bundled():
        if os.path.isfile(path):
            ver = probe_version(path)
            if ver:
                return FfmpegInfo(path, source, ver)
    saved = config.load().get("ffmpeg_path")
    if saved and os.path.isfile(saved):
        ver = probe_version(saved)
        if ver:
            return FfmpegInfo(saved, "config", ver)
    on_path = shutil.which("ffmpeg")
    if on_path:
        ver = probe_version(on_path)
        if ver:
            return FfmpegInfo(on_path, "PATH", ver)
    return FfmpegInfo(None, "missing")


def remember(path: str) -> FfmpegInfo:
    """Validate a user-picked ffmpeg and save it to config.json."""
    ver = probe_version(path)
    if not ver:
        raise ValueError(f"{path} did not run as ffmpeg")
    config.update(ffmpeg_path=os.path.abspath(path))
    return FfmpegInfo(os.path.abspath(path), "config", ver)


MISSING_HELP = (
    "ffmpeg was not found.\n\n"
    "Offline fix: copy ffmpeg.exe (from any ffmpeg Windows build you already have, "
    "e.g. the 'bin' folder of a gyan.dev or BtbN release zip) next to this app, "
    "or click 'Locate ffmpeg.exe' and pick it. The path is saved in config.json. "
    "The app never downloads anything."
)
