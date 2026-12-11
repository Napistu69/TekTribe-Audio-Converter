"""Conversion engine: plan the outputs, build reviewable ffmpeg commands, run them, place the results.

Safety rules (enforced here, not just in the UI), carried over from 1.1.x:
  * Inputs are only ever passed to ffmpeg as `-i <file>`; nothing opens them for writing.
  * Every path TekShift writes is checked against every input (realpath + samefile). A match raises SafetyError.
  * Existing files are never overwritten: ffmpeg writes into a private temp folder, and the result is moved into
    place with a no-replace link/rename. A taken name gets a " (2)" suffix.
  * The output folder may not be a source folder (or inside one) unless allow_source_dir=True.
"""
from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import tempfile
import threading
from dataclasses import dataclass, field
from typing import Callable, Iterable

from . import ffmpeg as ff
from .media import MediaItem
from .presets import (EXTRACT_COPY, EXTRACT_FALLBACK, FAMILY_COVER, FAMILY_MUXER, LOUDNESS, REMUX_OK,
                      VIDEO_MUXER, VIDEO_PRESETS, OutputSpec, VideoPreset)
from .tagger import AlbumMeta, Cover, TrackMeta, load_cover, plan_tags


class SafetyError(RuntimeError):
    """Raised when an operation could touch a source file."""


# ---------------------------------------------------------------- paths
def _norm(path: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _is_within(child: str, parent: str) -> bool:
    try:
        return os.path.commonpath([child, parent]) == parent
    except ValueError:  # different drives on Windows
        return False


class SourceGuard:
    """Holds the resolved set of input files and refuses any write that lands on one."""

    def __init__(self, sources: Iterable[str]):
        self.sources = [os.path.abspath(s) for s in sources]
        self.norm = {_norm(s) for s in self.sources}
        self.dirs = {os.path.dirname(n) for n in self.norm}

    def check_target(self, path: str) -> None:
        if _norm(path) in self.norm:
            raise SafetyError(f"Refusing to write over a source file: {path}")
        if os.path.exists(path):
            for src in self.sources:
                try:
                    if os.path.samefile(path, src):
                        raise SafetyError(f"Refusing to write over a source file (hard link / alias): {path}")
                except OSError:
                    pass

    def check_output_dir(self, out_dir: str, allow_source_dir: bool = False) -> None:
        if not out_dir:
            raise SafetyError("Pick an output folder first.")
        n = _norm(out_dir)
        if n in self.norm:
            raise SafetyError("The output folder is a source file.")
        if not allow_source_dir:
            for d in self.dirs:
                if _is_within(n, d):
                    raise SafetyError("The output folder is a source folder or inside one. Pick a separate output "
                                      f"folder so your originals stay untouched: {out_dir}")


_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_filename(name: str) -> str:
    name = _ILLEGAL.sub("_", name).strip().rstrip(". ")
    if not name:
        name = "untitled"
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    return name[:180]


NAME_PATTERNS = {"nn_title": "NN - Title", "title": "Title", "source": "Source file name"}


def audio_base_name(item: MediaItem, pattern: str, use_album: bool) -> str:
    title = item.title if use_album else item.stem
    if pattern == "source":
        raw = item.stem
    elif pattern == "title":
        raw = title
    else:
        raw = f"{item.track_no:02d} - {title}" if (use_album and item.track_no) else title
    return safe_filename(raw or item.stem)


def unique_path(path: str, taken: set | None = None) -> str:
    taken = taken or set()
    stem, ext = os.path.splitext(path)
    cand, i = path, 2
    while os.path.exists(cand) or _norm(cand) in taken:
        cand = f"{stem} ({i}){ext}"
        i += 1
    return cand


def place_no_overwrite(src: str, final: str, guard: SourceGuard) -> str:
    """Copy src into final's folder and give it final's name without ever replacing a file. Returns the path used."""
    os.makedirs(os.path.dirname(final), exist_ok=True)
    for _ in range(50):
        final = unique_path(final)
        part = final + ".part"
        guard.check_target(final)
        guard.check_target(part)
        try:
            with open(src, "rb") as fin, open(part, "xb") as fout:     # "x": fails rather than replace
                shutil.copyfileobj(fin, fout, 1024 * 1024)
        except FileExistsError:
            continue
        try:
            try:
                os.link(part, final)            # atomic, fails if final exists
                os.remove(part)
            except FileExistsError:
                os.remove(part)
                continue
            except OSError:                     # no hard links on this drive (FAT/exFAT, some shares)
                if os.path.exists(final):
                    os.remove(part)
                    continue
                os.rename(part, final)          # Windows: fails if final exists; never replaces
            return final
        except BaseException:
            if os.path.exists(part):
                os.remove(part)
            raise
    raise SafetyError(f"Could not find a free file name next to {final}")


# ---------------------------------------------------------------- options and jobs
@dataclass
class AudioOptions:
    specs: list[OutputSpec]
    sample_rate: int = 0          # 0 = keep
    channels: int = 0             # 0 = keep
    bit_depth: int = 0            # lossless only; 0 = keep
    loudness: str = "off"         # key of presets.LOUDNESS
    tags: str = "album"           # album | keep | strip
    album: AlbumMeta = field(default_factory=AlbumMeta)
    name_pattern: str = "nn_title"
    subfolders: bool | None = None   # None = auto (one folder per format when more than one format)


@dataclass
class VideoOptions:
    preset_key: str = "mp4_1080"
    quality: str = "balanced"     # small | balanced | high
    hardware: str = "auto"        # auto | cpu
    strip_metadata: bool = False


_job_ids = itertools.count(1)
QUEUED, RUNNING, DONE, ERROR, CANCELLED, SKIPPED = "queued", "running", "done", "error", "cancelled", "skipped"
FINISHED = (DONE, ERROR, CANCELLED, SKIPPED)


@dataclass
class Job:
    item: MediaItem
    mode: str                     # audio | video
    target: str                   # planned final path
    label: str                    # e.g. "MP3 · 320 kbps CBR" or "General MP4 1080p"
    spec: OutputSpec | None = None
    vpreset: str = ""
    family: str = ""
    track_no: int = 0
    status: str = QUEUED
    stage: str = ""
    progress: float = 0.0
    eta: float | None = None
    speed: float = 0.0
    encoder: str = ""
    error: str = ""
    note: str = ""
    final_path: str = ""
    id: int = field(default_factory=lambda: next(_job_ids))


def _skip(item: MediaItem, mode: str, out_dir: str, reason: str) -> Job:
    return Job(item, mode, os.path.join(out_dir, item.filename), "Skipped", status=SKIPPED, note=reason)


def plan_audio(items: list[MediaItem], out_dir: str, opt: AudioOptions, allow_source_dir: bool = False) -> list[Job]:
    if not opt.specs:
        raise ValueError("Pick at least one audio format.")
    guard = SourceGuard(i.source for i in items)
    guard.check_output_dir(out_dir, allow_source_dir)
    per_family: dict[str, int] = {}
    for s in opt.specs:
        per_family[s.preset.family] = per_family.get(s.preset.family, 0) + 1
    sub = opt.subfolders if opt.subfolders is not None else len(per_family) > 1
    use_album = opt.tags == "album"
    jobs, taken = [], set()
    for item in items:
        if item.error or not item.has_audio:
            jobs.append(_skip(item, "audio", out_dir, item.error or "No sound in this file."))
            continue
        for spec in opt.specs:
            p = spec.preset
            folder = os.path.join(out_dir, p.family) if sub else out_dir
            name = audio_base_name(item, opt.name_pattern, use_album)
            if per_family[p.family] > 1:
                name += f" [{p.tag}]"
            target = unique_path(os.path.join(folder, name + spec.extension), taken)
            taken.add(_norm(target))
            guard.check_target(target)
            jobs.append(Job(item, "audio", target, f"{p.family} · {p.label}", spec=spec, family=p.family,
                            track_no=item.track_no))
    return jobs


def plan_video(items: list[MediaItem], out_dir: str, opt: VideoOptions, allow_source_dir: bool = False) -> list[Job]:
    vp = VIDEO_PRESETS[opt.preset_key]
    guard = SourceGuard(i.source for i in items)
    guard.check_output_dir(out_dir, allow_source_dir)
    jobs, taken = [], set()
    for item in items:
        if item.error:
            jobs.append(_skip(item, "video", out_dir, item.error))
            continue
        if vp.kind == "extract":
            if item.kind == "audio":
                jobs.append(_skip(item, "video", out_dir, "Already an audio file: use Audio mode to convert it."))
                continue
            if not item.has_audio:
                jobs.append(_skip(item, "video", out_dir, "No sound in this file."))
                continue
            ext = EXTRACT_COPY.get(item.acodec, EXTRACT_FALLBACK)[0]
        elif item.kind != "video":
            jobs.append(_skip(item, "video", out_dir, "Audio file: switch to Audio mode to convert it."))
            continue
        else:
            ext = "." + vp.container
        name = safe_filename(item.stem + (f" [{vp.suffix}]" if vp.suffix else ""))
        target = unique_path(os.path.join(out_dir, name + ext), taken)
        taken.add(_norm(target))
        guard.check_target(target)
        jobs.append(Job(item, "video", target, vp.label, vpreset=vp.key))
    return jobs


# ---------------------------------------------------------------- audio commands
def _bit_depth_args(family: str, depth: int, source_bits: int) -> list[str]:
    want = depth or (24 if source_bits > 16 else 16)
    if family == "WAV":
        return ["-c:a", "pcm_s24le" if want == 24 else "pcm_s16le"]
    if not depth:
        return []
    if family == "FLAC":
        return ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"] if depth == 24 else ["-sample_fmt", "s16"]
    if family == "ALAC":
        return ["-sample_fmt", "s32p", "-bits_per_raw_sample", "24"] if depth == 24 else ["-sample_fmt", "s16p"]
    return []


def _sample_rate_for(family: str, rate: int) -> int:
    if not rate:
        return 0
    if family == "Opus":
        return 48000                      # Opus always runs at 48 kHz
    if family == "MP3" and rate > 48000:
        return 48000                      # MP3 tops out at 48 kHz
    return rate


def loudnorm_measure_cmd(ffmpeg: str, src: str, target: tuple) -> list[str]:
    i, tp, lra = target
    return [ffmpeg, "-hide_banner", "-nostdin", *ff.input_args(ffmpeg, src), "-map", "0:a:0", "-vn", "-sn", "-dn",
            "-af", f"loudnorm=I={i}:TP={tp}:LRA={lra}:print_format=json", "-f", "null", "-"]


def parse_loudnorm(stderr: str) -> dict:
    """The JSON block loudnorm prints at the end of the measuring pass."""
    start = stderr.rfind("{")
    while start != -1:
        end = stderr.find("}", start)
        try:
            data = json.loads(stderr[start:end + 1])
            if "input_i" in data:
                return data
        except ValueError:
            pass
        start = stderr.rfind("{", 0, start)
    raise ff.FFmpegError("Could not read the loudness measurement.")


# loudnorm hands a clip shorter than its 3 s window over as one giant frame, which FLAC and others refuse
# ("invalid block size"); re-chunking into normal-sized frames fixes short sounds.
RECHUNK = "asetnsamples=n=4096:p=0"


def loudnorm_filter(target: tuple, measured: dict) -> str:
    i, tp, lra = target
    m = {k: measured[k] for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")}
    if any(str(v) in ("-inf", "inf", "nan") for v in m.values()):
        return f"loudnorm=I={i}:TP={tp}:LRA={lra},{RECHUNK}"     # silent input: single pass is fine
    return (f"loudnorm=I={i}:TP={tp}:LRA={lra}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
            f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:"
            f"linear=true,{RECHUNK}")


def build_audio_cmd(ffmpeg: str, job: Job, opt: AudioOptions, out_path: str, work_dir: str, total: int,
                    cover: Cover | None, loud_filter: str = "") -> list[str]:
    spec, item = job.spec, job.item
    assert spec is not None
    fam = spec.preset.family
    use_album = opt.tags == "album"
    track = TrackMeta(item.title, item.track_no, item.lyrics) if use_album else None
    tp = plan_tags(fam, work_dir, f"job{job.id}", opt.album if use_album else None, track, total,
                   cover if (use_album and FAMILY_COVER[fam]) else None, keep_source=opt.tags == "keep",
                   strip=opt.tags == "strip", source_cover=item.kind == "audio" and item.has_cover)
    cmd = [ffmpeg, *ff.input_args(ffmpeg, item.source)]
    for path, fmt in tp.inputs:
        cmd += ff.input_args(ffmpeg, path, fmt)
    cmd += ["-map", "0:a:0", *tp.map_args, "-sn", "-dn", "-map_chapters", "-1"]
    codec = list(spec.preset.codec_args)
    depth = _bit_depth_args(fam, opt.bit_depth if spec.preset.lossless else 0, item.bits)
    if fam == "WAV":
        codec = depth
        depth = []
    cmd += codec + depth
    filters = [loud_filter] if loud_filter else []
    rate = _sample_rate_for(fam, opt.sample_rate)
    if loud_filter and not rate:
        rate = 48000 if fam == "Opus" else (item.sample_rate if 0 < item.sample_rate <= 48000 else 48000)
    if filters:
        cmd += ["-af", ",".join(filters)]
    if rate:
        cmd += ["-ar", str(rate)]
    if opt.channels:
        cmd += ["-ac", str(opt.channels)]
    cmd += tp.out_args
    cmd += ["-fflags", "+bitexact", "-flags:a", "+bitexact"]
    muxer = "opus" if (fam == "Opus" and spec.extension == ".opus") else ("ogg" if fam == "Opus" else FAMILY_MUXER[fam])
    cmd += ["-f", muxer, *ff.output_guard(ffmpeg), "-n", out_path]
    return cmd


# ---------------------------------------------------------------- video commands
QUALITY_CRF = {"libx264": {"small": 28, "balanced": 23, "high": 19},
               "libvpx-vp9": {"small": 38, "balanced": 32, "high": 26},
               "libsvtav1": {"small": 42, "balanced": 35, "high": 28},
               "libaom-av1": {"small": 40, "balanced": 32, "high": 26},
               "nvenc": {"small": 31, "balanced": 25, "high": 20},
               "qsv": {"small": 31, "balanced": 25, "high": 20},
               "amf": {"small": 31, "balanced": 25, "high": 20}}
QUALITY_RATE = {"small": 0.6, "balanced": 1.0, "high": 1.6}
SW_H264 = ("libx264", "libopenh264")


def rate_for_short_side(short: int) -> int:
    """A sensible H.264 bitrate (kbps) for bitrate-only encoders (OpenH264, Media Foundation)."""
    for side, rate in ((2160, 30000), (1440, 14000), (1080, 7000), (720, 4000), (480, 2000)):
        if short >= side:
            return rate
    return 1200


def scaled_size(w: int, h: int, max_short: int) -> tuple[int, int] | None:
    """New (w, h) when the short side is above max_short (even numbers, aspect kept). None = keep (never upscale)."""
    if not (w and h and max_short) or min(w, h) <= max_short:
        return None
    f = max_short / min(w, h)
    nw, nh = max(2, int(round(w * f / 2)) * 2), max(2, int(round(h * f / 2)) * 2)
    return nw, nh


def h264_order(encoders: frozenset, ffmpeg: str, hardware: str, gpl: bool) -> list[str]:
    order = []
    if gpl and "libx264" in encoders:
        order.append("libx264")
    if hardware != "cpu":
        order += [e for e in ff.HW_H264 if e in encoders and ff.encoder_works(ffmpeg, e)]
    if "libopenh264" in encoders:
        order.append("libopenh264")
    if not gpl and "libx264" in encoders:          # a system ffmpeg on PATH may be GPL without saying so
        order.append("libx264")
    return order


def pick_video_encoder(vp: VideoPreset, encoders: frozenset, ffmpeg: str, hardware: str, gpl: bool) -> list[str]:
    """Encoders to try, best first (a GPU job that fails is retried once on the next CPU encoder)."""
    if vp.codec == "vp9":
        order = [e for e in ("libvpx-vp9",) if e in encoders]
    elif vp.codec == "av1":
        order = [e for e in ("libsvtav1", "libaom-av1") if e in encoders]
    else:
        order = h264_order(encoders, ffmpeg, hardware, gpl)
    if not order:
        raise ff.FFmpegError(f"This ffmpeg has no encoder for {vp.label}. Pick another preset or another ffmpeg "
                             "in Settings → FFmpeg.")
    return order


def encoder_label(enc: str) -> str:
    return {"libx264": "H.264 · x264", "libopenh264": "H.264 · OpenH264", "h264_nvenc": "H.264 · NVENC",
            "h264_qsv": "H.264 · Quick Sync", "h264_amf": "H.264 · AMD AMF", "h264_mf": "H.264 · Media Foundation",
            "libvpx-vp9": "VP9 · libvpx", "libsvtav1": "AV1 · SVT-AV1", "libaom-av1": "AV1 · libaom",
            "copy": "Stream copy"}.get(enc, enc)


def video_codec_args(enc: str, quality: str, short_side: int, kbps: int = 0) -> list[str]:
    """kbps > 0: aim for that video bitrate (target-size presets)."""
    if kbps:
        cap = ["-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.1)}k", "-bufsize", f"{kbps * 2}k"]
        return {
            "libx264": ["-c:v", "libx264", "-preset", "medium", *cap, "-pix_fmt", "yuv420p"],
            "libopenh264": ["-c:v", "libopenh264", "-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.1)}k",
                            "-pix_fmt", "yuv420p"],
            "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", *cap, "-pix_fmt", "yuv420p"],
            "h264_qsv": ["-c:v", "h264_qsv", *cap],
            "h264_amf": ["-c:v", "h264_amf", "-rc", "vbr_peak", *cap],
            "h264_mf": ["-c:v", "h264_mf", "-b:v", f"{kbps}k", "-pix_fmt", "nv12"],
            "libvpx-vp9": ["-c:v", "libvpx-vp9", *cap, "-row-mt", "1", "-deadline", "good", "-cpu-used", "4"],
            "libsvtav1": ["-c:v", "libsvtav1", "-b:v", f"{kbps}k", "-preset", "8"],
            "libaom-av1": ["-c:v", "libaom-av1", "-b:v", f"{kbps}k", "-cpu-used", "6", "-row-mt", "1"],
        }[enc]
    q = quality if quality in QUALITY_RATE else "balanced"
    rate = int(rate_for_short_side(short_side) * QUALITY_RATE[q])
    return {
        "libx264": ["-c:v", "libx264", "-preset", "medium", "-crf", str(QUALITY_CRF["libx264"][q]), "-pix_fmt", "yuv420p"],
        "libopenh264": ["-c:v", "libopenh264", "-b:v", f"{rate}k", "-pix_fmt", "yuv420p"],
        "h264_nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", str(QUALITY_CRF["nvenc"][q]), "-pix_fmt", "yuv420p"],
        "h264_qsv": ["-c:v", "h264_qsv", "-global_quality", str(QUALITY_CRF["qsv"][q])],
        "h264_amf": ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", str(QUALITY_CRF["amf"][q]), "-qp_p",
                     str(QUALITY_CRF["amf"][q])],
        "h264_mf": ["-c:v", "h264_mf", "-b:v", f"{rate}k", "-pix_fmt", "nv12"],
        "libvpx-vp9": ["-c:v", "libvpx-vp9", "-crf", str(QUALITY_CRF["libvpx-vp9"][q]), "-b:v", "0", "-row-mt", "1",
                       "-deadline", "good", "-cpu-used", "4", "-pix_fmt", "yuv420p"],
        "libsvtav1": ["-c:v", "libsvtav1", "-crf", str(QUALITY_CRF["libsvtav1"][q]), "-preset", "8", "-pix_fmt", "yuv420p"],
        "libaom-av1": ["-c:v", "libaom-av1", "-crf", str(QUALITY_CRF["libaom-av1"][q]), "-b:v", "0", "-cpu-used", "6",
                       "-row-mt", "1"],
    }[enc]


SHRINK_TRIES = 3            # re-encodes allowed when a target-size file comes out too big
SHRINK_STEPS = (720, 480, 360)
TARGET_MARGIN = 0.95          # aim 5% under the limit (container overhead, encoder overshoot)
MIN_VIDEO_KBPS = 150


def target_video_kbps(target_mb: float, duration: float, audio_kbps: int, margin: float = TARGET_MARGIN) -> int:
    """size × 8192 / duration − audio bitrate, with a safety margin. 0 when impossible."""
    if duration <= 0:
        return 0
    total = target_mb * 8192 * margin / duration
    return max(0, int(total - audio_kbps))


def remux_problem(item: MediaItem, container: str) -> str:
    ok = REMUX_OK[container]
    if ok["video"] is not None and item.vcodec and item.vcodec not in ok["video"]:
        return (f"{item.vcodec.upper()} video can't go into {container.upper()} without re-encoding. "
                f"Pick a General preset, or Rewrap to MKV.")
    if ok["audio"] is not None and item.acodec and item.acodec not in ok["audio"]:
        return (f"{item.acodec.upper()} sound can't go into {container.upper()} without re-encoding. "
                f"Pick a General preset, or Rewrap to MKV.")
    return ""


def build_video_cmd(ffmpeg: str, job: Job, opt: VideoOptions, out_path: str, encoder: str, kbps: int = 0,
                    cap_short: int | None = None) -> list[str]:
    vp = VIDEO_PRESETS[job.vpreset]
    item = job.item
    cmd = [ffmpeg, *ff.input_args(ffmpeg, item.source)]
    meta = ["-map_metadata", "-1", "-map_chapters", "-1"] if opt.strip_metadata else ["-map_metadata", "0"]
    if vp.kind == "extract":
        ext, muxer = EXTRACT_COPY.get(item.acodec, EXTRACT_FALLBACK)
        return cmd + ["-map", "0:a:0", "-vn", "-sn", "-dn", "-c:a", "copy", *meta, "-f", muxer,
                      *ff.output_guard(ffmpeg), "-n", out_path]
    if vp.kind == "remux":
        if vp.container == "mkv":
            maps = ["-map", "0:v?", "-map", "0:a?", "-map", "0:s?"]
        else:
            maps = ["-map", "0:v:0", "-map", "0:a?", "-sn", "-dn"]
        extra = ["-movflags", "+faststart"] if vp.container == "mp4" else []
        return cmd + [*maps, "-c", "copy", *meta, *extra, "-f", VIDEO_MUXER[vp.container],
                      *ff.output_guard(ffmpeg), "-n", out_path]
    w, h = item.display_size
    short = cap_short if cap_short is not None else vp.max_short_side
    filters = []
    new = scaled_size(w, h, short)
    if new:
        filters.append(f"scale={new[0]}:{new[1]}:flags=lanczos")
    out_short = min(new) if new else (min(w, h) if w and h else 1080)
    maps = ["-map", "0:v:0"]
    if vp.container == "mkv":
        maps += ["-map", "0:a?", "-map", "0:s?", "-c:s", "copy"]
    else:
        maps += ["-map", "0:a:0?", "-sn"]
    cmd += maps + ["-dn"]
    if filters:
        cmd += ["-vf", ",".join(filters)]
    cmd += video_codec_args(encoder, opt.quality, out_short, kbps)
    if vp.container in ("webm",) or vp.codec == "av1":
        cmd += ["-c:a", "libopus", "-b:a", f"{vp.audio_kbps}k"]
    else:
        cmd += ["-c:a", "aac", "-b:a", f"{vp.audio_kbps}k"]
    cmd += meta
    if vp.container in ("mp4", "mov"):
        cmd += ["-movflags", "+faststart"]
    cmd += ["-f", VIDEO_MUXER[vp.container], *ff.output_guard(ffmpeg), "-n", out_path]
    return cmd


# ---------------------------------------------------------------- running
Event = Callable[[Job], None]


class Runner:
    """Runs planned jobs one at a time with ffmpeg. Thread-safe cancel. Reports every change via on_change(job)."""

    def __init__(self, ffmpeg: str, on_change: Event | None = None, gpl: bool | None = None):
        self.ffmpeg = ffmpeg
        self.on_change = on_change or (lambda job: None)
        self.cancel = threading.Event()
        self.gpl = ff.is_gpl_build(ffmpeg) if gpl is None else gpl
        self._proc = None
        self._lock = threading.Lock()

    def stop(self) -> None:
        self.cancel.set()
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    def _set_proc(self, proc) -> None:
        with self._lock:
            self._proc = proc

    def run(self, jobs: list[Job], audio: AudioOptions | None = None, video: VideoOptions | None = None,
            allow_source_dir: bool = False) -> list[Job]:
        guard = SourceGuard(j.item.source for j in jobs)
        cover: Cover | None = None
        work = tempfile.mkdtemp(prefix="tekshift-")
        if any(_is_within(_norm(work), d) for d in guard.dirs) and not allow_source_dir:
            shutil.rmtree(work, ignore_errors=True)
            raise SafetyError("The system temp folder is inside a source folder; refusing to run.")
        try:
            if audio is not None and audio.tags == "album" and audio.album.cover_path:
                cover = load_cover(audio.album.cover_path, audio.album.cover_max_px)
            total = max([j.item.track_no for j in jobs if j.mode == "audio"] + [0])
            for job in jobs:
                if job.status != QUEUED:
                    continue
                if self.cancel.is_set():
                    job.status = CANCELLED
                    self.on_change(job)
                    continue
                job.status, job.progress, job.error = RUNNING, 0.0, ""
                self.on_change(job)
                try:
                    if job.mode == "audio":
                        self._run_audio(job, audio or AudioOptions([]), work, total, cover, guard)
                    else:
                        self._run_video(job, video or VideoOptions(), work, guard)
                    job.status, job.progress, job.eta, job.stage = DONE, 1.0, None, ""
                except ff.Cancelled:
                    job.status, job.stage = CANCELLED, ""
                except SafetyError as exc:
                    job.status, job.error, job.stage = ERROR, str(exc), ""
                except Exception as exc:  # keep going with the rest of the batch
                    job.status, job.error, job.stage = ERROR, str(exc) or exc.__class__.__name__, ""
                self.on_change(job)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return jobs

    def _progress(self, job: Job, lo: float = 0.0, hi: float = 1.0):
        def cb(p: ff.Progress):
            job.progress = lo + (hi - lo) * p.fraction
            job.eta, job.speed = p.eta, p.speed
            self.on_change(job)
        return cb

    def _encode(self, cmd: list[str], job: Job, duration: float, lo: float = 0.0, hi: float = 1.0) -> None:
        ff.run_ffmpeg(cmd, duration, self._progress(job, lo, hi), self.cancel, self._set_proc)

    def _run_audio(self, job: Job, opt: AudioOptions, work: str, total: int, cover, guard: SourceGuard) -> None:
        spec = job.spec
        assert spec is not None
        tmp_out = os.path.join(work, f"job{job.id}{spec.extension}")
        guard.check_target(tmp_out)
        loud = ""
        lo = 0.0
        target = LOUDNESS.get(opt.loudness)
        if target:
            job.stage = "Measuring loudness…"
            self.on_change(job)
            measured = parse_loudnorm(ff.run_capture(loudnorm_measure_cmd(self.ffmpeg, job.item.source, target),
                                                     cancel=self.cancel))
            loud = loudnorm_filter(target, measured)
            lo = 0.3
        job.stage = "Converting…"
        job.encoder = spec.preset.label
        cmd = build_audio_cmd(self.ffmpeg, job, opt, tmp_out, work, total, cover, loud)
        self._encode(cmd, job, job.item.duration, lo, 1.0)
        job.final_path = place_no_overwrite(tmp_out, job.target, guard)
        os.remove(tmp_out)

    def _run_video(self, job: Job, opt: VideoOptions, work: str, guard: SourceGuard) -> None:
        vp = VIDEO_PRESETS[job.vpreset]
        ext = os.path.splitext(job.target)[1]
        tmp_out = os.path.join(work, f"job{job.id}{ext}")
        guard.check_target(tmp_out)
        item = job.item
        if vp.kind in ("remux", "extract"):
            if vp.kind == "remux":
                problem = remux_problem(item, vp.container)
                if problem:
                    raise ff.FFmpegError(problem)
            job.encoder, job.stage = encoder_label("copy"), "Copying streams…"
            self.on_change(job)
            self._encode(build_video_cmd(self.ffmpeg, job, opt, tmp_out, "copy"), job, item.duration)
        else:
            order = pick_video_encoder(vp, ff.list_encoders(self.ffmpeg), self.ffmpeg, opt.hardware, self.gpl)
            kbps, cap = 0, None
            if vp.target_mb:
                kbps, cap, note = self._fit_target(vp, item)
                job.note = note
            used = order[0]
            try:
                self._encode_video(job, opt, tmp_out, used, kbps, cap)
            except ff.FFmpegError:
                sw = [e for e in order[1:] if e in SW_H264]
                if used in SW_H264 or not sw or self.cancel.is_set():
                    raise
                job.note = (job.note + " " if job.note else "") + f"{encoder_label(used)} failed; used the CPU instead."
                if os.path.exists(tmp_out):
                    os.remove(tmp_out)
                used = sw[0]
                self._encode_video(job, opt, tmp_out, used, kbps, cap)
            if vp.target_mb:
                self._shrink_if_over(job, opt, tmp_out, vp, used, kbps, cap)
        job.final_path = place_no_overwrite(tmp_out, job.target, guard)
        os.remove(tmp_out)

    def _encode_video(self, job, opt, tmp_out, enc, kbps, cap):
        job.encoder, job.stage = encoder_label(enc), "Converting…"
        self.on_change(job)
        self._encode(build_video_cmd(self.ffmpeg, job, opt, tmp_out, enc, kbps, cap), job, job.item.duration)

    def _fit_target(self, vp: VideoPreset, item: MediaItem) -> tuple[int, int | None, str]:
        if item.duration <= 0:
            raise ff.FFmpegError("This file doesn't say how long it is, so TekShift can't aim for a file size.")
        kbps = target_video_kbps(vp.target_mb, item.duration, vp.audio_kbps)
        if kbps < 60:
            raise ff.FFmpegError(f"Too long to fit in {vp.target_mb:g} MB at watchable quality "
                                 f"({item.duration / 60:.1f} min). Trim it first or pick a bigger size.")
        cap = vp.max_short_side
        w, h = item.display_size
        short = min(w, h) if w and h else cap
        note = ""
        for side, need in ((1080, 2500), (720, 1000), (480, 400), (360, 0)):
            if min(short, cap or short) > side and kbps < need:
                cap = side
        if cap and short > cap and cap < vp.max_short_side:
            note = f"Lowered to {cap}p so it fits in {vp.target_mb:g} MB."
        return kbps, cap, note

    def _shrink_if_over(self, job: Job, opt: VideoOptions, tmp_out: str, vp: VideoPreset, enc: str, kbps: int,
                        cap) -> None:
        """Encoders overshoot; some (OpenH264 on very busy footage) can't go below a quality floor at all. If the
        file is over the limit, encode again at a lower bitrate, and if it was far over, at a lower resolution too."""
        limit = vp.target_mb * 1024 * 1024
        w, h = job.item.display_size
        short = cap or vp.max_short_side or (min(w, h) if w and h else 0)
        if w and h:
            short = min(short, min(w, h))
        for _ in range(SHRINK_TRIES):
            size = os.path.getsize(tmp_out)
            if size <= limit:
                return
            lower = [s for s in SHRINK_STEPS if s < short]
            if size > limit * 1.25 and lower:          # far over: the encoder hit its floor; fewer pixels, same bitrate
                short = cap = lower[0]
                kbps = max(40, int(kbps * 0.92))
                note = f"Busy footage: lowered to {cap}p so it fits in {vp.target_mb:g} MB."
            else:
                kbps = max(40, int(kbps * (limit / size) * 0.92))
                note = "First try came out too big; encoded again a little smaller."
            if note not in job.note:
                job.note = (job.note + " " if job.note else "") + note
            os.remove(tmp_out)
            self._encode_video(job, opt, tmp_out, enc, kbps, cap)
        if os.path.getsize(tmp_out) > limit:
            raise ff.FFmpegError(f"Could not get this video under {vp.target_mb:g} MB. Trim it or pick a bigger size.")
