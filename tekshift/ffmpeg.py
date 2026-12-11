"""Locating, probing and running ffmpeg/ffprobe as separate programs (never linked into TekShift).

Pattern carried over from TekGrab: a bundled LGPL build beside the app, an optional GPL build the user adds
themselves (never shipped), a custom path, then PATH. GPU encoders are listed even when the hardware is missing, so
each one is confirmed with a 0.2 s test encode before use.

Offline rule: every input and output gets `-protocol_whitelist file,crypto,data,pipe` when this ffmpeg supports it,
so a crafted playlist or file name can never make ffmpeg open a network connection."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable

from . import config

EXE = ".exe" if sys.platform == "win32" else ""
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
WHITELIST = "file,crypto,data,pipe"


class FFmpegError(RuntimeError):
    pass


class Cancelled(Exception):
    pass


@dataclass
class FfmpegInfo:
    path: str | None
    source: str              # "custom", "gpl", "bundled", "PATH", "missing"
    version: str = ""
    gpl: bool = False

    @property
    def ok(self) -> bool:
        return self.path is not None

    @property
    def licence(self) -> str:
        if not self.ok:
            return ""
        return "GPL build (adds x264/x265)" if self.gpl else "LGPL build"


def _bin_in(folder: str) -> str | None:
    for cand in (os.path.join(folder, f"ffmpeg{EXE}"), os.path.join(folder, "bin", f"ffmpeg{EXE}")):
        if os.path.isfile(cand):
            return cand
    return None


def bundled_dir() -> str:
    base = getattr(sys, "_MEIPASS", None) or config.app_dir()
    return os.path.join(base, "ffmpeg")


def candidates(variant: str = "auto", custom: str = "") -> list[tuple[str, str]]:
    """(path, source) in the order TekShift tries them."""
    out: list[tuple[str, str]] = []
    if variant == "custom" and custom:
        p = custom if os.path.isfile(custom) else _bin_in(custom)
        if p:
            out.append((p, "custom"))
    if variant == "gpl":
        p = _bin_in(config.gpl_ffmpeg_dir())
        if p:
            out.append((p, "gpl"))
    for folder in (bundled_dir(), config.app_dir()):
        p = _bin_in(folder)
        if p:
            out.append((p, "bundled"))
    which = shutil.which("ffmpeg")
    if which:
        out.append((which, "PATH"))
    return out


def _run(args: list[str], timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)


def probe_version(path: str) -> str | None:
    try:
        out = _run([path, "-hide_banner", "-version"], timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    first = (out.stdout or "").splitlines()[:1]
    return first[0] if first else "ffmpeg"


@lru_cache(maxsize=8)
def is_gpl_build(ffmpeg: str) -> bool:
    try:
        return "--enable-gpl" in _run([ffmpeg, "-hide_banner", "-buildconf"], timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return False


def locate(variant: str = "auto", custom: str = "") -> FfmpegInfo:
    for path, source in candidates(variant, custom):
        ver = probe_version(path)
        if ver:
            return FfmpegInfo(path, source, ver, is_gpl_build(path))
    return FfmpegInfo(None, "missing")


def ffprobe_for(ffmpeg: str) -> str:
    cand = os.path.join(os.path.dirname(ffmpeg), f"ffprobe{EXE}")
    if os.path.isfile(cand):
        return cand
    which = shutil.which("ffprobe")
    if which:
        return which
    raise FFmpegError("ffprobe was not found next to ffmpeg.")


@lru_cache(maxsize=8)
def list_encoders(ffmpeg: str) -> frozenset[str]:
    out = _run([ffmpeg, "-hide_banner", "-encoders"]).stdout
    names = set()
    for line in out.splitlines():
        m = re.match(r"^\s*[VAS][\.F][\.S][\.X][\.B][\.D]\s+(\S+)", line)
        if m and m.group(1) != "=":
            names.add(m.group(1))
    return frozenset(names)


@lru_cache(maxsize=8)
def list_filters(ffmpeg: str) -> frozenset[str]:
    out = _run([ffmpeg, "-hide_banner", "-filters"]).stdout
    names = set()
    for line in out.splitlines():
        m = re.match(r"^\s*[T\.][S\.][C\.]?\s+(\S+)\s+\S+->\S+", line)
        if m:
            names.add(m.group(1))
    return frozenset(names)


@lru_cache(maxsize=8)
def supports_whitelist(ffmpeg: str) -> bool:
    """True when -protocol_whitelist works and blocks a network input (checked once per ffmpeg)."""
    try:
        r = _run([ffmpeg, "-hide_banner", "-nostdin", "-protocol_whitelist", WHITELIST, "-f", "lavfi", "-i",
                  "anullsrc=d=0.05", "-f", "null", "-"], timeout=20)
        if r.returncode != 0:
            return False
        blocked = _run([ffmpeg, "-hide_banner", "-nostdin", "-protocol_whitelist", WHITELIST, "-i",
                        "http://127.0.0.1:9/none", "-f", "null", "-"], timeout=20)
        return blocked.returncode != 0 and "not on whitelist" in blocked.stderr
    except (OSError, subprocess.SubprocessError):
        return False


HW_H264 = ("h264_nvenc", "h264_qsv", "h264_amf", "h264_mf")
HW_HEVC = ("hevc_nvenc", "hevc_qsv", "hevc_amf", "hevc_mf")
HW_AV1 = ("av1_nvenc", "av1_qsv", "av1_amf")


@lru_cache(maxsize=32)
def encoder_works(ffmpeg: str, encoder: str) -> bool:
    """GPU encoders are listed even without the hardware; try a 0.2 s test encode."""
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-f", "lavfi", "-i", "color=c=black:s=320x240:d=0.2",
                            "-c:v", encoder, "-f", "null", "-"], capture_output=True, timeout=30,
                           creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def input_args(ffmpeg: str, path: str, fmt: str | None = None) -> list[str]:
    """`-i path` with the offline whitelist (and an explicit demuxer when given)."""
    args = ["-protocol_whitelist", WHITELIST] if supports_whitelist(ffmpeg) else []
    if fmt:
        args += ["-f", fmt]
    return args + ["-i", path]


def output_guard(ffmpeg: str) -> list[str]:
    return ["-protocol_whitelist", WHITELIST] if supports_whitelist(ffmpeg) else []


# ---------------------------------------------------------------- running with progress
@dataclass
class Progress:
    fraction: float            # 0..1 of this ffmpeg run
    seconds: float             # media time written so far
    speed: float               # x realtime, 0 if unknown
    eta: float | None          # seconds left, None if unknown


def run_ffmpeg(cmd: list[str], duration: float = 0.0, on_progress: Callable[[Progress], None] | None = None,
               cancel: threading.Event | None = None, on_proc: Callable[[subprocess.Popen | None], None] | None = None
               ) -> str:
    """Run ffmpeg with -progress pipe:1, report progress, kill on cancel. Returns the stderr tail."""
    full = cmd[:1] + ["-hide_banner", "-nostdin", "-nostats", "-progress", "pipe:1"] + cmd[1:]
    proc = subprocess.Popen(full, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if on_proc:
        on_proc(proc)
    err_tail: list[str] = []

    def drain_err():
        assert proc.stderr
        for line in proc.stderr:
            err_tail.append(line.rstrip())
            del err_tail[:-200]

    t = threading.Thread(target=drain_err, daemon=True)
    t.start()
    started = time.monotonic()
    secs, speed, last = 0.0, 0.0, 0.0
    assert proc.stdout
    try:
        for line in proc.stdout:
            if cancel is not None and cancel.is_set():
                proc.kill()
                break
            key, _, val = line.strip().partition("=")
            if key == "out_time_us":
                try:
                    secs = max(secs, int(val) / 1e6)     # the muxer's clock can step back a little
                except ValueError:
                    continue
            elif key == "speed":
                try:
                    speed = float(val.rstrip("x"))
                except ValueError:
                    speed = 0.0
            elif key == "progress" and on_progress:
                now = time.monotonic()
                if now - last < 0.1 and val != "end":
                    continue
                last = now
                frac = min(1.0, secs / duration) if duration > 0 else 0.0
                eta = None
                if 0.02 < frac < 1.0:
                    elapsed = now - started
                    eta = elapsed / frac - elapsed
                on_progress(Progress(1.0 if val == "end" else frac, secs, speed, eta))
    finally:
        rc = proc.wait()
        t.join(timeout=2)
        if on_proc:
            on_proc(None)
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    if rc != 0:
        tail = [ln for ln in err_tail if ln.strip()][-8:]
        raise FFmpegError(friendly_error("\n".join(tail)) or f"ffmpeg stopped with code {rc}.")
    return "\n".join(err_tail)


def friendly_error(tail: str) -> str:
    """ffmpeg's last lines, with a plain-words hint in front for the common cases."""
    hints = (("No space left", "The disk is full."),
             ("Permission denied", "Windows would not let TekShift write there. Pick another output folder."),
             ("Invalid data found", "This file is damaged or is not a media file ffmpeg can read."),
             ("Unknown encoder", "This ffmpeg build lacks the encoder this preset needs."),
             ("not on whitelist", "Blocked a network address: TekShift only reads local files."),
             ("does not contain any stream", "This file has no audio or video TekShift can use."))
    for needle, hint in hints:
        if needle in tail:
            return f"{hint}\n\n{tail}"
    return tail


def run_capture(cmd: list[str], timeout: float = 3600, cancel: threading.Event | None = None) -> str:
    """Run ffmpeg and return all of stderr (for loudness measurement). Killable via cancel."""
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    chunks: list[str] = []

    def drain():
        assert proc.stderr
        for line in proc.stderr:
            chunks.append(line)

    t = threading.Thread(target=drain, daemon=True)
    t.start()
    deadline = time.monotonic() + timeout
    while proc.poll() is None:
        if (cancel is not None and cancel.is_set()) or time.monotonic() > deadline:
            proc.kill()
            proc.wait()
            raise Cancelled()
        time.sleep(0.05)
    t.join(timeout=2)
    text = "".join(chunks)
    if proc.returncode != 0:
        raise FFmpegError(friendly_error("\n".join(text.strip().splitlines()[-8:])))
    return text


def probe_json(ffprobe: str, path: str) -> dict:
    args = [ffprobe, "-v", "error"]
    args += ["-protocol_whitelist", WHITELIST]
    args += ["-show_entries", "format=duration,format_name,bit_rate:format_tags:stream=index,codec_type,codec_name,"
             "width,height,r_frame_rate,sample_rate,channels,bits_per_raw_sample,bits_per_sample,sample_fmt,pix_fmt:"
             "stream_disposition=attached_pic:stream_side_data=rotation:stream_tags",
             "-of", "json", path]
    try:
        out = _run(args, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise FFmpegError(f"ffprobe could not run: {exc}") from exc
    if out.returncode != 0:
        # an old ffprobe without -protocol_whitelist: retry once without it
        if "protocol_whitelist" in out.stderr:
            out = _run([a for a in args if a not in ("-protocol_whitelist", WHITELIST)], timeout=60)
        if out.returncode != 0:
            raise FFmpegError(friendly_error(out.stderr.strip()) or "ffprobe could not read this file.")
    try:
        data = json.loads(out.stdout or "{}")
    except ValueError as exc:
        raise FFmpegError("ffprobe answered with something TekShift can't read.") from exc
    return data if isinstance(data, dict) else {}
