"""Where TekShift keeps its settings: %APPDATA%\\TekTribe\\TekShift\\config.json (never beside the app, never online).
The look (theme, font, text size, scale, colours) lives next to it in appearance.json (the glass kit's file).

Upgrading from TekTribe Audio Converter 1.1.x: the first time TekShift has no settings file of its own, the old
config.json is read once to seed it. The old file is only ever read, never changed or deleted. 1.1.x kept it beside
its .exe when that folder was writable, otherwise in %APPDATA%\\TekTribe\\AudioConverter.

Tests point TEKSHIFT_CONFIG at a temporary file; with that set, only TEKSHIFT_LEGACY_CONFIG counts as an old file,
so a test run can never pick up the real user's settings."""
from __future__ import annotations

import json
import os
import sys
import tempfile


def _appdata() -> str:
    return os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")


def app_dir() -> str:
    """Folder of the .exe when frozen, else the project folder."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def config_path() -> str:
    override = os.environ.get("TEKSHIFT_CONFIG")
    if override:
        return override
    return os.path.join(_appdata(), "TekTribe", "TekShift", "config.json")


def config_dir() -> str:
    return os.path.dirname(config_path())


def gpl_ffmpeg_dir() -> str:
    """Where a GPL ffmpeg the user chose to add would live (never shipped, never committed)."""
    return os.path.join(config_dir(), "ffmpeg-gpl")


def legacy_config_paths() -> list[str]:
    """Where TekTribe Audio Converter 1.1.x may have kept its config.json, most likely first."""
    override = os.environ.get("TEKSHIFT_LEGACY_CONFIG")
    if override is not None:
        return [override] if override else []
    if os.environ.get("TEKSHIFT_CONFIG"):
        return []
    return [os.path.join(app_dir(), "config.json"),                          # beside the old exe (same folder)
            *_sibling_legacy_configs(),                                      # e.g. Tools\TekTribeAudioConverter-1.1.2
            os.path.join(_appdata(), "TekTribe", "AudioConverter", "config.json")]


def _sibling_legacy_configs() -> list[str]:
    """Release folders sit side by side (Tools\\<Tool>-<version>), so 1.1.x's config.json may be in a sibling folder
    of TekShift's. Only frozen builds look; newest first. Read-only."""
    if not getattr(sys, "frozen", False):
        return []
    parent = os.path.dirname(app_dir())
    found = []
    try:
        names = os.listdir(parent)
    except OSError:
        return []
    for name in names:
        key = name.lower().replace(" ", "").replace("-", "").replace("_", "")
        if "audioconverter" in key:
            cand = os.path.join(parent, name, "config.json")
            if os.path.isfile(cand):
                found.append(cand)
    return sorted(found, key=lambda p: os.path.getmtime(p), reverse=True)


def read_json(path: str) -> dict | None:
    """Read-only open. None if missing or broken."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def legacy() -> tuple[dict, str]:
    """(contents, path) of the 1.1.x config.json, or ({}, "") when there is none or TekShift has its own."""
    if os.path.exists(config_path()):
        return {}, ""
    for path in legacy_config_paths():
        if os.path.abspath(path) == os.path.abspath(config_path()):
            continue
        old = read_json(path) if os.path.isfile(path) else None
        if old is not None and ("settings" in old or "ffmpeg_path" in old):
            return old, path
    return {}, ""


def load() -> dict:
    data = read_json(config_path())
    return data if data is not None else {}


def save(data: dict) -> None:
    """Atomic write: a crash mid-save never leaves a half-written file."""
    path = config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".config-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
