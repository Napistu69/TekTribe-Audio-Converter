"""`TekShift.exe --diagnose [report.json]`: a no-window self-check. Finds ffmpeg, lists the encoders TekShift uses,
confirms the offline guard and that no GPL Python code (mutagen) is inside, then converts a tiny generated test tone
and test video in a private temp folder and reads the results back with ffprobe. Exit code 0 = all passed."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from . import APP_NAME, APP_VERSION, config
from . import ffmpeg as ff

WATCHED = ("aac", "libmp3lame", "libopus", "libvorbis", "flac", "alac", "pcm_s16le", "libopenh264", "libvpx-vp9",
           "libsvtav1", "libaom-av1", "libx264", "libx265", *ff.HW_H264)


def _make_inputs(ffmpeg: str, folder: str) -> tuple[str, str, str]:
    tone, clip, cover = (os.path.join(folder, n) for n in ("tone.wav", "clip.mkv", "cover.png"))
    run = lambda args: subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args],  # noqa: E731
                                      check=True, capture_output=True, timeout=120, creationflags=ff.NO_WINDOW)
    run(["-f", "lavfi", "-i", "sine=f=440:d=2", "-ac", "2", "-c:a", "pcm_s16le", tone])
    run(["-f", "lavfi", "-i", "testsrc=s=640x360:r=25:d=2", "-f", "lavfi", "-i", "sine=f=300:d=2",
         "-c:v", "ffv1", "-c:a", "flac", "-shortest", clip])
    from PIL import Image
    Image.new("RGB", (64, 64), (217, 164, 65)).save(cover)
    return tone, clip, cover


def self_check(ffmpeg: str) -> dict:
    from . import engine, media
    from .presets import OutputSpec
    from .tagger import AlbumMeta
    results: dict = {}
    work = tempfile.mkdtemp(prefix="tekshift-diag-")
    try:
        src_dir, out_dir = os.path.join(work, "in"), os.path.join(work, "out")
        os.makedirs(src_dir)
        tone, clip, cover = _make_inputs(ffmpeg, src_dir)
        items = [media.probe(ffmpeg, tone), media.probe(ffmpeg, clip)]
        results["probe"] = {"ok": items[0].kind == "audio" and items[1].kind == "video",
                            "kinds": [i.kind for i in items]}
        items[0].title, items[0].track_no, items[0].lyrics = "Diagnose tone", 1, "la la"
        album = AlbumMeta(artist="TekTribe", album="TekShift self-check", year="2026", cover_path=cover)
        aopt = engine.AudioOptions([OutputSpec("mp3_192"), OutputSpec("flac_8"), OutputSpec("opus_128")], album=album)
        runner = engine.Runner(ffmpeg)
        t = time.monotonic()
        jobs = runner.run(engine.plan_audio(items[:1], os.path.join(out_dir, "audio"), aopt), audio=aopt)
        tags = {}
        for j in jobs:
            ok = j.status == engine.DONE
            if ok:
                back = media.probe(ffmpeg, j.final_path)
                ok = (back.title == "Diagnose tone" and back.tags.get("album") == "TekShift self-check"
                      and back.track_no == 1 and back.has_cover and back.lyrics == "la la")
            tags[j.family] = "ok" if ok else (j.error or "tags or cover missing")
        results["audio_tags"] = {"ok": all(v == "ok" for v in tags.values()), "formats": tags,
                                 "seconds": round(time.monotonic() - t, 2)}
        video = {}
        for key in ("mp4_720", "remux_mkv", "extract_audio"):
            vopt = engine.VideoOptions(key)
            jobs = runner.run(engine.plan_video(items[1:], os.path.join(out_dir, key), vopt), video=vopt)
            j = jobs[0]
            ok = j.status == engine.DONE and media.probe(ffmpeg, j.final_path).kind in ("video", "audio")
            video[key] = "ok · " + j.encoder if ok else (j.error.splitlines()[0] if j.error else j.status)
        results["video"] = {"ok": all(v.startswith("ok") for v in video.values()), "presets": video}
        results["inputs_untouched"] = all(os.path.getsize(p) > 0 for p in (tone, clip))
    except Exception as exc:  # noqa: BLE001  (a report, never a crash)
        results["error"] = f"{exc.__class__.__name__}: {exc}"
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return results


def report() -> dict:
    from .settings import Settings
    s = Settings.load()
    info = ff.locate(s.ffmpeg_variant, s.ffmpeg_custom)
    rep: dict = {
        "app": APP_NAME, "version": APP_VERSION, "frozen": bool(getattr(sys, "frozen", False)),
        "python": sys.version.split()[0], "platform": sys.platform,
        "config_path": config.config_path(), "migrated_from": s.migrated_from,
        "ffmpeg": {"path": info.path, "source": info.source, "version": info.version, "licence": info.licence},
        "gpl_python_modules": [m for m in ("mutagen", "mediafile", "taglib") if importlib.util.find_spec(m)],
        "network": "none unless you click Check for updates (or switch the start-up check on)",
    }
    if info.ok:
        enc = ff.list_encoders(info.path)
        rep["ffmpeg"]["ffprobe"] = ff.ffprobe_for(info.path)
        rep["ffmpeg"]["offline_guard"] = ff.supports_whitelist(info.path)
        rep["encoders"] = {e: (e in enc) and (e not in ff.HW_H264 or ff.encoder_works(info.path, e)) for e in WATCHED}
        rep["self_check"] = self_check(info.path)
    else:
        rep["self_check"] = {"error": "ffmpeg not found"}
    sc = rep["self_check"]
    rep["passed"] = bool(info.ok and not rep["gpl_python_modules"] and not sc.get("error")
                         and all(v.get("ok", True) for v in sc.values() if isinstance(v, dict)))
    return rep


def run(out_path: str | None = None) -> int:
    rep = report()
    text = json.dumps(rep, indent=2, ensure_ascii=False)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        try:
            print(text)
        except (OSError, AttributeError):     # windowed exe without a console
            pass
    return 0 if rep["passed"] else 1
