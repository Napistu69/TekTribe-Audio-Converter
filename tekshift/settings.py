"""TekShift's settings (config.json, see config.py). The look lives in the glass kit's appearance.json.

Upgrading from TekTribe Audio Converter 1.1.x: settings_from_legacy() maps the old keys once; the old file is only
read. legacy_look() hands the old font, text size, screen scale, theme and custom colours to appearance.json."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from . import config
from .presets import AUDIO_PRESETS, LOUDNESS, QUALITIES, VIDEO_PRESETS

DEFAULT_PRESET_KEYS = ["m4a_256", "mp3_320", "opus_160", "flac_8"]     # same defaults as 1.1.x
NAME_PATTERN_KEYS = ("nn_title", "title", "source")
SUBFOLDER_CHOICES = ("auto", "always", "never")
TAG_MODES = ("album", "keep", "strip")
MODES = ("audio", "video")
FFMPEG_VARIANTS = ("auto", "custom", "gpl")
HARDWARE = ("auto", "cpu")
LEGACY_DEFAULT_THEME = "emerald"      # 1.1.x's default; only a deliberate choice is carried over
LEGACY_DEFAULT_FONT = 9


@dataclass
class Settings:
    # conversion / output
    mode: str = "audio"
    smart_mode: bool = True                  # switch Audio/Video by what you add
    default_output_dir: str = ""
    name_pattern: str = "nn_title"
    subfolders: str = "auto"
    open_output_when_done: bool = False
    default_presets: list = field(default_factory=lambda: list(DEFAULT_PRESET_KEYS))
    default_opus_ext: str = ".opus"
    tags_mode: str = "album"
    sample_rate: int = 0
    channels: int = 0
    bit_depth: int = 0
    loudness: str = "off"
    cover_max_px: int = 0
    video_preset: str = "mp4_1080"
    video_quality: str = "balanced"
    strip_metadata: bool = False
    # ffmpeg
    ffmpeg_variant: str = "auto"
    ffmpeg_custom: str = ""
    hardware: str = "auto"
    # updates (off by default: the app is offline unless you ask)
    check_updates_on_start: bool = False
    # window
    window_zoomed: bool = False
    migrated_from: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw) -> "Settings":
        """Tolerant loader: a wrong type or unknown value falls back to the default for that field."""
        d = cls()
        raw = raw if isinstance(raw, dict) else {}

        def pick(key, allowed):
            v = raw.get(key)
            if v in allowed:
                setattr(d, key, v)

        def text(key):
            v = raw.get(key)
            if isinstance(v, str):
                setattr(d, key, v.strip())

        def flag(key):
            v = raw.get(key)
            if isinstance(v, bool):
                setattr(d, key, v)

        def number(key, allowed):
            v = raw.get(key)
            if isinstance(v, int) and not isinstance(v, bool) and v in allowed:
                setattr(d, key, v)

        pick("mode", MODES)
        pick("name_pattern", NAME_PATTERN_KEYS)
        pick("subfolders", SUBFOLDER_CHOICES)
        pick("default_opus_ext", (".opus", ".ogg"))
        pick("tags_mode", TAG_MODES)
        pick("loudness", tuple(LOUDNESS))
        pick("video_preset", tuple(VIDEO_PRESETS))
        pick("video_quality", QUALITIES)
        pick("ffmpeg_variant", FFMPEG_VARIANTS)
        pick("hardware", HARDWARE)
        for key in ("default_output_dir", "ffmpeg_custom", "migrated_from"):
            text(key)
        for key in ("smart_mode", "open_output_when_done", "strip_metadata", "check_updates_on_start", "window_zoomed"):
            flag(key)
        number("sample_rate", (0, 44100, 48000, 96000))
        number("channels", (0, 1, 2))
        number("bit_depth", (0, 16, 24))
        number("cover_max_px", (0, 600, 1000, 1400))
        presets = raw.get("default_presets")
        if isinstance(presets, list):
            keys = [k for k in presets if isinstance(k, str) and k in AUDIO_PRESETS]
            if keys:
                d.default_presets = list(dict.fromkeys(keys))
        return d

    @classmethod
    def load(cls) -> "Settings":
        data = config.load()
        if data:
            return cls.from_dict(data.get("settings", data))
        old, path = config.legacy()
        s = settings_from_legacy(old) if old else cls()
        if old:
            s.migrated_from = path
            try:
                s.save()                  # seed once; the old file stays exactly as it was
            except OSError:
                pass
        return s

    def save(self) -> None:
        data = config.load()
        data["settings"] = self.to_dict()
        config.save(data)


def settings_from_legacy(old: dict) -> Settings:
    """TekTribe Audio Converter 1.1.x config.json -> TekShift settings."""
    s = old.get("settings") if isinstance(old.get("settings"), dict) else {}
    raw = {k: s[k] for k in ("default_output_dir", "default_presets", "default_opus_ext", "open_output_when_done")
           if k in s}
    if isinstance(s.get("check_updates_on_startup"), bool):
        raw["check_updates_on_start"] = s["check_updates_on_startup"]
    if isinstance(s.get("window_zoomed"), bool):
        raw["window_zoomed"] = s["window_zoomed"]
    path = old.get("ffmpeg_path")
    if isinstance(path, str) and path.strip():
        raw["ffmpeg_variant"], raw["ffmpeg_custom"] = "custom", path.strip()
    return Settings.from_dict(raw)


def legacy_look(old: dict | None = None) -> dict:
    """Font, text size, screen scale, theme and custom colours from 1.1.x, for appearance.json. {} if none.
    The old defaults are left out, so a user who never changed them gets TekShift's Ember look."""
    if old is None:
        old, _ = config.legacy()
    s = old.get("settings") if isinstance(old, dict) and isinstance(old.get("settings"), dict) else {}
    if not s:
        return {}
    from .gui.theme.palette import THEMES
    look = {}
    if isinstance(s.get("font_family"), str) and s["font_family"].strip():
        look["font_family"] = s["font_family"].strip()
    size = s.get("font_size")
    if isinstance(size, int) and not isinstance(size, bool) and size != LEGACY_DEFAULT_FONT:
        look["font_size"] = size
    scale = s.get("ui_scale")
    if isinstance(scale, int) and not isinstance(scale, bool) and scale:
        look["ui_scale"] = scale
    theme = s.get("theme")
    if theme in THEMES and theme != LEGACY_DEFAULT_THEME:
        look["theme"] = theme
    for key in ("custom_text", "custom_accent", "custom_bg", "custom_action"):
        if isinstance(s.get(key), str) and s[key].strip():
            look[key] = s[key].strip()
    return look
