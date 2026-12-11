"""Tags, lyrics and cover art written by ffmpeg, read back with ffprobe and checked in the raw bytes."""
import base64
import os
import struct

import pytest
from PIL import Image

from tekshift import engine, media
from tekshift.presets import OutputSpec
from tekshift.tagger import AlbumMeta, Cover, TrackMeta, _escape, flac_picture_block, load_cover, text_fields

LYRICS = "First line\nSecond line = equals; semi # hash \\ backslash\nÜñíçødé ✓ ॐ"
FORMATS = [("mp3_192", "MP3"), ("m4a_192", "M4A"), ("flac_8", "FLAC"), ("opus_128", "Opus"), ("ogg_q5", "OGG"),
           ("alac", "ALAC")]


def tag_run(ffmpeg, media_dir, tmp_path, keys, cover="cover.jpg"):
    item = media.probe(ffmpeg, str(media_dir / "01 First Song.wav"))
    item.title, item.track_no, item.lyrics = "Sông = one; #1", 3, LYRICS
    meta = AlbumMeta(artist="Napištu", album="Ākāśa Sessions", album_artist="TekTribe", year="2026",
                     genre="Ambient", comment="Made with TekShift", cover_path=str(media_dir / cover) if cover else "")
    opt = engine.AudioOptions([OutputSpec(k) for k in keys], album=meta)
    jobs = engine.plan_audio([item], str(tmp_path / "out"), opt)
    engine.Runner(ffmpeg).run(jobs, audio=opt)
    return jobs


@pytest.mark.parametrize("key,family", FORMATS)
def test_tags_lyrics_and_cover_round_trip(ffmpeg, media_dir, tmp_path, key, family):
    j = tag_run(ffmpeg, media_dir, tmp_path, [key])[0]
    assert j.status == engine.DONE, j.error
    back = media.probe(ffmpeg, j.final_path)
    t = back.tags
    assert back.title == "Sông = one; #1"
    assert (t["artist"], t["album"], t["album_artist"], t["date"], t["genre"]) == \
        ("Napištu", "Ākāśa Sessions", "TekTribe", "2026", "Ambient")
    assert t.get("comment") == "Made with TekShift"
    assert back.track_no == 3
    assert back.lyrics == LYRICS
    assert back.has_cover, f"{family}: no cover picture"


def test_mp3_frames_in_the_bytes(ffmpeg, media_dir, tmp_path):
    j = tag_run(ffmpeg, media_dir, tmp_path, ["mp3_192"])[0]
    data = open(j.final_path, "rb").read()
    assert data[:3] == b"ID3" and data[3] == 3                     # ID3v2.3, as 1.x wrote
    for frame in (b"TIT2", b"TPE1", b"TALB", b"TPE2", b"TYER", b"TCON", b"TRCK", b"COMM", b"USLT", b"APIC"):
        assert frame in data, frame
    apic = data.index(b"APIC")
    assert b"image/jpeg\x00\x03" in data[apic + 10: apic + 40]     # picture type 3 = front cover
    assert data[-128:-125] != b"TAG"                               # no ID3v1 trailer


def test_m4a_atoms_in_the_bytes(ffmpeg, media_dir, tmp_path):
    j = tag_run(ffmpeg, media_dir, tmp_path, ["m4a_192"])[0]
    data = open(j.final_path, "rb").read()
    for atom in (b"\xa9nam", b"\xa9ART", b"\xa9alb", b"aART", b"\xa9day", b"\xa9gen", b"\xa9lyr", b"trkn", b"covr"):
        assert atom in data, atom


def _flac_blocks(path):
    data = open(path, "rb").read()
    pos, blocks = 4, {}
    while True:
        hdr = data[pos]
        n = int.from_bytes(data[pos + 1:pos + 4], "big")
        blocks.setdefault(hdr & 0x7F, []).append(data[pos + 4:pos + 4 + n])
        pos += 4 + n
        if hdr & 0x80:
            return blocks


def test_flac_has_a_native_front_cover_and_track_total(ffmpeg, media_dir, tmp_path):
    j = tag_run(ffmpeg, media_dir, tmp_path, ["flac_8"])[0]
    blocks = _flac_blocks(j.final_path)
    assert struct.unpack(">I", blocks[6][0][:4])[0] == 3               # PICTURE block, type 3
    comments = blocks[4][0]
    assert b"TRACKNUMBER=3" in comments and b"TRACKTOTAL=3" in comments


def test_opus_cover_is_a_metadata_block_picture(ffmpeg, media_dir, tmp_path):
    j = tag_run(ffmpeg, media_dir, tmp_path, ["opus_128"])[0]
    data = open(j.final_path, "rb").read()
    key = b"METADATA_BLOCK_PICTURE="
    assert key in data
    start = data.index(key) + len(key)
    assert struct.unpack(">I", base64.b64decode(data[start:start + 8])[:4])[0] == 3


def test_big_cover_never_hits_the_windows_command_line_limit(ffmpeg, media_dir, tmp_path, monkeypatch):
    """A 2000 px noisy cover is over 1 MB: as base64 it could never fit on a command line, so it goes via a file."""
    big = tmp_path / "big.jpg"
    Image.frombytes("RGB", (2000, 2000), os.urandom(2000 * 2000 * 3)).save(big, quality=92)
    assert os.path.getsize(big) > 600_000
    item = media.probe(ffmpeg, str(media_dir / "01 First Song.wav"))
    opt = engine.AudioOptions([OutputSpec("opus_128"), OutputSpec("mp3_192")], album=AlbumMeta(cover_path=str(big)))
    jobs = engine.plan_audio([item], str(tmp_path / "out"), opt)
    cmds = []
    real = engine.ff.run_ffmpeg
    monkeypatch.setattr(engine.ff, "run_ffmpeg", lambda cmd, *a, **k: (cmds.append(cmd), real(cmd, *a, **k))[1])
    engine.Runner(ffmpeg).run(jobs, audio=opt)
    assert all(j.status == engine.DONE for j in jobs), [j.error for j in jobs]
    assert max(len(" ".join(c)) for c in cmds) < 8000
    assert all(media.probe(ffmpeg, j.final_path).has_cover for j in jobs)


def test_cover_downscale(media_dir, tmp_path):
    c = load_cover(str(media_dir / "cover.jpg"), 600)
    assert (c.width, c.height, c.mime) == (600, 600, "image/jpeg")
    c = load_cover(str(media_dir / "cover.png"))
    assert (c.width, c.mime) == (300, "image/png")
    gif = tmp_path / "pic.gif"
    Image.new("RGB", (10, 10)).save(gif)
    with pytest.raises(ValueError):
        load_cover(str(gif))


def test_wav_gets_text_only(ffmpeg, media_dir, tmp_path):
    j = tag_run(ffmpeg, media_dir, tmp_path, ["wav"])[0]
    back = media.probe(ffmpeg, j.final_path)
    assert back.tags.get("artist") == "Napištu" and not back.has_cover and not back.lyrics


def test_keep_and_strip_source_tags(ffmpeg, media_dir, tmp_path):
    item = media.probe(ffmpeg, str(media_dir / "second.flac"))
    for mode, want in (("keep", "Second Song"), ("strip", None)):
        opt = engine.AudioOptions([OutputSpec("mp3_192")], tags=mode)
        jobs = engine.plan_audio([item], str(tmp_path / mode), opt)
        engine.Runner(ffmpeg).run(jobs, audio=opt)
        assert media.probe(ffmpeg, jobs[0].final_path).tags.get("title") == want


def test_ffmetadata_escaping():
    assert _escape("a=b;c#d\\e\nf") == "a\\=b\\;c\\#d\\\\e\\\nf"
    assert _escape("x\r\ny") == "x\\\ny"


def test_text_fields_per_family():
    album = AlbumMeta(artist="A", album="B", album_artist="C", year="2026")
    t = TrackMeta("T", 4, "words")
    assert text_fields("MP3", album, t, 9)["track"] == "4/9"
    v = text_fields("FLAC", album, t, 9)
    assert (v["track"], v["TRACKTOTAL"]) == ("4", "9")
    w = text_fields("WAV", album, t, 9)
    assert "lyrics" not in w and "album_artist" not in w


def test_flac_picture_block_layout():
    b = flac_picture_block(Cover(b"\xff\xd8data", "image/jpeg", 10, 20, 24))
    assert struct.unpack(">I", b[:4])[0] == 3
    assert b.endswith(struct.pack(">I", 6) + b"\xff\xd8data")
