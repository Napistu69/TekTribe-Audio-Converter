"""End-to-end test: real WAV master -> M4A / MP3 / Opus / FLAC, verified with ffprobe and mutagen.

Run:  python tests/test_converter.py      (or: python -m unittest tests.test_converter -v)
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from tektribe_converter.engine import ConvertOptions, Converter, SafetyError, SourceGuard  # noqa: E402
from tektribe_converter.ffmpeg_locator import locate  # noqa: E402
from tektribe_converter.models import AlbumMeta, probe_source  # noqa: E402
from tektribe_converter.presets import OutputSpec  # noqa: E402

SR, SECS = 48_000, 2.0
LYRICS = "Line one of the test lyric\nLine two, SoL within, SoL without"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_wav(path):
    """2 s, 48 kHz, 16-bit stereo: a chord plus light noise so encoders actually spend bits."""
    rnd = random.Random(7)
    n = int(SR * SECS)
    frames = bytearray()
    for i in range(n):
        t = i / SR
        base = 0.18 * math.sin(2 * math.pi * 220 * t) + 0.12 * math.sin(2 * math.pi * 329.6 * t) \
            + 0.08 * math.sin(2 * math.pi * 1760 * t)
        l = base + 0.10 * (rnd.random() * 2 - 1)
        r = base * 0.9 + 0.10 * (rnd.random() * 2 - 1)
        frames += struct.pack("<hh", int(max(-1, min(1, l)) * 32767), int(max(-1, min(1, r)) * 32767))
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(bytes(frames))


def make_cover(path):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (300, 300), "#07090C")
    d = ImageDraw.Draw(img)
    d.ellipse((40, 40, 260, 260), outline="#D9A441", width=14)
    d.line((70, 150, 110, 110, 150, 190, 190, 120, 230, 150), fill="#1FB5A8", width=8)
    img.save(path, "PNG")


def audio_kbps(path):
    """Audio-only bitrate from summed packet sizes (excludes container overhead and cover art)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "packet=size",
                          "-of", "csv=p=0", path], capture_output=True, text=True, check=True).stdout
    total = 0
    for line in out.split():
        total += int(line.strip(","))
    return total * 8 / SECS


def ffprobe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


class ConverterE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ff = locate()
        if not cls.ff.ok or not shutil.which("ffprobe"):
            raise unittest.SkipTest("ffmpeg / ffprobe not found; end-to-end tests skipped")
        cls.tmp = tempfile.mkdtemp(prefix="taconv-test-")
        cls.src_dir = os.path.join(cls.tmp, "masters")
        cls.out_dir = os.path.join(cls.tmp, "out")
        os.makedirs(cls.src_dir)
        cls.wav = os.path.join(cls.src_dir, "Illuminate the Masses (Master).wav")
        cls.cover_path = os.path.join(cls.tmp, "cover.png")
        make_wav(cls.wav)
        make_cover(cls.cover_path)
        with open(cls.cover_path, "rb") as fh:
            cls.cover_bytes = fh.read()
        cls.src_sha_before = sha256(cls.wav)
        cls.src_mtime_before = os.stat(cls.wav).st_mtime_ns
        cls.src_listing_before = sorted(os.listdir(cls.src_dir))

        track = probe_source(cls.wav)
        track.title = "Illuminate the Masses"
        track.track_no = 3
        track.lyrics = LYRICS
        cls.track = track
        cls.album = AlbumMeta(artist="TekTribe", album="TekTribe Music Singles", album_artist="TekTribe",
                              year="2026", genre="Tribecore", comment="Sovereign test render",
                              cover_path=cls.cover_path)
        cls.specs = [OutputSpec("m4a_256"), OutputSpec("mp3_320"), OutputSpec("mp3_v0"),
                     OutputSpec("opus_160", ".opus"), OutputSpec("opus_128", ".ogg"), OutputSpec("flac_8")]
        cls.events = []
        conv = Converter(cls.ff.path, cls.album, [track], ConvertOptions(out_dir=cls.out_dir, specs=cls.specs),
                         on_event=lambda kind, **kw: cls.events.append(kind))
        cls.jobs = conv.run()
        cls.by_key = {(j.spec.preset_key, j.spec.extension): j for j in cls.jobs}
        cls.report = []

    @classmethod
    def tearDownClass(cls):
        print("\n=== Output report ===")
        for line in cls.report:
            print(line)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ---------- helpers ----------
    def job(self, key, ext):
        j = self.by_key[(key, ext)]
        self.assertEqual(j.status, "done", j.error)
        self.assertTrue(os.path.isfile(j.final_path))
        return j.final_path

    def check_probe(self, path, codec, target_bps=None, tol=(0.80, 1.10)):
        info = ffprobe(path)
        audio = [s for s in info["streams"] if s["codec_type"] == "audio"]
        self.assertEqual(len(audio), 1, "exactly one audio stream")
        st = audio[0]
        self.assertEqual(st["codec_name"], codec)
        self.assertEqual(int(st["channels"]), 2)
        dur = float(info["format"]["duration"])
        self.assertAlmostEqual(dur, SECS, delta=0.08, msg=f"duration {dur}")
        br = audio_kbps(path)
        if target_bps:
            self.assertGreater(br, target_bps * tol[0], f"bitrate {br} too low for {target_bps}")
            self.assertLess(br, target_bps * tol[1], f"bitrate {br} too high for {target_bps}")
        self.report.append(f"{os.path.relpath(path, self.out_dir):45s} codec={st['codec_name']:8s} "
                           f"rate={st.get('sample_rate')} dur={dur:.3f}s audio={br/1000:.1f} kbps (ffprobe tag {st.get('bit_rate', 'n/a')}) "
                           f"size={os.path.getsize(path)} B")
        return info, st

    def check_cover(self, data, mime, width=None, height=None):
        from PIL import Image
        self.assertEqual(data, self.cover_bytes, "cover bytes identical to source PNG")
        self.assertEqual(mime, "image/png")
        img = Image.open(io.BytesIO(data))
        self.assertEqual(img.size, (300, 300))
        if width is not None:
            self.assertEqual((width, height), (300, 300))

    # ---------- tests ----------
    def test_00_layout(self):
        self.assertEqual([e for e in self.events if e in ("start", "finished")], ["start", "finished"])
        rel = sorted(os.path.relpath(j.final_path, self.out_dir) for j in self.jobs)
        self.assertEqual(rel, sorted([
            os.path.join("FLAC", "03 - Illuminate the Masses.flac"),
            os.path.join("M4A", "03 - Illuminate the Masses.m4a"),
            os.path.join("MP3", "03 - Illuminate the Masses [320k].mp3"),
            os.path.join("MP3", "03 - Illuminate the Masses [V0].mp3"),
            os.path.join("Opus", "03 - Illuminate the Masses [128k].ogg"),
            os.path.join("Opus", "03 - Illuminate the Masses [160k].opus"),
        ]))
        leftovers = [f for _, _, fs in os.walk(self.out_dir) for f in fs if f.endswith(".part")]
        self.assertEqual(leftovers, [])

    def test_m4a(self):
        from mutagen.mp4 import MP4, MP4Cover
        p = self.job("m4a_256", ".m4a")
        self.check_probe(p, "aac", 256_000, tol=(0.70, 1.10))
        with open(p, "rb") as fh:  # +faststart: moov before mdat
            head = fh.read(4096)
        self.assertIn(b"moov", head, "moov atom at front (+faststart)")
        t = MP4(p).tags
        self.assertEqual(t["\xa9nam"], ["Illuminate the Masses"])
        self.assertEqual(t["\xa9ART"], ["TekTribe"])
        self.assertEqual(t["\xa9alb"], ["TekTribe Music Singles"])
        self.assertEqual(t["aART"], ["TekTribe"])
        self.assertEqual(t["\xa9day"], ["2026"])
        self.assertEqual(t["\xa9gen"], ["Tribecore"])
        self.assertEqual(t["\xa9cmt"], ["Sovereign test render"])
        self.assertEqual(t["trkn"], [(3, 1)])
        self.assertEqual(t["\xa9lyr"], [LYRICS])
        cov = t["covr"][0]
        self.assertEqual(cov.imageformat, MP4Cover.FORMAT_PNG)
        self.check_cover(bytes(cov), "image/png")

    def _check_mp3_tags(self, p):
        from mutagen.id3 import ID3
        tags = ID3(p)
        self.assertEqual(tags.version[:2], (2, 3), "ID3v2.3")
        with open(p, "rb") as fh:
            self.assertEqual(fh.read(5), b"ID3\x03\x00")
        self.assertEqual(str(tags["TIT2"]), "Illuminate the Masses")
        self.assertEqual(str(tags["TPE1"]), "TekTribe")
        self.assertEqual(str(tags["TALB"]), "TekTribe Music Singles")
        self.assertEqual(str(tags["TPE2"]), "TekTribe")
        self.assertEqual(str(tags["TDRC"]), "2026")  # stored as TYER in v2.3, mutagen upgrades on read
        self.assertEqual(str(tags["TCON"]), "Tribecore")
        self.assertEqual(str(tags["TRCK"]), "3/1")
        self.assertEqual(tags.getall("COMM")[0].text, ["Sovereign test render"])
        self.assertEqual(tags.getall("USLT")[0].text, LYRICS)
        apic = tags.getall("APIC")[0]
        self.assertEqual(apic.type, 3)
        self.check_cover(apic.data, apic.mime)
        with open(p, "rb") as fh:
            raw = fh.read(20000)
        self.assertTrue(b"TYER" in raw and b"TDRC" not in raw, "year stored as v2.3 TYER")

    def test_mp3_320_cbr(self):
        p = self.job("mp3_320", ".mp3")
        self.check_probe(p, "mp3", 320_000, tol=(0.97, 1.03))
        self._check_mp3_tags(p)

    def test_mp3_v0(self):
        p = self.job("mp3_v0", ".mp3")
        info, st = self.check_probe(p, "mp3")
        br = audio_kbps(p)
        self.assertGreater(br, 150_000, "V0 VBR should land well above 150 kbps on this signal")
        self._check_mp3_tags(p)

    def _check_vorbis(self, tags):
        self.assertEqual(tags["TITLE"], ["Illuminate the Masses"])
        self.assertEqual(tags["ARTIST"], ["TekTribe"])
        self.assertEqual(tags["ALBUM"], ["TekTribe Music Singles"])
        self.assertEqual(tags["ALBUMARTIST"], ["TekTribe"])
        self.assertEqual(tags["DATE"], ["2026"])
        self.assertEqual(tags["GENRE"], ["Tribecore"])
        self.assertEqual(tags["COMMENT"], ["Sovereign test render"])
        self.assertEqual(tags["TRACKNUMBER"], ["3"])
        self.assertEqual(tags["LYRICS"], [LYRICS])

    def _check_opus(self, p, target):
        from mutagen.flac import Picture
        from mutagen.oggopus import OggOpus
        info, st = self.check_probe(p, "opus", target, tol=(0.60, 1.30))
        self.assertEqual(int(st["sample_rate"]), 48000)
        o = OggOpus(p)
        self._check_vorbis(o.tags)
        pic = Picture(base64.b64decode(o.tags["METADATA_BLOCK_PICTURE"][0]))
        self.assertEqual(pic.type, 3)
        self.assertEqual(pic.depth, 24)
        self.check_cover(pic.data, pic.mime, pic.width, pic.height)

    def test_opus_160(self):
        self._check_opus(self.job("opus_160", ".opus"), 160_000)

    def test_ogg_128(self):
        self._check_opus(self.job("opus_128", ".ogg"), 128_000)

    def test_flac(self):
        from mutagen.flac import FLAC
        p = self.job("flac_8", ".flac")
        info, st = self.check_probe(p, "flac")
        self.assertEqual(int(st["sample_rate"]), 48000)
        f = FLAC(p)
        self._check_vorbis(f.tags)
        pic = f.pictures[0]
        self.assertEqual(len(f.pictures), 1)
        self.assertEqual(pic.type, 3)
        self.check_cover(pic.data, pic.mime, pic.width, pic.height)
        # lossless: decoded PCM identical to the master
        def pcm(path):
            return subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "s16le", "-"],
                                  capture_output=True, check=True).stdout
        self.assertEqual(hashlib.sha256(pcm(p)).hexdigest(), hashlib.sha256(pcm(self.wav)).hexdigest(),
                         "FLAC decodes bit-identical to the WAV")

    def test_source_untouched(self):
        self.assertEqual(sha256(self.wav), self.src_sha_before)
        self.assertEqual(os.stat(self.wav).st_mtime_ns, self.src_mtime_before)
        self.assertEqual(sorted(os.listdir(self.src_dir)), self.src_listing_before, "nothing written into source folder")
        self.report.append(f"source SHA-256 before/after: {self.src_sha_before} (unchanged)")

    def test_guard_refuses_source_as_target(self):
        g = SourceGuard([self.wav])
        with self.assertRaises(SafetyError):
            g.check_target(self.wav)
        with self.assertRaises(SafetyError):  # different spelling of the same path
            g.check_target(os.path.join(self.src_dir, ".", os.path.basename(self.wav)))
        link = os.path.join(self.tmp, "alias.wav")
        os.link(self.wav, link)  # hard link elsewhere = same file
        with self.assertRaises(SafetyError):
            g.check_target(link)
        os.remove(link)

    def test_guard_refuses_output_in_source_folder(self):
        for bad in (self.src_dir, os.path.join(self.src_dir, "converted"), self.wav):
            conv = Converter(self.ff.path, self.album, [self.track],
                             ConvertOptions(out_dir=bad, specs=[OutputSpec("flac_8")]))
            with self.assertRaises(SafetyError):
                conv.run()
        self.assertEqual(sha256(self.wav), self.src_sha_before)
        self.assertEqual(sorted(os.listdir(self.src_dir)), self.src_listing_before)

    def test_never_overwrites_existing_output(self):
        out = os.path.join(self.tmp, "single")
        os.makedirs(out)
        clash = os.path.join(out, "03 - Illuminate the Masses.flac")
        with open(clash, "wb") as fh:
            fh.write(b"keep me")
        jobs = Converter(self.ff.path, self.album, [self.track],
                         ConvertOptions(out_dir=out, specs=[OutputSpec("flac_8")])).run()
        with open(clash, "rb") as fh:
            self.assertEqual(fh.read(), b"keep me")
        self.assertEqual(os.path.basename(jobs[0].final_path), "03 - Illuminate the Masses (2).flac")
        self.assertEqual(os.path.dirname(jobs[0].final_path), out, "single format writes directly, no subfolder")

    def test_cancel_leaves_no_partial_files(self):
        import threading
        long_wav = os.path.join(self.tmp, "long_src", "long.wav")
        os.makedirs(os.path.dirname(long_wav))
        data = 600 * SR * 4  # 10 min silent 16-bit stereo, sparse
        with open(long_wav, "wb") as fh:
            fh.write(b"RIFF" + struct.pack("<I", 36 + data) + b"WAVEfmt " +
                     struct.pack("<IHHIIHH", 16, 1, 2, SR, SR * 4, 4, 16) + b"data" + struct.pack("<I", data))
            fh.truncate(44 + data)
        t = probe_source(long_wav)
        t.track_no = 1
        out = os.path.join(self.tmp, "cancelled")
        cancel = threading.Event()
        conv = Converter(self.ff.path, self.album, [t], ConvertOptions(out_dir=out, specs=[OutputSpec("flac_8")]),
                         on_event=lambda kind, **kw: kind == "progress" and conv.stop(), cancel=cancel)
        jobs = conv.run()
        self.assertEqual(jobs[0].status, "cancelled")
        files = [f for _, _, fs in os.walk(out) for f in fs] if os.path.isdir(out) else []
        self.assertEqual(files, [], "no partial output after cancel")


if __name__ == "__main__":
    unittest.main(verbosity=2)
