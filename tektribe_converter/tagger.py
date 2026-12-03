"""Write tags and front-cover art into each container with mutagen.

MP3  -> ID3v2.3 (TIT2 TPE1 TALB TPE2 TYER/TDRC TCON TRCK COMM USLT APIC type 3)
M4A  -> MP4 atoms (\xa9nam \xa9ART \xa9alb aART \xa9day \xa9gen \xa9cmt trkn \xa9lyr covr)
FLAC -> Vorbis comments + native PICTURE block (type 3)
Opus -> Vorbis comments + base64 METADATA_BLOCK_PICTURE (RFC 7845 / FLAC picture, type 3)
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass

from .models import AlbumMeta, Track


@dataclass
class Cover:
    data: bytes
    mime: str
    width: int
    height: int
    depth: int


def load_cover(path: str, max_px: int | None = None) -> Cover:
    """Read a PNG/JPEG cover. Keeps the original bytes unless max_px asks for a downscale."""
    from PIL import Image

    with open(path, "rb") as fh:
        raw = fh.read()
    img = Image.open(io.BytesIO(raw))
    img.load()
    fmt = (img.format or "").upper()
    if fmt not in ("PNG", "JPEG"):
        raise ValueError("Cover art must be PNG or JPEG")
    if max_px and max(img.size) > max_px:
        img = img.convert("RGB")
        img.thumbnail((max_px, max_px), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90, optimize=True)
        raw, fmt = buf.getvalue(), "JPEG"
    depth = {"1": 1, "L": 8, "P": 8, "RGB": 24, "RGBA": 32, "LA": 16, "CMYK": 32}.get(img.mode, 24)
    return Cover(raw, "image/png" if fmt == "PNG" else "image/jpeg", img.size[0], img.size[1], depth)


def _flac_picture(cover: Cover):
    from mutagen.flac import Picture

    pic = Picture()
    pic.type = 3  # front cover
    pic.mime = cover.mime
    pic.desc = "Front Cover"
    pic.width, pic.height, pic.depth = cover.width, cover.height, cover.depth
    pic.data = cover.data
    return pic


def _vorbis_fields(album: AlbumMeta, track: Track, total: int) -> dict[str, str]:
    fields = {
        "TITLE": track.title, "ARTIST": album.artist, "ALBUM": album.album,
        "ALBUMARTIST": album.album_artist, "DATE": album.year, "GENRE": album.genre,
        "COMMENT": album.comment, "LYRICS": track.lyrics,
        "TRACKNUMBER": str(track.track_no) if track.track_no else "",
        "TRACKTOTAL": str(total) if track.track_no and total else "",
    }
    return {k: v for k, v in fields.items() if v}


def tag_mp3(path: str, album: AlbumMeta, track: Track, total: int, cover: Cover | None) -> None:
    from mutagen.id3 import APIC, COMM, ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, USLT

    tags = ID3()
    enc = 1  # UTF-16 with BOM: valid in ID3v2.3, safe for every Windows player
    pairs = [(TIT2, track.title), (TPE1, album.artist), (TALB, album.album),
             (TPE2, album.album_artist), (TDRC, album.year), (TCON, album.genre)]
    for frame, value in pairs:
        if value:
            tags.add(frame(encoding=enc, text=[value]))
    if track.track_no:
        tags.add(TRCK(encoding=enc, text=[f"{track.track_no}/{total}" if total else str(track.track_no)]))
    if album.comment:
        tags.add(COMM(encoding=enc, lang="eng", desc="", text=[album.comment]))
    if track.lyrics:
        tags.add(USLT(encoding=enc, lang="eng", desc="", text=track.lyrics))
    if cover:
        tags.add(APIC(encoding=0, mime=cover.mime, type=3, desc="", data=cover.data))
    # Convert v2.4-only frames (TDRC -> TYER) then write ID3v2.3. v1=0 drops any ID3v1 trailer.
    tags.update_to_v23()
    tags.save(path, v2_version=3, v1=0)


def tag_m4a(path: str, album: AlbumMeta, track: Track, total: int, cover: Cover | None) -> None:
    from mutagen.mp4 import MP4, MP4Cover

    mp4 = MP4(path)
    if mp4.tags is None:
        mp4.add_tags()
    mp4.tags.clear()
    atoms = {"\xa9nam": track.title, "\xa9ART": album.artist, "\xa9alb": album.album,
             "aART": album.album_artist, "\xa9day": album.year, "\xa9gen": album.genre,
             "\xa9cmt": album.comment, "\xa9lyr": track.lyrics}
    for key, value in atoms.items():
        if value:
            mp4.tags[key] = [value]
    if track.track_no:
        mp4.tags["trkn"] = [(track.track_no, total or 0)]
    if cover:
        fmt = MP4Cover.FORMAT_PNG if cover.mime == "image/png" else MP4Cover.FORMAT_JPEG
        mp4.tags["covr"] = [MP4Cover(cover.data, imageformat=fmt)]
    mp4.save()


def tag_flac(path: str, album: AlbumMeta, track: Track, total: int, cover: Cover | None) -> None:
    from mutagen.flac import FLAC

    flac = FLAC(path)
    if flac.tags is None:
        flac.add_tags()
    flac.tags.clear()
    for key, value in _vorbis_fields(album, track, total).items():
        flac.tags[key] = [value]
    flac.clear_pictures()
    if cover:
        flac.add_picture(_flac_picture(cover))
    flac.save()


def tag_opus(path: str, album: AlbumMeta, track: Track, total: int, cover: Cover | None) -> None:
    from mutagen.oggopus import OggOpus

    opus = OggOpus(path)
    opus.tags.clear()
    for key, value in _vorbis_fields(album, track, total).items():
        opus.tags[key] = [value]
    if cover:
        opus.tags["METADATA_BLOCK_PICTURE"] = [base64.b64encode(_flac_picture(cover).write()).decode("ascii")]
    opus.save()


TAGGERS = {"MP3": tag_mp3, "M4A": tag_m4a, "FLAC": tag_flac, "Opus": tag_opus}


def write_tags(family: str, path: str, album: AlbumMeta, track: Track, total: int, cover: Cover | None) -> None:
    TAGGERS[family](path, album, track, total, cover)
