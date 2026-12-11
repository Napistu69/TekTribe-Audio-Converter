"""Album tags, cover art and lyrics, written by ffmpeg itself while it encodes. No mutagen (GPL): the shipped app
carries no GPL code.

How each family gets its tags (verified with ffprobe on the LGPL ffmpeg build):
  MP3        ID3v2.3 text frames, USLT lyrics, APIC front cover (type 3)  <- cover is a 2nd input, attached_pic
  M4A, ALAC  MP4 atoms (©nam ©ART aART ©alb ©day ©gen ©cmt trkn ©lyr) + covr
  FLAC       Vorbis comments + native PICTURE block (type 3)
  Opus, OGG  Vorbis comments + METADATA_BLOCK_PICTURE (base64 FLAC picture block). The Ogg muxers refuse a picture
             stream, so the cover goes in as a tag.
  WAV        RIFF INFO text only (title, artist, album, date, genre, comment); no cover, no lyrics.

Text tags go to ffmpeg through an FFMETADATA file, not the command line: a big cover as base64 would overflow the
Windows command-line limit (32 767 characters), and lyrics keep their line breaks."""
from __future__ import annotations

import base64
import io
import os
import struct
from dataclasses import dataclass


@dataclass
class AlbumMeta:
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    year: str = ""
    genre: str = ""
    comment: str = ""
    cover_path: str = ""              # PNG or JPEG, read-only
    cover_max_px: int | None = None   # None keeps the original image bytes

    def is_empty(self) -> bool:
        return not any((self.artist, self.album, self.album_artist, self.year, self.genre, self.comment,
                        self.cover_path))


@dataclass
class TrackMeta:
    title: str = ""
    track_no: int = 0
    lyrics: str = ""


@dataclass
class Cover:
    data: bytes
    mime: str
    width: int
    height: int
    depth: int

    @property
    def ext(self) -> str:
        return ".png" if self.mime == "image/png" else ".jpg"


COVER_SIZES = (0, 1400, 1000, 600)      # 0 = keep the original picture


def load_cover(path: str, max_px: int | None = None) -> Cover:
    """Read a PNG/JPEG cover (read-only). Keeps the original bytes unless max_px asks for a downscale."""
    from PIL import Image

    with open(path, "rb") as fh:
        raw = fh.read()
    img = Image.open(io.BytesIO(raw))
    img.load()
    fmt = (img.format or "").upper()
    if fmt not in ("PNG", "JPEG"):
        raise ValueError("Cover art must be a PNG or JPEG picture.")
    if max_px and max(img.size) > max_px:
        img = img.convert("RGB")
        img.thumbnail((max_px, max_px), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90, optimize=True)
        raw, fmt = buf.getvalue(), "JPEG"
    depth = {"1": 1, "L": 8, "P": 8, "RGB": 24, "RGBA": 32, "LA": 16, "CMYK": 32}.get(img.mode, 24)
    return Cover(raw, "image/png" if fmt == "PNG" else "image/jpeg", img.size[0], img.size[1], depth)


def flac_picture_block(cover: Cover, desc: str = "Front Cover") -> bytes:
    """A FLAC METADATA_BLOCK_PICTURE body (type 3 = front cover), as Ogg Vorbis/Opus comments carry it."""
    mime, d = cover.mime.encode("ascii"), desc.encode("utf-8")
    return (struct.pack(">I", 3) + struct.pack(">I", len(mime)) + mime + struct.pack(">I", len(d)) + d
            + struct.pack(">IIII", cover.width, cover.height, cover.depth, 0)
            + struct.pack(">I", len(cover.data)) + cover.data)


def text_fields(family: str, album: AlbumMeta, track: TrackMeta, total: int) -> dict[str, str]:
    """Tag name -> value for one output (ffmpeg's generic names; the muxer turns them into ID3 / MP4 / Vorbis)."""
    vorbis = family in ("FLAC", "Opus", "OGG")
    f = {"title": track.title, "artist": album.artist, "album": album.album, "album_artist": album.album_artist,
         "date": album.year, "genre": album.genre, "comment": album.comment}
    if track.track_no:
        if vorbis:
            f["track"] = str(track.track_no)
            if total:
                f["TRACKTOTAL"] = str(total)
        else:
            f["track"] = f"{track.track_no}/{total}" if total else str(track.track_no)
    if track.lyrics and family != "WAV":
        f["lyrics"] = track.lyrics
    if family == "WAV":
        f.pop("album_artist", None)
    return {k: v for k, v in f.items() if v}


def _escape(value: str) -> str:
    """FFMETADATA escaping: '=', ';', '#', '\\' and newlines get a backslash."""
    out = []
    for ch in value.replace("\r\n", "\n").replace("\r", "\n"):
        out.append("\\" + ch if ch in "=;#\\\n" else ch)
    return "".join(out)


def write_ffmetadata(path: str, fields: dict[str, str]) -> str:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(";FFMETADATA1\n")
        for k, v in fields.items():
            fh.write(f"{_escape(k)}={_escape(v)}\n")
    return path


@dataclass
class TagPlan:
    """Extra ffmpeg inputs and output options that put tags and the cover into one output."""
    inputs: list[tuple[str, str | None]]      # (path, demuxer) after the source input
    map_args: list[str]
    out_args: list[str]


def plan_tags(family: str, work_dir: str, name: str, album: AlbumMeta | None, track: TrackMeta | None, total: int,
              cover: Cover | None, keep_source: bool, strip: bool, source_cover: bool = False) -> TagPlan:
    """Album tags (album given), the source's own tags (keep_source), or none (strip). Input 0 is the source."""
    inputs: list[tuple[str, str | None]] = []
    maps: list[str] = []
    out: list[str] = []
    if album is not None and track is not None:
        fields = text_fields(family, album, track, total)
        if cover is not None and family in ("Opus", "OGG"):
            fields["METADATA_BLOCK_PICTURE"] = base64.b64encode(flac_picture_block(cover)).decode("ascii")
        meta = write_ffmetadata(os.path.join(work_dir, f"{name}.ffmeta"), fields)
        inputs.append((meta, "ffmetadata"))
        out += ["-map_metadata", "1"]
        if cover is not None and family in ("MP3", "M4A", "ALAC", "FLAC"):
            pic = os.path.join(work_dir, f"{name}-cover{cover.ext}")
            with open(pic, "wb") as fh:
                fh.write(cover.data)
            inputs.append((pic, None))
            maps += ["-map", "2:v:0"]
            out += ["-c:v", "copy", "-disposition:v:0", "attached_pic",
                    "-metadata:s:v:0", "title=Album cover", "-metadata:s:v:0", "comment=Cover (front)"]
    elif strip:
        out += ["-map_metadata", "-1"]
    elif keep_source:
        out += ["-map_metadata", "0"]
        if source_cover and family in ("MP3", "M4A", "ALAC", "FLAC"):
            maps += ["-map", "0:v:0?"]          # carry the source's own cover picture across
            out += ["-c:v", "copy", "-disposition:v:0", "attached_pic"]
    else:
        out += ["-map_metadata", "-1"]
    if family == "MP3":
        out += ["-id3v2_version", "3", "-write_id3v1", "0"]
    return TagPlan(inputs, maps, out)
