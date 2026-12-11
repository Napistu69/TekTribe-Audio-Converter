"""TekShift: offline audio and video converter with an album tagger.

Formerly "TekTribe Audio Converter & Tagger" (1.x). The GitHub repository keeps its old name
(Napistu69/TekTribe-Audio-Converter) so old links keep working.

100% local: no telemetry, no accounts, no ads. ffmpeg runs as a separate program and is only ever allowed to read
and write local files. The only network code lives in updates.py and runs only when you ask for an update check
(or switch the start-up check on in Settings).
"""

APP_NAME = "TekShift"
APP_FORMER_NAME = "TekTribe Audio Converter & Tagger"
APP_VERSION = "2.0.0"          # single source of truth: the exe resource and the build spec read this too
APP_USER_MODEL_ID = "TekTribe.TekShift"     # Windows taskbar identity
APP_COPYRIGHT = "Copyright (c) 2026 TekTribe / Napištu"
APP_LICENSE = "MIT"

GITHUB_REPO = "Napistu69/TekTribe-Audio-Converter"
URL_GITHUB = f"https://github.com/{GITHUB_REPO}"
URL_RELEASES = f"{URL_GITHUB}/releases"
URL_OVERSEER = "https://overseer.ae"
URL_LATEST_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
