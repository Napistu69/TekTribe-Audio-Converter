"""Tiny local JSON config (ffmpeg path, last folders). No network, no telemetry."""
from __future__ import annotations

import json
import os
import sys


def app_dir() -> str:
    """Folder of the .exe when frozen, else the project folder."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _fallback_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "TekTribe", "AudioConverter")


def config_path() -> str:
    """config.json beside the app if that folder is writable, else in %APPDATA%."""
    override = os.environ.get("TEKTRIBE_CONVERTER_CONFIG")
    if override:
        return override
    beside = os.path.join(app_dir(), "config.json")
    if os.path.exists(beside) or os.access(app_dir(), os.W_OK):
        return beside
    return os.path.join(_fallback_dir(), "config.json")


def load() -> dict:
    try:
        with open(config_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def update(**values) -> None:
    data = load()
    data.update(values)
    path = config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, path)
