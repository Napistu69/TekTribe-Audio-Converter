"""Fetch the pinned LGPL ffmpeg for the Windows build into vendor/ffmpeg/ (checked against its SHA-256).

    python tools/fetch_ffmpeg.py

Same pinned build as TekGrab: one dated BtbN release, so the file, its checksum and its source stay findable.
Only the build uses this; TekShift itself never downloads ffmpeg."""
from __future__ import annotations

import hashlib
import io
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BTBN_RELEASE = "autobuild-2026-12-07-13-42"
BTBN = f"https://github.com/BtbN/FFmpeg-Builds/releases/download/{BTBN_RELEASE}"
BTBN_RELEASE_PAGE = f"https://github.com/BtbN/FFmpeg-Builds/releases/tag/{BTBN_RELEASE}"
FFMPEG_BUILD = "n9.1-12-g79619c55e3"
ASSET = f"ffmpeg-{FFMPEG_BUILD}-win64-lgpl-shared-9.1.zip"
SHA256 = "0a815b30835695c08bdcc280ae288378d636f3d42f1421521ce74df3ce9e0a4c"


def fetch(dest: Path = ROOT / "vendor" / "ffmpeg") -> Path:
    req = urllib.request.Request(f"{BTBN}/{ASSET}", headers={"User-Agent": "TekShift-build"})
    with urllib.request.urlopen(req, timeout=300) as r:  # noqa: S310 - fixed https URL
        blob = r.read()
    got = hashlib.sha256(blob).hexdigest()
    if got != SHA256:
        raise SystemExit(f"SHA-256 mismatch for {ASSET}: expected {SHA256}, got {got}")
    tmp = dest.with_name(dest.name + ".new")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "bin").mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for member in zf.namelist():
            parts = member.split("/")
            base = parts[-1]
            if len(parts) >= 2 and parts[-2] == "bin" and (base.endswith(".dll") or base in ("ffmpeg.exe", "ffprobe.exe")):
                (tmp / "bin" / base).write_bytes(zf.read(member))
            elif base in ("LICENSE.txt", "LICENSE") and len(parts) <= 2:
                (tmp / "LICENSE.txt").write_bytes(zf.read(member))
    if not (tmp / "bin" / "ffmpeg.exe").is_file():
        raise SystemExit("ffmpeg.exe missing from the archive")
    (tmp / "SOURCE.txt").write_text(
        f"Build: {ASSET}\nSHA-256: {SHA256}\nFrom: {BTBN}/{ASSET}\n"
        f"BtbN release (dated, kept permanently): {BTBN_RELEASE_PAGE}\n"
        f"Build scripts source: https://github.com/BtbN/FFmpeg-Builds/tree/{BTBN_RELEASE}\n"
        f"FFmpeg source code: https://github.com/FFmpeg/FFmpeg/commit/{FFMPEG_BUILD.split('-g')[-1]} "
        "and https://ffmpeg.org/download.html\n", encoding="utf-8")
    shutil.rmtree(dest, ignore_errors=True)
    tmp.rename(dest)
    return dest


if __name__ == "__main__":
    d = fetch()
    print((d / "SOURCE.txt").read_text(encoding="utf-8"))
    sys.exit(0)
