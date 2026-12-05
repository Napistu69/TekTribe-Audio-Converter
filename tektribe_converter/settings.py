"""User settings, stored under the "settings" key of config.json (beside the app, see config.py)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

from . import config
from . import theme
from .presets import PRESETS
from .scaling import UI_SCALE_CHOICES, UI_SCALE_MAX

FONT_SIZE_MIN, FONT_SIZE_MAX, FONT_SIZE_DEFAULT = 7, 28, 9
DEFAULT_PRESET_KEYS = ["m4a_256", "mp3_320", "opus_160", "flac_8"]


@dataclass
class Settings:
    # appearance
    font_family: str = ""            # "" = automatic (Segoe UI on Windows)
    font_size: int = FONT_SIZE_DEFAULT
    ui_scale: int = 0                # 0 = Auto, else 100..200 (percent)
    theme: str = theme.DEFAULT_THEME
    custom_text: str = ""
    custom_accent: str = ""
    custom_bg: str = ""
    custom_action: str = ""
    # behaviour
    default_output_dir: str = ""
    default_presets: list = field(default_factory=lambda: list(DEFAULT_PRESET_KEYS))
    default_opus_ext: str = ".opus"
    open_output_when_done: bool = False
    remember_window: bool = True
    window_geometry: str = ""        # "WxH+X+Y", written on close when remember_window is on
    window_zoomed: bool = False
    check_updates_on_startup: bool = False   # off by default: the app is offline unless you ask

    # ------------------------------------------------------------ helpers
    def overrides(self) -> dict:
        return {"text": self.custom_text, "accent": self.custom_accent, "bg": self.custom_bg, "action": self.custom_action}

    def apply_theme(self) -> dict:
        return theme.apply(self.theme, self.overrides())

    def to_dict(self) -> dict:
        return asdict(self)

    def copy(self) -> "Settings":
        return Settings.from_dict(self.to_dict())

    @classmethod
    def from_dict(cls, raw: dict | None) -> "Settings":
        """Tolerant loader: wrong types or out-of-range values fall back to the default for that field."""
        d = cls()
        raw = raw if isinstance(raw, dict) else {}

        def text(key):
            v = raw.get(key)
            return v.strip() if isinstance(v, str) else getattr(d, key)

        def flag(key):
            v = raw.get(key)
            return v if isinstance(v, bool) else getattr(d, key)

        d.font_family = text("font_family")
        size = raw.get("font_size")
        if isinstance(size, (int, float)) and not isinstance(size, bool):
            d.font_size = int(min(FONT_SIZE_MAX, max(FONT_SIZE_MIN, round(size))))
        scale = raw.get("ui_scale")
        if isinstance(scale, (int, float)) and not isinstance(scale, bool):
            d.ui_scale = 0 if scale == 0 else int(min(UI_SCALE_MAX, max(100, round(scale))))
        t = raw.get("theme")
        d.theme = t if t in theme.PRESETS else theme.DEFAULT_THEME
        for key in ("custom_text", "custom_accent", "custom_bg", "custom_action"):
            setattr(d, key, theme.clean_hex(raw.get(key, "")))
        d.default_output_dir = text("default_output_dir")
        presets = raw.get("default_presets")
        if isinstance(presets, list):
            keys = [k for k in presets if isinstance(k, str) and k in PRESETS]
            if keys:
                d.default_presets = keys
        ext = raw.get("default_opus_ext")
        d.default_opus_ext = ext if ext in (".opus", ".ogg") else d.default_opus_ext
        for key in ("open_output_when_done", "remember_window", "window_zoomed", "check_updates_on_startup"):
            setattr(d, key, flag(key))
        geo = raw.get("window_geometry")
        d.window_geometry = geo if isinstance(geo, str) and _valid_geometry(geo) else ""
        return d

    @classmethod
    def load(cls) -> "Settings":
        return cls.from_dict(config.load().get("settings"))

    def save(self) -> None:
        config.update(settings=self.to_dict())

    @staticmethod
    def scale_label(percent: int) -> str:
        return "Auto" if not percent else f"{percent}%"

    @staticmethod
    def scale_choices() -> list[str]:
        return ["Auto"] + [f"{p}%" for p in UI_SCALE_CHOICES]

    @staticmethod
    def parse_scale(label: str) -> int:
        label = (label or "").strip().rstrip("%")
        if not label.isdigit():
            return 0
        n = int(label)
        if n <= 0:
            return 0
        return int(min(UI_SCALE_MAX, max(100, n)))


def _valid_geometry(geo: str) -> bool:
    import re
    return bool(re.match(r"^\d{3,5}x\d{3,5}[+-]-?\d{1,5}[+-]-?\d{1,5}$", geo))
