"""Output presets. Each preset maps to a fixed, reviewable ffmpeg argument list.

Audio preset keys from TekTribe Audio Converter 1.1.x (m4a_256, mp3_320, opus_160, flac_8, ...) are kept, so
migrated settings keep working. Every encoder named here is in the LGPL ffmpeg build TekShift ships."""
from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------- audio
AUDIO_FAMILIES = ("M4A", "MP3", "Opus", "OGG", "FLAC", "ALAC", "WAV")
LOSSLESS = ("FLAC", "ALAC", "WAV")


@dataclass(frozen=True)
class AudioPreset:
    key: str            # stable id, e.g. "mp3_320"
    family: str         # one of AUDIO_FAMILIES
    label: str          # shown in the UI
    tag: str            # short suffix used when a family has more than one preset in a run
    codec_args: tuple   # ffmpeg codec arguments
    containers: tuple   # allowed file extensions, first is default
    target_bps: int | None = None   # nominal bitrate, None for VBR/lossless

    @property
    def default_ext(self) -> str:
        return self.containers[0]

    @property
    def lossless(self) -> bool:
        return self.family in LOSSLESS


AUDIO_PRESETS: dict[str, AudioPreset] = {p.key: p for p in [
    # AAC-LC in .m4a. +faststart puts the index first for instant playback on phones and the web.
    AudioPreset("m4a_320", "M4A", "AAC 320 kbps", "320k", ("-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart"), (".m4a",), 320_000),
    AudioPreset("m4a_256", "M4A", "AAC 256 kbps", "256k", ("-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart"), (".m4a",), 256_000),
    AudioPreset("m4a_192", "M4A", "AAC 192 kbps", "192k", ("-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"), (".m4a",), 192_000),
    AudioPreset("m4a_128", "M4A", "AAC 128 kbps", "128k", ("-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart"), (".m4a",), 128_000),
    # MP3 (LAME, LGPL).
    AudioPreset("mp3_320", "MP3", "320 kbps CBR", "320k", ("-c:a", "libmp3lame", "-b:a", "320k"), (".mp3",), 320_000),
    AudioPreset("mp3_v0", "MP3", "V0 VBR (~245 kbps)", "V0", ("-c:a", "libmp3lame", "-q:a", "0"), (".mp3",)),
    AudioPreset("mp3_v2", "MP3", "V2 VBR (~190 kbps)", "V2", ("-c:a", "libmp3lame", "-q:a", "2"), (".mp3",)),
    AudioPreset("mp3_192", "MP3", "192 kbps CBR", "192k", ("-c:a", "libmp3lame", "-b:a", "192k"), (".mp3",), 192_000),
    AudioPreset("mp3_128", "MP3", "128 kbps CBR", "128k", ("-c:a", "libmp3lame", "-b:a", "128k"), (".mp3",), 128_000),
    # Opus (BSD). Container is the user's pick: .opus or .ogg.
    AudioPreset("opus_96", "Opus", "96 kbps", "96k", ("-c:a", "libopus", "-b:a", "96k", "-vbr", "on"), (".opus", ".ogg"), 96_000),
    AudioPreset("opus_128", "Opus", "128 kbps", "128k", ("-c:a", "libopus", "-b:a", "128k", "-vbr", "on"), (".opus", ".ogg"), 128_000),
    AudioPreset("opus_160", "Opus", "160 kbps", "160k", ("-c:a", "libopus", "-b:a", "160k", "-vbr", "on"), (".opus", ".ogg"), 160_000),
    AudioPreset("opus_192", "Opus", "192 kbps", "192k", ("-c:a", "libopus", "-b:a", "192k", "-vbr", "on"), (".opus", ".ogg"), 192_000),
    # OGG Vorbis (BSD).
    AudioPreset("ogg_q5", "OGG", "Quality 5 (~160 kbps)", "q5", ("-c:a", "libvorbis", "-q:a", "5"), (".ogg",)),
    AudioPreset("ogg_q7", "OGG", "Quality 7 (~224 kbps)", "q7", ("-c:a", "libvorbis", "-q:a", "7"), (".ogg",)),
    # Lossless.
    AudioPreset("flac_8", "FLAC", "Level 8 (smallest)", "L8", ("-c:a", "flac", "-compression_level", "8"), (".flac",)),
    AudioPreset("flac_5", "FLAC", "Level 5 (faster)", "L5", ("-c:a", "flac", "-compression_level", "5"), (".flac",)),
    AudioPreset("alac", "ALAC", "Apple Lossless", "ALAC", ("-c:a", "alac"), (".m4a",)),
    AudioPreset("wav", "WAV", "WAV (PCM)", "PCM", ("-c:a", "pcm_s16le"), (".wav",)),
]}

FAMILY_PRESETS = {fam: [p for p in AUDIO_PRESETS.values() if p.family == fam] for fam in AUDIO_FAMILIES}
FAMILY_LABELS = {"M4A": "M4A (AAC)", "MP3": "MP3", "Opus": "Opus", "OGG": "OGG Vorbis", "FLAC": "FLAC",
                 "ALAC": "ALAC (Apple Lossless)", "WAV": "WAV"}
# What each family can carry. WAV keeps only basic INFO text (no cover, no lyrics).
FAMILY_COVER = {"M4A": True, "MP3": True, "Opus": True, "OGG": True, "FLAC": True, "ALAC": True, "WAV": False}
FAMILY_MUXER = {"M4A": "ipod", "MP3": "mp3", "FLAC": "flac", "ALAC": "ipod", "WAV": "wav", "OGG": "ogg"}

SAMPLE_RATES = (0, 44100, 48000, 96000)        # 0 = keep
CHANNELS = (0, 2, 1)                           # 0 = keep
BIT_DEPTHS = (0, 16, 24)                       # lossless only; 0 = keep (16 for WAV)
LOUDNESS = {"off": None, "streaming": (-14.0, -1.0, 11.0), "podcast": (-16.0, -1.5, 11.0),
            "ebu": (-23.0, -1.0, 15.0)}       # name -> (integrated LUFS, true peak dBTP, loudness range)
LOUDNESS_LABELS = {"off": "Off", "streaming": "Streaming (-14 LUFS)", "podcast": "Podcast (-16 LUFS)",
                   "ebu": "Broadcast (-23 LUFS)"}

# What a drop-down shows when the window is too narrow for the full words (very large text, small window).
SHORT_LABELS = {
    "AAC 320 kbps": "320k", "AAC 256 kbps": "256k", "AAC 192 kbps": "192k", "AAC 128 kbps": "128k",
    "320 kbps CBR": "320k", "V0 VBR (~245 kbps)": "V0", "V2 VBR (~190 kbps)": "V2", "192 kbps CBR": "192k",
    "128 kbps CBR": "128k", "96 kbps": "96k", "128 kbps": "128k", "160 kbps": "160k", "192 kbps": "192k",
    "Quality 5 (~160 kbps)": "Q5", "Quality 7 (~224 kbps)": "Q7", "Level 8 (smallest)": "Level 8",
    "Level 5 (faster)": "Level 5",
    "General MP4 1080p": "MP4 1080p", "General MP4 720p": "MP4 720p", "Web / Share": "Web", "WebM (VP9 + Opus)": "WebM",
    "MKV AV1 (SVT-AV1)": "MKV AV1", "Discord 20 MB": "Discord 20", "Discord 8 MB (old)": "Discord 8",
    "Rewrap to MP4": "Rewrap MP4", "Rewrap to MKV": "Rewrap MKV", "Extract audio": "Audio only",
    "Automatic (bundled first)": "Automatic", "A GPL one I added": "My GPL", "One I picked": "Picked",
    "Graphics card first": "GPU first", "When more than one format": "Auto", "Keep original": "Keep",
    "Shrink to 1400 px": "1400 px", "Shrink to 1000 px": "1000 px", "Shrink to 600 px": "600 px",
    "Streaming (-14 LUFS)": "-14 LUFS", "Podcast (-16 LUFS)": "-16 LUFS", "Broadcast (-23 LUFS)": "-23 LUFS",
}


@dataclass(frozen=True)
class OutputSpec:
    """One requested audio output: a preset plus the container extension to write."""
    preset_key: str
    ext: str = ""

    @property
    def preset(self) -> AudioPreset:
        return AUDIO_PRESETS[self.preset_key]

    @property
    def extension(self) -> str:
        ext = self.ext or self.preset.default_ext
        if ext not in self.preset.containers:
            raise ValueError(f"{ext} is not a valid container for {self.preset.key}")
        return ext


# ---------------------------------------------------------------- video
QUALITIES = ("small", "balanced", "high")
QUALITY_LABELS = {"small": "Small", "balanced": "Balanced", "high": "High"}


@dataclass(frozen=True)
class VideoPreset:
    key: str
    label: str
    hint: str
    container: str            # mp4, mkv, webm, mov, or "audio" for extract-audio copy
    kind: str = "encode"      # encode | remux | extract
    codec: str = "h264"       # h264 | vp9 | av1
    max_short_side: int = 0   # 0 = keep; never upscales
    target_mb: float = 0.0    # > 0 = aim for this file size
    audio_kbps: int = 160
    suffix: str = ""          # added to the file name, e.g. "Discord 20MB"


VIDEO_PRESETS: dict[str, VideoPreset] = {p.key: p for p in [
    VideoPreset("mp4_1080", "General MP4 1080p", "H.264 + AAC, plays everywhere. Never upscales.", "mp4",
                max_short_side=1080, audio_kbps=192),
    VideoPreset("mp4_720", "General MP4 720p", "H.264 + AAC at 720p. Smaller files.", "mp4",
                max_short_side=720, audio_kbps=160, suffix="720p"),
    VideoPreset("web_share", "Web / Share", "MP4 720p, fast-start for websites and chats.", "mp4",
                max_short_side=720, audio_kbps=128, suffix="web"),
    VideoPreset("webm_vp9", "WebM (VP9 + Opus)", "Open web format. Slower to encode.", "webm", codec="vp9",
                max_short_side=1080, audio_kbps=128),
    VideoPreset("mkv_av1", "MKV AV1 (SVT-AV1)", "Smallest files at good quality. Newer players only.", "mkv",
                codec="av1", audio_kbps=160),
    VideoPreset("discord_20", "Discord 20 MB", "Fits Discord's free upload limit (20 MB since August 2026).", "mp4",
                max_short_side=1080, target_mb=20, audio_kbps=96, suffix="Discord 20MB"),
    VideoPreset("discord_8", "Discord 8 MB (old)", "The old 8 MB limit, for older servers and bots.", "mp4",
                max_short_side=720, target_mb=8, audio_kbps=64, suffix="Discord 8MB"),
    VideoPreset("remux_mp4", "Rewrap to MP4", "Changes the container only. Instant, no quality loss.",
                "mp4", kind="remux"),
    VideoPreset("remux_mkv", "Rewrap to MKV", "Keeps every track. Instant, no quality loss.",
                "mkv", kind="remux"),
    VideoPreset("extract_audio", "Extract audio", "Saves the soundtrack as it is. Use Audio mode to "
                "convert it to MP3, FLAC and so on.", "audio", kind="extract"),
]}

# Codecs each container accepts as-is (for rewrap checks).
REMUX_OK = {
    "mp4": {"video": {"h264", "hevc", "av1", "vp9", "mpeg4", "mjpeg"}, "audio": {"aac", "mp3", "alac", "ac3", "eac3", "opus", "flac"}},
    "mkv": {"video": None, "audio": None},      # None = anything
    "webm": {"video": {"vp8", "vp9", "av1"}, "audio": {"opus", "vorbis"}},
    "mov": {"video": {"h264", "hevc", "mpeg4", "mjpeg", "prores"}, "audio": {"aac", "mp3", "alac", "pcm_s16le", "pcm_s24le"}},
}
VIDEO_MUXER = {"mp4": "mp4", "mkv": "matroska", "webm": "webm", "mov": "mov"}
# Extract audio without re-encoding: source codec -> (extension, muxer)
EXTRACT_COPY = {"aac": (".m4a", "ipod"), "alac": (".m4a", "ipod"), "mp3": (".mp3", "mp3"), "opus": (".opus", "opus"),
                "vorbis": (".ogg", "ogg"), "flac": (".flac", "flac"), "pcm_s16le": (".wav", "wav"),
                "pcm_s24le": (".wav", "wav")}
EXTRACT_FALLBACK = (".mka", "matroska")
