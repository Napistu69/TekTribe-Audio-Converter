"""TekTribe Audio Converter.

100% local conversion and tagging: no telemetry, no watermarks, no DRM. The only network code in the
whole app lives in updates.py and runs only when you ask for an update check (or switch the
startup check on in Settings).
"""

APP_NAME = "TekTribe Audio Converter"
APP_VERSION = "1.1.0"          # single source of truth: the exe resource and the build spec read this too
APP_COPYRIGHT = "Copyright (c) 2026 TekTribe / Napištu"
APP_LICENSE = "MIT"

GITHUB_REPO = "Napistu69/TekTribe-Audio-Converter"
URL_GITHUB = f"https://github.com/{GITHUB_REPO}"
URL_RELEASES = f"{URL_GITHUB}/releases"
URL_OVERSEER = "https://overseer.ae"
URL_LATEST_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
