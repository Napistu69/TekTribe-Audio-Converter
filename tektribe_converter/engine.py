"""Conversion engine: ffmpeg encode -> mutagen tag -> move into the output folder.

Safety rules (enforced here, not just in the UI):
  * Inputs are only ever passed to ffmpeg as `-i <file>`; nothing opens them for writing.
  * Every path we write is checked against every input path (realpath + samefile). A match raises SafetyError.
  * Existing files are never overwritten: ffmpeg runs with -n and final names get a " (2)" suffix if taken.
  * Temp files go to the system temp folder, never the input folder. The output folder may not be
    a source folder (or inside one) unless allow_source_dir=True.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Iterable

from .ffmpeg_locator import no_window_flags
from .models import AlbumMeta, Track
from .presets import OutputSpec
from .tagger import Cover, load_cover, write_tags


class SafetyError(RuntimeError):
    """Raised when an operation could touch a source master."""


class Cancelled(RuntimeError):
    pass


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
        n = _norm(path)
        if n in self.norm:
            raise SafetyError(f"Refusing to write over a source file: {path}")
        if os.path.exists(path):
            for src in self.sources:
                try:
                    if os.path.samefile(path, src):
                        raise SafetyError(f"Refusing to write over a source file (hard link / alias): {path}")
                except OSError:
                    pass

    def check_output_dir(self, out_dir: str, allow_source_dir: bool = False) -> None:
        n = _norm(out_dir)
        if n in self.norm:
            raise SafetyError("The output folder is a source file")
        if not allow_source_dir:
            for d in self.dirs:
                if _is_within(n, d):
                    raise SafetyError(
                        "The output folder is a source folder or inside one. Pick a separate output folder "
                        f"so masters stay untouched: {out_dir}")


_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_filename(name: str) -> str:
    name = _ILLEGAL.sub("_", name).strip().rstrip(". ")
    if not name:
        name = "untitled"
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    return name[:180]


NAME_PATTERNS = {
    "nn_title": "NN - Title",
    "title": "Title",
    "source": "Source filename",
}


def base_name(track: Track, pattern: str) -> str:
    if pattern == "title":
        raw = track.title
    elif pattern == "source":
        raw = os.path.splitext(track.filename)[0]
    else:
        raw = f"{track.track_no:02d} - {track.title}" if track.track_no else track.title
    return safe_filename(raw or os.path.splitext(track.filename)[0])


@dataclass
class Job:
    track: Track
    spec: OutputSpec
    target: str            # planned final path
    status: str = "pending"
    error: str = ""
    final_path: str = ""


@dataclass
class ConvertOptions:
    out_dir: str
    specs: list[OutputSpec]
    subfolders: bool | None = None   # None = auto (subfolders only when >1 family)
    name_pattern: str = "nn_title"
    allow_source_dir: bool = False


Event = Callable[..., None]


class Converter:
    def __init__(self, ffmpeg: str, album: AlbumMeta, tracks: list[Track], options: ConvertOptions,
                 on_event: Event | None = None, cancel: threading.Event | None = None):
        if not tracks:
            raise ValueError("No tracks to convert")
        if not options.specs:
            raise ValueError("No output formats selected")
        self.ffmpeg = ffmpeg
        self.album = album
        self.tracks = tracks
        self.opt = options
        self.on_event = on_event or (lambda *a, **k: None)
        self.cancel = cancel or threading.Event()
        self.guard = SourceGuard(t.source for t in tracks)
        self._proc: subprocess.Popen | None = None

    # ---------- planning ----------
    def use_subfolders(self) -> bool:
        families = {s.preset.family for s in self.opt.specs}
        return self.opt.subfolders if self.opt.subfolders is not None else len(families) > 1

    def plan(self) -> list[Job]:
        self.guard.check_output_dir(self.opt.out_dir, self.opt.allow_source_dir)
        per_family: dict[str, int] = {}
        for s in self.opt.specs:
            per_family[s.preset.family] = per_family.get(s.preset.family, 0) + 1
        sub = self.use_subfolders()
        jobs, taken = [], set()
        for track in self.tracks:
            for spec in self.opt.specs:
                fam = spec.preset.family
                folder = os.path.join(self.opt.out_dir, fam) if sub else self.opt.out_dir
                name = base_name(track, self.opt.name_pattern)
                if per_family[fam] > 1:
                    name += f" [{spec.preset.tag}]"
                target = os.path.join(folder, name + spec.extension)
                target = self._unique(target, taken)
                taken.add(_norm(target))
                self.guard.check_target(target)
                jobs.append(Job(track, spec, target))
        return jobs

    @staticmethod
    def _unique(path: str, taken: set) -> str:
        stem, ext = os.path.splitext(path)
        cand, i = path, 2
        while os.path.exists(cand) or _norm(cand) in taken:
            cand = f"{stem} ({i}){ext}"
            i += 1
        return cand

    # ---------- execution ----------
    def stop(self) -> None:
        self.cancel.set()
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    def run(self) -> list[Job]:
        jobs = self.plan()
        cover: Cover | None = None
        if self.album.cover_path:
            cover = load_cover(self.album.cover_path, self.album.cover_max_px)
        total_tracks = len(self.tracks)
        self.on_event("start", total=len(jobs), subfolders=self.use_subfolders())
        tmp_root = tempfile.mkdtemp(prefix="tektribe-conv-")
        if any(_is_within(_norm(tmp_root), d) for d in self.guard.dirs):
            raise SafetyError("System temp folder is inside a source folder; refusing to run")
        try:
            for idx, job in enumerate(jobs):
                if self.cancel.is_set():
                    job.status = "cancelled"
                    continue
                self.on_event("job_start", index=idx, job=job)
                try:
                    self._run_job(idx, len(jobs), job, cover, total_tracks, tmp_root)
                    job.status = "done"
                    self.on_event("job_done", index=idx, job=job)
                except Cancelled:
                    job.status = "cancelled"
                    self.on_event("job_cancelled", index=idx, job=job)
                except SafetyError:
                    raise
                except Exception as exc:  # keep going with the rest of the batch
                    job.status, job.error = "error", str(exc)
                    self.on_event("job_error", index=idx, job=job, error=str(exc))
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)
        self.on_event("finished", jobs=jobs, cancelled=self.cancel.is_set())
        return jobs

    def _run_job(self, idx, njobs, job: Job, cover, total_tracks, tmp_root) -> None:
        spec, track = job.spec, job.track
        tmp_out = os.path.join(tmp_root, f"job{idx:04d}{spec.extension}")
        self.guard.check_target(tmp_out)
        cmd = [self.ffmpeg, "-hide_banner", "-nostdin", "-n", "-nostats", "-progress", "pipe:1",
               "-i", track.source,
               "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1",
               *spec.preset.codec_args,
               "-fflags", "+bitexact", "-flags:a", "+bitexact",
               tmp_out]
        self._encode(cmd, idx, njobs, track.duration)
        write_tags(spec.preset.family, tmp_out, self.album, track, total_tracks, cover)
        # Move into place without ever overwriting: copy to .part in the output folder, then rename.
        os.makedirs(os.path.dirname(job.target), exist_ok=True)
        final = self._unique(job.target, set())
        part = final + ".part"
        self.guard.check_target(final)
        self.guard.check_target(part)
        shutil.copyfile(tmp_out, part)
        if os.path.exists(final):
            os.remove(part)
            raise SafetyError(f"Target appeared during conversion, not overwriting: {final}")
        os.replace(part, final)
        os.remove(tmp_out)
        job.final_path = final

    def _encode(self, cmd, idx, njobs, duration) -> None:
        tail: deque[str] = deque(maxlen=30)
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                text=True, encoding="utf-8", errors="replace", creationflags=no_window_flags())
        self._proc = proc

        def drain_err():
            for line in proc.stderr:
                tail.append(line.rstrip())
        t = threading.Thread(target=drain_err, daemon=True)
        t.start()
        last = 0.0
        for line in proc.stdout:
            if self.cancel.is_set():
                proc.kill()
                break
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    secs = int(line.split("=", 1)[1]) / 1_000_000
                except ValueError:
                    continue
                frac = min(1.0, secs / duration) if duration > 0 else 0.0
                now = time.monotonic()
                if now - last > 0.1:
                    last = now
                    self.on_event("progress", index=idx, fraction=frac, overall=(idx + frac) / njobs)
        proc.wait()
        t.join(timeout=2)
        proc.stdout.close()
        proc.stderr.close()
        self._proc = None
        if self.cancel.is_set():
            raise Cancelled()
        if proc.returncode != 0:
            msg = "\n".join(list(tail)[-6:])
            raise RuntimeError(f"ffmpeg exited with {proc.returncode}: {msg}")
