"""What TekShift knows about each dropped file: kind (audio / video), duration, codecs, size, tags. All read with
ffprobe (read-only). Per-track album fields (title, track number, lyrics) live here too, carried over from 1.1.x."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from itertools import count

from .ffmpeg import FFmpegError, ffprobe_for, probe_json

AUDIO_EXTS = (".wav", ".wave", ".flac", ".aif", ".aiff", ".aifc", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus",
              ".wma", ".alac", ".ape", ".wv", ".mka", ".ac3", ".dts", ".caf", ".amr", ".mpc", ".tta")
VIDEO_EXTS = (".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".wmv", ".flv", ".mpg", ".mpeg", ".ts", ".mts",
              ".m2ts", ".3gp", ".ogv", ".vob", ".asf", ".gif", ".divx", ".f4v")
MEDIA_EXTS = AUDIO_EXTS + VIDEO_EXTS

_ids = count(1)
_NUMBERED = re.compile(r"^\s*(\d{1,3})(?:\s*[-._)]\s*|\s+)(.+)$")


@dataclass
class MediaItem:
    source: str                    # absolute path; never opened for writing
    id: int = field(default_factory=lambda: next(_ids))
    kind: str = "unknown"          # audio | video | unknown
    duration: float = 0.0
    vcodec: str = ""
    acodec: str = ""
    width: int = 0
    height: int = 0
    fps: float = 0.0
    rotation: int = 0
    sample_rate: int = 0
    channels: int = 0
    bits: int = 0
    audio_streams: int = 0
    has_cover: bool = False
    size: int = 0
    tags: dict = field(default_factory=dict)
    error: str = ""
    # album fields (Audio mode, Album panel)
    title: str = ""
    track_no: int = 0
    lyrics: str = ""

    @property
    def filename(self) -> str:
        return os.path.basename(self.source)

    @property
    def stem(self) -> str:
        return os.path.splitext(self.filename)[0]

    @property
    def has_audio(self) -> bool:
        return self.audio_streams > 0

    @property
    def display_size(self) -> tuple[int, int]:
        """Width x height as it plays (90/270 degree rotation swaps them)."""
        if self.rotation % 180:
            return self.height, self.width
        return self.width, self.height

    def summary(self) -> str:
        parts = []
        if self.kind == "video":
            w, h = self.display_size
            if w and h:
                parts.append(f"{w}×{h}")
            if self.vcodec:
                parts.append(self.vcodec.upper().replace("H264", "H.264").replace("HEVC", "HEVC"))
            if self.fps:
                parts.append(f"{self.fps:.3g} fps")
        if self.acodec:
            a = self.acodec.upper()
            if self.sample_rate:
                a += f" {self.sample_rate / 1000:g} kHz"
            parts.append(a)
        elif self.kind == "video":
            parts.append("no sound")
        return " · ".join(parts)


def _fps(rate: str) -> float:
    try:
        num, _, den = (rate or "0/1").partition("/")
        n, d = float(num), float(den or 1)
        return round(n / d, 3) if d else 0.0
    except ValueError:
        return 0.0


def from_probe(path: str, data: dict) -> MediaItem:
    item = MediaItem(source=os.path.abspath(path))
    try:
        item.size = os.path.getsize(path)
    except OSError:
        pass
    fmt = data.get("format") or {}
    try:
        item.duration = float(fmt.get("duration") or 0.0)
    except (TypeError, ValueError):
        item.duration = 0.0
    item.tags = {str(k).lower(): str(v) for k, v in (fmt.get("tags") or {}).items()}
    for s in data.get("streams") or []:
        ctype, codec = s.get("codec_type"), str(s.get("codec_name") or "")
        if ctype == "video":
            if (s.get("disposition") or {}).get("attached_pic"):        # cover art, not a picture track
                item.has_cover = True
                continue
            if not item.vcodec:
                item.vcodec = codec
                item.width = int(s.get("width") or 0)
                item.height = int(s.get("height") or 0)
                item.fps = _fps(s.get("r_frame_rate"))
                for sd in s.get("side_data_list") or []:
                    if "rotation" in sd:
                        try:
                            item.rotation = int(abs(float(sd["rotation"]))) % 360
                        except (TypeError, ValueError):
                            pass
        elif ctype == "audio":
            item.audio_streams += 1
            if item.audio_streams == 1:          # Ogg (Opus/Vorbis) keeps its tags on the audio stream
                for k, v in (s.get("tags") or {}).items():
                    item.tags.setdefault(str(k).lower(), str(v))
            if not item.acodec:
                item.acodec = codec
                item.sample_rate = int(s.get("sample_rate") or 0)
                item.channels = int(s.get("channels") or 0)
                bits = s.get("bits_per_raw_sample") or s.get("bits_per_sample") or 0
                try:
                    item.bits = int(bits)
                except (TypeError, ValueError):
                    item.bits = 0
    if item.vcodec:
        item.kind = "video"
    elif item.acodec:
        item.kind = "audio"
    else:
        item.error = "No audio or video found in this file."
    tr = item.tags.get("track", "")
    try:
        item.track_no = int(tr.split("/")[0]) if tr else 0
    except ValueError:
        item.track_no = 0
    item.title = item.tags.get("title") or ""
    if not item.title:
        m = _NUMBERED.match(item.stem)          # "01 - Song" / "01. Song" / "01 Song" -> track 1, "Song"
        if m and m.group(2).strip():
            item.title = m.group(2).strip()
            item.track_no = item.track_no or int(m.group(1))
        else:
            item.title = item.stem
    item.lyrics = item.tags.get("lyrics", "") or next((v for k, v in item.tags.items() if k.startswith("lyrics")), "")
    return item


def probe(ffmpeg: str, path: str) -> MediaItem:
    try:
        return from_probe(path, probe_json(ffprobe_for(ffmpeg), path))
    except FFmpegError as exc:
        item = MediaItem(source=os.path.abspath(path), title=os.path.splitext(os.path.basename(path))[0])
        item.error = str(exc).splitlines()[0] if str(exc) else "Could not read this file."
        return item


def expand(paths: list[str], recursive: bool = True) -> list[str]:
    """Files as given, plus media files inside dropped folders (sorted, read-only). Duplicates removed."""
    out, seen = [], set()

    def add(p):
        n = os.path.normcase(os.path.realpath(p))
        if n not in seen:
            seen.add(n)
            out.append(os.path.abspath(p))

    for p in paths:
        if os.path.isdir(p):
            walker = os.walk(p) if recursive else [(p, [], os.listdir(p))]
            for root, dirs, files in walker:
                dirs.sort(key=str.lower)
                for name in sorted(files, key=str.lower):
                    if name.lower().endswith(MEDIA_EXTS):
                        add(os.path.join(root, name))
        elif os.path.isfile(p):
            add(p)
    return out


def fmt_duration(seconds: float) -> str:
    seconds = max(0.0, seconds or 0.0)
    m, s = divmod(int(round(seconds)), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{n} B"
