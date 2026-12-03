"""Output format presets. Each preset maps to a fixed, reviewable ffmpeg argument list."""
from __future__ import annotations

from dataclasses import dataclass, field

FAMILIES = ("M4A", "MP3", "Opus", "FLAC")


@dataclass(frozen=True)
class Preset:
    key: str            # stable id, e.g. "mp3_320"
    family: str         # one of FAMILIES
    label: str          # shown in the UI
    tag: str            # short suffix used when a family has more than one preset in a pass
    codec_args: tuple   # ffmpeg codec arguments
    containers: tuple   # allowed file extensions, first is default
    target_bps: int | None = None  # nominal bitrate for verification, None for VBR/lossless

    @property
    def default_ext(self) -> str:
        return self.containers[0]


PRESETS: dict[str, Preset] = {p.key: p for p in [
    # M4A (AAC-LC). +faststart moves the moov atom to the front for instant PWA / iOS Safari playback.
    Preset("m4a_320", "M4A", "AAC 320 kbps", "320k", ("-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart"), (".m4a",), 320_000),
    Preset("m4a_256", "M4A", "AAC 256 kbps", "256k", ("-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart"), (".m4a",), 256_000),
    Preset("m4a_192", "M4A", "AAC 192 kbps", "192k", ("-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"), (".m4a",), 192_000),
    # MP3 (LAME). ID3v2.3 is written by the tagger afterwards.
    Preset("mp3_320", "MP3", "320 kbps CBR", "320k", ("-c:a", "libmp3lame", "-b:a", "320k"), (".mp3",), 320_000),
    Preset("mp3_v0", "MP3", "V0 VBR", "V0", ("-c:a", "libmp3lame", "-q:a", "0"), (".mp3",), None),
    Preset("mp3_192", "MP3", "192 kbps CBR", "192k", ("-c:a", "libmp3lame", "-b:a", "192k"), (".mp3",), 192_000),
    # Opus (libopus, VBR). Container is user-selectable: .opus or .ogg.
    Preset("opus_128", "Opus", "128 kbps", "128k", ("-c:a", "libopus", "-b:a", "128k", "-vbr", "on"), (".opus", ".ogg"), 128_000),
    Preset("opus_160", "Opus", "160 kbps", "160k", ("-c:a", "libopus", "-b:a", "160k", "-vbr", "on"), (".opus", ".ogg"), 160_000),
    Preset("opus_192", "Opus", "192 kbps", "192k", ("-c:a", "libopus", "-b:a", "192k", "-vbr", "on"), (".opus", ".ogg"), 192_000),
    # FLAC lossless archival tier.
    Preset("flac_8", "FLAC", "Lossless (level 8)", "L8", ("-c:a", "flac", "-compression_level", "8"), (".flac",), None),
]}

FAMILY_PRESETS = {fam: [p for p in PRESETS.values() if p.family == fam] for fam in FAMILIES}


@dataclass(frozen=True)
class OutputSpec:
    """One requested output: a preset plus the container extension to write."""
    preset_key: str
    ext: str = ""

    @property
    def preset(self) -> Preset:
        return PRESETS[self.preset_key]

    @property
    def extension(self) -> str:
        ext = self.ext or self.preset.default_ext
        if ext not in self.preset.containers:
            raise ValueError(f"{ext} is not a valid container for {self.preset.key}")
        return ext
