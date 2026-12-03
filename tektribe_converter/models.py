"""Data model: album-level metadata, per-track metadata, source info."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

AUDIO_INPUT_EXTS = (".wav", ".wave", ".flac", ".aif", ".aiff", ".aifc")


@dataclass
class AlbumMeta:
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    year: str = ""
    genre: str = ""
    comment: str = ""
    cover_path: str = ""          # PNG or JPEG, read-only
    cover_max_px: int | None = None  # None keeps the original image bytes


@dataclass
class Track:
    source: str                   # absolute path to the master, never modified
    title: str = ""
    track_no: int = 0
    lyrics: str = ""
    duration: float = 0.0
    sample_rate: int = 0
    channels: int = 0
    bits: int = 0

    @property
    def filename(self) -> str:
        return os.path.basename(self.source)


def probe_source(path: str) -> Track:
    """Read duration / rate from the file header with mutagen (read-only open)."""
    import mutagen

    track = Track(source=os.path.abspath(path), title=os.path.splitext(os.path.basename(path))[0])
    try:
        info = mutagen.File(path).info  # opens read-only
        track.duration = float(getattr(info, "length", 0.0) or 0.0)
        track.sample_rate = int(getattr(info, "sample_rate", 0) or 0)
        track.channels = int(getattr(info, "channels", 0) or 0)
        track.bits = int(getattr(info, "bits_per_sample", 0) or 0)
    except Exception:
        pass
    return track


def scan_folder(folder: str) -> list[str]:
    """List audio masters in a folder (non-recursive, read-only)."""
    out = []
    for name in sorted(os.listdir(folder), key=str.lower):
        full = os.path.join(folder, name)
        if os.path.isfile(full) and name.lower().endswith(AUDIO_INPUT_EXTS):
            out.append(os.path.abspath(full))
    return out


def fmt_duration(seconds: float) -> str:
    seconds = max(0.0, seconds)
    m, s = divmod(int(round(seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
