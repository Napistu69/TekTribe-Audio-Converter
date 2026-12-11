"""Real ffmpeg conversions: every audio format, every video preset, target sizes, rewrap, extract, loudness, the
offline guard, and the never-overwrite / never-touch-the-originals rules."""
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import threading

import pytest

from tekshift import engine, media
from tekshift import ffmpeg as ff
from tekshift.presets import AUDIO_PRESETS, VIDEO_PRESETS, OutputSpec

from conftest import ROOT, make


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def items_from(ffmpeg, *paths):
    return [media.probe(ffmpeg, str(p)) for p in paths]


@pytest.fixture
def src(tmp_path, media_dir):
    """A private copy of the test media (so tests may check the originals are untouched)."""
    d = tmp_path / "src"
    shutil.copytree(media_dir, d)
    return d


def run_audio(ffmpeg, items, out, **kw):
    opt = engine.AudioOptions(**kw)
    jobs = engine.plan_audio(items, str(out), opt)
    engine.Runner(ffmpeg).run(jobs, audio=opt)
    return jobs


def run_video(ffmpeg, items, out, key, **kw):
    opt = engine.VideoOptions(key, **kw)
    jobs = engine.plan_video(items, str(out), opt)
    engine.Runner(ffmpeg).run(jobs, video=opt)
    return jobs


# ---- probing -------------------------------------------------------------------------------------
def test_probe_tells_audio_from_video(ffmpeg, src):
    a, v, s = items_from(ffmpeg, src / "01 First Song.wav", src / "clip.mp4", src / "silent.webm")
    assert (a.kind, a.sample_rate, a.channels, round(a.duration)) == ("audio", 44100, 2, 3)
    assert (v.kind, v.width, v.height, v.acodec) == ("video", 1280, 720, "aac")
    assert s.kind == "video" and not s.has_audio
    assert a.title == "First Song" and a.track_no == 1          # "01 First Song" -> track 1, "First Song"


def test_folders_expand_to_media_only(src):
    found = [os.path.basename(p) for p in media.expand([str(src)])]
    assert "notes.txt" not in found and "cover.jpg" not in found
    assert {"clip.mp4", "second.flac", "01 First Song.wav"} <= set(found)


def test_unreadable_file_is_reported_not_crashed(ffmpeg, src):
    bad = src / "broken.mp3"
    bad.write_bytes(b"\x00" * 300)
    item = media.probe(ffmpeg, str(bad))
    assert item.error
    jobs = engine.plan_audio([item], str(src.parent / "out"), engine.AudioOptions([OutputSpec("mp3_192")]))
    assert jobs[0].status == engine.SKIPPED


# ---- audio ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("key,ext,codec", [("mp3_320", ".mp3", "mp3"), ("m4a_256", ".m4a", "aac"),
                                           ("opus_160", ".opus", "opus"), ("ogg_q5", ".ogg", "vorbis"),
                                           ("flac_8", ".flac", "flac"), ("alac", ".m4a", "alac"),
                                           ("wav", ".wav", "pcm_s16le")])
def test_every_audio_format(ffmpeg, src, tmp_path, key, ext, codec):
    jobs = run_audio(ffmpeg, items_from(ffmpeg, src / "01 First Song.wav"), tmp_path / "out", specs=[OutputSpec(key)])
    j = jobs[0]
    assert j.status == engine.DONE, j.error
    assert j.final_path.endswith(ext)
    back = media.probe(ffmpeg, j.final_path)
    assert back.acodec == codec
    assert abs(back.duration - 3.0) < 0.1


def test_opus_in_ogg_container(ffmpeg, src, tmp_path):
    jobs = run_audio(ffmpeg, items_from(ffmpeg, src / "third.mp3"), tmp_path / "out",
                     specs=[OutputSpec("opus_128", ".ogg")])
    assert jobs[0].status == engine.DONE and jobs[0].final_path.endswith(".ogg")
    assert media.probe(ffmpeg, jobs[0].final_path).acodec == "opus"


def test_many_formats_go_into_folders_per_format(ffmpeg, src, tmp_path):
    items = items_from(ffmpeg, src / "01 First Song.wav", src / "second.flac")
    jobs = run_audio(ffmpeg, items, tmp_path / "out",
                     specs=[OutputSpec("mp3_320"), OutputSpec("mp3_v0"), OutputSpec("flac_8")])
    assert all(j.status == engine.DONE for j in jobs)
    rel = sorted(os.path.relpath(j.final_path, tmp_path / "out") for j in jobs)
    assert rel == sorted([os.path.join("FLAC", "01 - First Song.flac"), os.path.join("FLAC", "02 - Second Song.flac"),
                          os.path.join("MP3", "01 - First Song [320k].mp3"), os.path.join("MP3", "01 - First Song [V0].mp3"),
                          os.path.join("MP3", "02 - Second Song [320k].mp3"), os.path.join("MP3", "02 - Second Song [V0].mp3")])


def test_sample_rate_channels_and_bit_depth(ffmpeg, src, tmp_path):
    jobs = run_audio(ffmpeg, items_from(ffmpeg, src / "01 First Song.wav"), tmp_path / "out",
                     specs=[OutputSpec("flac_8"), OutputSpec("wav")], sample_rate=48000, channels=1, bit_depth=24)
    for j in jobs:
        assert j.status == engine.DONE, j.error
        back = media.probe(ffmpeg, j.final_path)
        assert (back.sample_rate, back.channels, back.bits) == (48000, 1, 24), j.family


def test_opus_and_mp3_never_get_an_impossible_sample_rate(ffmpeg, src, tmp_path):
    jobs = run_audio(ffmpeg, items_from(ffmpeg, src / "01 First Song.wav"), tmp_path / "out",
                     specs=[OutputSpec("opus_128"), OutputSpec("mp3_192")], sample_rate=96000)
    assert {j.family: media.probe(ffmpeg, j.final_path).sample_rate for j in jobs} == {"Opus": 48000, "MP3": 48000}


def _integrated_lufs(ffmpeg, path):
    r = subprocess.run([ffmpeg, "-hide_banner", "-nostats", "-i", path, "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])


@pytest.mark.parametrize("key,target", [("streaming", -14.0), ("ebu", -23.0)])
def test_loudness_normalisation_two_pass(ffmpeg, src, tmp_path, key, target):
    jobs = run_audio(ffmpeg, items_from(ffmpeg, src / "second.flac"), tmp_path / "out",
                     specs=[OutputSpec("flac_8")], loudness=key)
    assert jobs[0].status == engine.DONE, jobs[0].error
    assert abs(_integrated_lufs(ffmpeg, jobs[0].final_path) - target) < 0.6


def test_extract_audio_from_video_in_audio_mode(ffmpeg, src, tmp_path):
    jobs = run_audio(ffmpeg, items_from(ffmpeg, src / "clip.mp4", src / "silent.webm"), tmp_path / "out",
                     specs=[OutputSpec("mp3_192")], tags="keep")
    assert jobs[0].status == engine.DONE and media.probe(ffmpeg, jobs[0].final_path).kind == "audio"
    assert jobs[1].status == engine.SKIPPED and "No sound" in jobs[1].note


# ---- video ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("key,ext,vcodec", [("mp4_1080", ".mp4", "h264"), ("mp4_720", ".mp4", "h264"),
                                            ("web_share", ".mp4", "h264"), ("webm_vp9", ".webm", "vp9"),
                                            ("mkv_av1", ".mkv", "av1")])
def test_video_presets(ffmpeg, src, tmp_path, key, ext, vcodec):
    if vcodec == "av1" and not ({"libsvtav1", "libaom-av1"} & ff.list_encoders(ffmpeg)):
        pytest.skip("no AV1 encoder in this ffmpeg")
    j = run_video(ffmpeg, items_from(ffmpeg, src / "clip.mp4"), tmp_path / "out", key)[0]
    assert j.status == engine.DONE, j.error
    assert j.final_path.endswith(ext) and j.encoder
    back = media.probe(ffmpeg, j.final_path)
    assert back.vcodec == vcodec and back.has_audio
    assert (back.width, back.height) == (1280, 720)            # the 720p source is never upscaled


def test_scaling_keeps_shape_and_never_upscales():
    assert engine.scaled_size(1920, 1080, 720) == (1280, 720)
    assert engine.scaled_size(1080, 1920, 720) == (720, 1280)
    assert engine.scaled_size(640, 360, 720) is None


def test_video_is_scaled_down(ffmpeg, src, tmp_path):
    big = src / "big.mp4"
    make(ffmpeg, "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=25:d=2", "-c:v", "libvpx-vp9", "-deadline", "realtime",
         str(big.with_suffix(".webm")))
    j = run_video(ffmpeg, items_from(ffmpeg, big.with_suffix(".webm")), tmp_path / "out", "mp4_720")[0]
    assert j.status == engine.DONE, j.error
    back = media.probe(ffmpeg, j.final_path)
    assert (back.width, back.height) == (1280, 720)


@pytest.fixture(scope="module")
def busy_clip(tmp_path_factory, ffmpeg):
    """20 s of noisy 1080p, about 50 MB: far bigger than 8 or 20 MB unless TekShift aims for the size."""
    d = tmp_path_factory.mktemp("busy")
    p = d / "busy.mkv"
    make(ffmpeg, "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=20,noise=alls=40:allf=t",
         "-f", "lavfi", "-i", "sine=f=300:d=20", "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8",
         "-b:v", "20M", "-c:a", "libopus", "-shortest", str(p))
    return p


@pytest.mark.parametrize("key,limit_mb", [("discord_20", 20), ("discord_8", 8)])
def test_discord_target_size(ffmpeg, busy_clip, tmp_path, key, limit_mb):
    item = items_from(ffmpeg, busy_clip)[0]
    assert item.size > limit_mb * 1024 * 1024
    j = run_video(ffmpeg, [item], tmp_path / "out", key)[0]
    assert j.status == engine.DONE, j.error
    size = os.path.getsize(j.final_path)
    assert size <= limit_mb * 1024 * 1024
    assert size >= limit_mb * 1024 * 1024 * 0.4, "it should use the room it has, not undershoot wildly"
    assert f"[Discord {limit_mb}MB]" in os.path.basename(j.final_path)


def test_target_size_maths():
    assert engine.target_video_kbps(20, 60, 96) == int(20 * 8192 * 0.95 / 60 - 96)
    assert engine.target_video_kbps(8, 0, 64) == 0


def test_target_size_refuses_hopeless_lengths(ffmpeg, src, tmp_path):
    item = items_from(ffmpeg, src / "clip.mp4")[0]
    item.duration = 4 * 3600
    j = run_video(ffmpeg, [item], tmp_path / "out", "discord_8")[0]
    assert j.status == engine.ERROR and "Too long" in j.error


def test_rewrap_copies_streams_without_reencoding(ffmpeg, src, tmp_path):
    item = items_from(ffmpeg, src / "clip.mp4")[0]
    j = run_video(ffmpeg, [item], tmp_path / "out", "remux_mkv")[0]
    assert j.status == engine.DONE and j.encoder == "Stream copy"
    back = media.probe(ffmpeg, j.final_path)
    assert (back.vcodec, back.acodec, back.width) == (item.vcodec, item.acodec, item.width)
    j = run_video(ffmpeg, items_from(ffmpeg, src / "clip_vp9.mkv"), tmp_path / "out", "remux_mp4")[0]
    assert j.status == engine.DONE, j.error


def test_rewrap_explains_when_the_container_cannot_take_the_codec(ffmpeg, src, tmp_path):
    item = items_from(ffmpeg, src / "clip.mp4")[0]
    item.vcodec = "theora"
    assert "can't go into MP4" in engine.remux_problem(item, "mp4")
    opt = engine.VideoOptions("remux_mp4")
    jobs = engine.plan_video([item], str(tmp_path / "out"), opt)
    engine.Runner(ffmpeg).run(jobs, video=opt)
    assert jobs[0].status == engine.ERROR and "Rewrap to MKV" in jobs[0].error


def test_extract_audio_keeps_the_original_sound(ffmpeg, src, tmp_path):
    items = items_from(ffmpeg, src / "clip.mp4", src / "clip_vp9.mkv", src / "second.flac", src / "silent.webm")
    jobs = run_video(ffmpeg, items, tmp_path / "out", "extract_audio")
    assert [os.path.basename(j.final_path) for j in jobs[:2]] == ["clip.m4a", "clip_vp9.opus"]
    assert [media.probe(ffmpeg, j.final_path).acodec for j in jobs[:2]] == ["aac", "opus"]
    assert jobs[2].status == engine.SKIPPED and "Already an audio file" in jobs[2].note
    assert jobs[3].status == engine.SKIPPED


def test_audio_files_are_skipped_in_video_mode(ffmpeg, src, tmp_path):
    jobs = engine.plan_video(items_from(ffmpeg, src / "third.mp3"), str(tmp_path / "out"), engine.VideoOptions())
    assert jobs[0].status == engine.SKIPPED and "Audio mode" in jobs[0].note


def test_strip_metadata(ffmpeg, src, tmp_path):
    clip = src / "titled.mp4"
    make(ffmpeg, "-i", str(src / "clip.mp4"), "-c", "copy", "-metadata", "title=Secret place", str(clip))
    j = run_video(ffmpeg, items_from(ffmpeg, clip), tmp_path / "out", "remux_mkv", strip_metadata=True)[0]
    assert "title" not in media.probe(ffmpeg, j.final_path).tags
    j = run_video(ffmpeg, items_from(ffmpeg, clip), tmp_path / "out2", "remux_mkv")[0]
    assert media.probe(ffmpeg, j.final_path).tags.get("title") == "Secret place"


def test_h264_encoder_order_prefers_gpu_then_openh264(monkeypatch, ffmpeg):
    monkeypatch.setattr(ff, "encoder_works", lambda f, e: e == "h264_qsv")
    enc = frozenset({"libopenh264", "h264_nvenc", "h264_qsv"})
    assert engine.h264_order(enc, ffmpeg, "auto", gpl=False) == ["h264_qsv", "libopenh264"]
    assert engine.h264_order(enc, ffmpeg, "cpu", gpl=False) == ["libopenh264"]
    assert engine.h264_order(enc | {"libx264"}, ffmpeg, "auto", gpl=True)[0] == "libx264"


def test_failed_gpu_job_is_redone_on_the_cpu(monkeypatch, ffmpeg, src, tmp_path):
    """A GPU encoder that passed its test encode but fails on the real job: the job is redone on the CPU."""
    real_pick, real_args = engine.pick_video_encoder, engine.video_codec_args
    monkeypatch.setattr(engine, "pick_video_encoder",
                        lambda vp, e, f, h, g: ["h264_broken_gpu"] + real_pick(vp, e, f, "cpu", g))
    monkeypatch.setattr(engine, "video_codec_args",
                        lambda enc, *a: ["-c:v", "no_such_encoder"] if enc == "h264_broken_gpu" else real_args(enc, *a))
    j = run_video(ffmpeg, items_from(ffmpeg, src / "clip_vp9.mkv"), tmp_path / "out", "mp4_720")[0]
    assert j.status == engine.DONE, j.error
    assert "used the CPU instead" in j.note


# ---- offline guard -------------------------------------------------------------------------------
def test_ffmpeg_may_only_open_local_files(ffmpeg, tmp_path):
    assert ff.supports_whitelist(ffmpeg)
    playlist = tmp_path / "sneaky.m3u8"
    playlist.write_text("#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nhttp://127.0.0.1:9/a.ts\n#EXT-X-ENDLIST\n")
    with pytest.raises(ff.FFmpegError):
        ff.run_ffmpeg([ffmpeg, *ff.input_args(ffmpeg, str(playlist)), "-f", "null", "-"])
    job = engine.Job(media.MediaItem(str(tmp_path / "x.mp4"), kind="video"), "video", str(tmp_path / "o.mkv"), "x",
                     vpreset="remux_mkv")
    cmd = engine.build_video_cmd(ffmpeg, job, engine.VideoOptions("remux_mkv"), str(tmp_path / "o.mkv"), "copy")
    assert cmd.count("-protocol_whitelist") == 2 and cmd.count("file,crypto,data,pipe") == 2


def test_the_only_network_code_is_the_update_check():
    hits = []
    for folder, _, files in os.walk(os.path.join(ROOT, "tekshift")):
        for name in files:
            if name.endswith(".py"):
                text = open(os.path.join(folder, name), encoding="utf-8").read()
                if re.search(r"^\s*(import|from)\s+(urllib|http\.client|socket|requests)\b", text, re.M):
                    hits.append(name)
    assert hits == ["updates.py"]


# ---- never overwrite, never touch the originals -------------------------------------------------------
def test_never_overwrites_an_existing_file(ffmpeg, src, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "01 - First Song.mp3").write_bytes(b"mine")
    j = run_audio(ffmpeg, items_from(ffmpeg, src / "01 First Song.wav"), out, specs=[OutputSpec("mp3_192")])[0]
    assert (out / "01 - First Song.mp3").read_bytes() == b"mine"
    assert os.path.basename(j.final_path) == "01 - First Song (2).mp3"
    assert not [p for p in os.listdir(out) if p.endswith(".part")]


def test_place_no_overwrite_even_if_the_name_appears_late(tmp_path):
    made = tmp_path / "made.bin"
    made.write_bytes(b"new")
    target = tmp_path / "out" / "a.bin"
    guard = engine.SourceGuard([])
    first = engine.place_no_overwrite(str(made), str(target), guard)
    second = engine.place_no_overwrite(str(made), str(target), guard)
    assert (os.path.basename(first), os.path.basename(second)) == ("a.bin", "a (2).bin")


def test_originals_are_untouched(ffmpeg, src, tmp_path):
    files = [src / "01 First Song.wav", src / "clip.mp4"]
    before = {p: (sha(p), os.path.getmtime(p)) for p in files}
    run_audio(ffmpeg, items_from(ffmpeg, *files), tmp_path / "out", specs=[OutputSpec("flac_8")])
    run_video(ffmpeg, items_from(ffmpeg, files[1]), tmp_path / "out", "mp4_720")
    assert {p: (sha(p), os.path.getmtime(p)) for p in files} == before


def test_output_folder_may_not_be_a_source_folder(ffmpeg, src):
    items = items_from(ffmpeg, src / "01 First Song.wav")
    for bad in (src, src / "inside"):
        with pytest.raises(engine.SafetyError):
            engine.plan_audio(items, str(bad), engine.AudioOptions([OutputSpec("mp3_192")]))
    with pytest.raises(engine.SafetyError):
        engine.SourceGuard([str(src / "clip.mp4")]).check_target(str(src / "clip.mp4"))


def test_cancel_stops_and_leaves_nothing_behind(ffmpeg, busy_clip, tmp_path):
    item = items_from(ffmpeg, busy_clip)[0]
    opt = engine.VideoOptions("webm_vp9", quality="high")
    jobs = engine.plan_video([item], str(tmp_path / "out"), opt)
    runner = engine.Runner(ffmpeg)

    def on_change(job):
        if job.progress > 0.02:
            runner.stop()
    runner.on_change = on_change
    t = threading.Thread(target=runner.run, args=(jobs,), kwargs={"video": opt})
    t.start()
    t.join(120)
    assert jobs[0].status == engine.CANCELLED
    assert not os.path.exists(tmp_path / "out") or os.listdir(tmp_path / "out") == []


def test_progress_and_eta_are_reported(ffmpeg, src, tmp_path):
    item = items_from(ffmpeg, src / "clip.mp4")[0]
    opt = engine.VideoOptions("webm_vp9")
    jobs = engine.plan_video([item], str(tmp_path / "out"), opt)
    seen = []
    engine.Runner(ffmpeg, on_change=lambda j: seen.append((j.status, j.progress))).run(jobs, video=opt)
    progress = [p for s, p in seen if s == engine.RUNNING]
    assert progress == sorted(progress) and max(progress) > 0.5
    assert jobs[0].status == engine.DONE


# ---- licence -------------------------------------------------------------------------------------
def test_no_gpl_python_code():
    assert importlib.util.find_spec("mutagen") is None
    reqs = open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8").read().lower()
    assert not re.search(r"^\s*(mutagen|mediafile|pytaglib)", reqs, re.M)
    for folder, _, files in os.walk(os.path.join(ROOT, "tekshift")):
        for name in files:
            if name.endswith(".py"):
                text = open(os.path.join(folder, name), encoding="utf-8").read()
                assert not re.search(r"^\s*(import|from)\s+(mutagen|mediafile|taglib)", text, re.M), name


def test_presets_use_no_gpl_or_nonfree_encoders():
    used = set()
    for p in AUDIO_PRESETS.values():
        args = list(p.codec_args)
        used.add(args[args.index("-c:a") + 1])
    for key in VIDEO_PRESETS:
        for enc in ("libopenh264", "libvpx-vp9", "libsvtav1"):
            used.update(a for a in engine.video_codec_args(enc, "balanced", 720) if a.startswith("lib"))
    assert not used & {"libx264", "libx265", "libfdk_aac"}
