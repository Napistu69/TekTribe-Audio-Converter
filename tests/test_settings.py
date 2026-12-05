"""Settings, themes, scaling, update check and single-source-of-truth tests. No display needed.

Run:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from tektribe_converter import APP_NAME, APP_VERSION, URL_GITHUB, URL_RELEASES, config, scaling, theme, updates  # noqa: E402
from tektribe_converter.settings import FONT_SIZE_MAX, FONT_SIZE_MIN, Settings  # noqa: E402


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="taconv-settings-")
        self.cfg = os.path.join(self.tmp, "config.json")
        os.environ["TEKTRIBE_CONVERTER_CONFIG"] = self.cfg

    def tearDown(self):
        os.environ.pop("TEKTRIBE_CONVERTER_CONFIG", None)

    def test_defaults(self):
        s = Settings()
        self.assertEqual((s.font_size, s.ui_scale, s.theme), (9, 0, "emerald"))
        self.assertFalse(s.check_updates_on_startup, "startup update check must be opt-in (offline by default)")
        self.assertEqual(s.default_presets, ["m4a_256", "mp3_320", "opus_160", "flac_8"])

    def test_round_trip_keeps_other_config_keys(self):
        config.update(ffmpeg_path="C:/x/ffmpeg.exe", last_output_dir="D:/out")
        s = Settings()
        s.font_family, s.font_size, s.ui_scale, s.theme = "Cascadia Mono", 14, 200, "light"
        s.custom_accent, s.open_output_when_done = "#ff8800", True
        s.save()
        with open(self.cfg, encoding="utf-8") as fh:
            raw = json.load(fh)
        self.assertEqual(raw["ffmpeg_path"], "C:/x/ffmpeg.exe")
        self.assertEqual(raw["last_output_dir"], "D:/out")
        back = Settings.load()
        self.assertEqual((back.font_family, back.font_size, back.ui_scale, back.theme), ("Cascadia Mono", 14, 200, "light"))
        self.assertEqual(back.custom_accent, "#FF8800")
        self.assertTrue(back.open_output_when_done)

    def test_garbage_is_repaired_not_fatal(self):
        s = Settings.from_dict({"font_size": 500, "ui_scale": 9999, "theme": "magenta-chrome", "custom_text": "red",
                                "custom_bg": "123456", "default_presets": ["nope", 3], "open_output_when_done": "yes",
                                "window_geometry": "rm -rf /", "default_opus_ext": ".mp9"})
        self.assertEqual(s.font_size, FONT_SIZE_MAX)
        self.assertEqual(s.ui_scale, 200)
        self.assertEqual(Settings.from_dict({"ui_scale": 250}).ui_scale, 200)
        self.assertEqual(Settings.parse_scale("300%"), 200)
        self.assertEqual(s.theme, "emerald")
        self.assertEqual(s.custom_text, "")
        self.assertEqual(s.custom_bg, "#123456")
        self.assertEqual(s.default_presets, Settings().default_presets)
        self.assertFalse(s.open_output_when_done)
        self.assertEqual(s.window_geometry, "")
        self.assertEqual(s.default_opus_ext, ".opus")
        self.assertEqual(Settings.from_dict({"font_size": 1}).font_size, FONT_SIZE_MIN)
        for junk in (None, [], "x", 5):
            self.assertEqual(Settings.from_dict(junk).to_dict(), Settings().to_dict())

    def test_corrupt_config_file_loads_defaults(self):
        with open(self.cfg, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self.assertEqual(Settings.load().to_dict(), Settings().to_dict())

    def test_scale_labels(self):
        self.assertEqual(Settings.scale_choices()[0], "Auto")
        self.assertEqual(Settings.parse_scale("Auto"), 0)
        self.assertEqual(Settings.parse_scale("175%"), 175)
        self.assertEqual(Settings.scale_choices()[-1], "200%")


class ThemeTests(unittest.TestCase):
    def tearDown(self):
        theme.apply(theme.DEFAULT_THEME)

    def test_every_preset_is_readable(self):
        for name in theme.PRESETS:
            p = theme.build_palette(name)
            self.assertEqual(theme.contrast_issues(p), [], name)
            self.assertGreaterEqual(theme.contrast(p["TEXT_ON_AMBER"], p["AMBER"]), 4.5, name)
            self.assertGreaterEqual(theme.contrast(p["PILL_WARN_FG"], p["PILL_WARN_BG"]), 4.5, name)
            self.assertGreaterEqual(theme.contrast(p["ICE"], p["VOID_RAISED"]), 4.5, name)
            self.assertGreaterEqual(theme.contrast(p["TEAL"], p["VOID_PANEL"]), 3.0, name)
        self.assertGreaterEqual(theme.contrast(*[theme.build_palette("contrast")[k] for k in ("TEXT", "VOID")]), 18)

    def test_presets_stay_out_of_the_synthetic_band(self):
        for name in theme.PRESETS:
            for key, value in theme.build_palette(name).items():
                if isinstance(value, str) and value.startswith("#"):
                    self.assertIsNone(theme.doctrine_warning(value), f"{name}.{key} {value}")
        self.assertIsNotNone(theme.doctrine_warning("#FF00FF"))      # magenta
        self.assertIsNotNone(theme.doctrine_warning("#8A2BE2"))      # ultraviolet purple
        self.assertIsNone(theme.doctrine_warning("#1FB88A"))

    def test_emerald_is_default(self):
        self.assertEqual(theme.DEFAULT_THEME, "emerald")
        self.assertEqual(Settings().theme, "emerald")
        self.assertEqual(theme.build_palette()["VOID"], "#05120D")

    def test_apply_switches_module_globals(self):
        theme.apply("light")
        self.assertEqual(theme.VOID, theme.PRESETS["light"]["VOID"])
        self.assertEqual(theme.PALETTE["TEXT"], theme.TEXT)
        theme.apply("emerald")
        self.assertEqual(theme.VOID, "#05120D")

    def test_custom_overrides(self):
        p = theme.build_palette("emerald", {"text": "#ffcc00", "accent": "#ff8800", "bg": "#101010", "action": "#33aaff"})
        self.assertEqual((p["TEXT"], p["TEAL"], p["VOID"], p["GOLD"]), ("#FFCC00", "#FF8800", "#101010", "#33AAFF"))
        self.assertEqual(p["TEXT_ON_GOLD"], theme.best_on("#33AAFF"))
        self.assertGreaterEqual(theme.contrast(p["TEXT_ON_GOLD"], p["GOLD"]), 4.5)
        # invalid values are ignored rather than raising
        q = theme.build_palette("emerald", {"text": "banana", "bg": "#12"})
        self.assertEqual(q["TEXT"], theme.PRESETS["emerald"]["TEXT"])

    def test_light_background_override_keeps_text_readable(self):
        p = theme.build_palette("emerald", {"bg": "#F5F5F0"})
        self.assertGreaterEqual(theme.contrast(p["TEXT"], p["VOID"]), 7)
        self.assertFalse(p["dark"])
        self.assertEqual(theme.contrast_issues(p), [])

    def test_bad_custom_colours_are_reported(self):
        p = theme.build_palette("emerald", {"text": "#0A1D15"})      # text same as panel colour
        self.assertTrue(theme.contrast_issues(p))


class ScalingTests(unittest.TestCase):
    def tearDown(self):
        scaling.set_factor(1.0)

    def test_px_scales_and_never_collapses(self):
        scaling.set_factor(1.0)
        self.assertEqual(scaling.px(28), 28)
        scaling.set_factor(2.0)
        self.assertEqual(scaling.px(28), 56)
        self.assertEqual(scaling.px(0), 0)
        scaling.set_factor(0.75)
        self.assertEqual(scaling.px(1), 1)
        self.assertEqual(scaling.hair(), 1)
        scaling.set_factor(3.0)
        self.assertEqual(scaling.hair(), 2)
        scaling.set_factor(99)
        self.assertEqual(scaling.factor(), scaling.MAX_FACTOR)

    def test_work_area_fallback_without_a_window(self):
        x, y, w, h = scaling.work_area(None)
        self.assertEqual((x, y), (0, 0))
        self.assertGreater(w, 0)
        self.assertGreater(h, 0)

    def test_non_windows_dpi_call_is_a_safe_noop(self):
        if os.name != "nt":
            self.assertEqual(scaling.make_dpi_aware(), "not-windows")


class _Handler(BaseHTTPRequestHandler):
    routes: dict = {}

    def do_GET(self):
        status, body = self.routes.get(self.path, (404, b"{}"))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def check(self, route, status, payload, current="1.1.0"):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        _Handler.routes = {route: (status, body)}
        return updates.check_latest(current, self.base + route, timeout=3)

    def test_version_compare(self):
        self.assertTrue(updates.is_newer("v1.2.0", "1.1.0"))
        self.assertTrue(updates.is_newer("v1.10.0", "1.9.9"))
        self.assertTrue(updates.is_newer("2", "1.9.9"))
        self.assertFalse(updates.is_newer("v1.1.0", "1.1.0"))
        self.assertFalse(updates.is_newer("v1.0.9", "1.1.0"))
        self.assertFalse(updates.is_newer("v1.1.0-rc1", "1.1.0"), "a release candidate is not newer than the release")
        self.assertTrue(updates.is_newer("v1.1.1", "1.1.0-rc1"))
        self.assertFalse(updates.is_newer("nightly", "1.1.0"))
        self.assertIsNone(updates.parse_version("banana"))

    def test_newer_release(self):
        r = self.check("/latest", 200, {"tag_name": "v1.2.0", "html_url": f"{URL_GITHUB}/releases/tag/v1.2.0"})
        self.assertEqual(r.status, updates.NEWER)
        self.assertTrue(r.update_available)
        self.assertEqual(r.url, f"{URL_GITHUB}/releases/tag/v1.2.0")
        self.assertIn("1.2.0", r.message)

    def test_same_version_is_latest(self):
        r = self.check("/latest", 200, {"tag_name": f"v{APP_VERSION}", "html_url": f"{URL_GITHUB}/releases/tag/v{APP_VERSION}"},
                       current=APP_VERSION)
        self.assertEqual(r.status, updates.LATEST)
        self.assertFalse(r.update_available)
        self.assertIn("latest version", r.message)

    def test_404_means_no_releases_yet(self):
        r = self.check("/latest", 404, {"message": "Not Found"})
        self.assertEqual(r.status, updates.NO_RELEASES)
        self.assertEqual(r.message, "You're on the latest version (no releases published yet).")

    def test_other_http_errors_are_reported_calmly(self):
        self.assertEqual(self.check("/latest", 500, {}).status, updates.ERROR)
        r = self.check("/latest", 403, {})
        self.assertEqual(r.status, updates.ERROR)
        self.assertIn("rate-limiting", r.message)

    def test_unreadable_reply(self):
        self.assertEqual(self.check("/latest", 200, b"<html>not json").status, updates.ERROR)
        self.assertEqual(self.check("/latest", 200, {"tag_name": "nightly"}).status, updates.ERROR)
        self.assertEqual(self.check("/latest", 200, ["unexpected"]).status, updates.ERROR)

    def test_offline_is_an_error_not_a_crash(self):
        r = updates.check_latest(APP_VERSION, "http://127.0.0.1:9/never", timeout=2)
        self.assertEqual(r.status, updates.ERROR)
        self.assertIn("reach GitHub", r.message)

    def test_release_url_is_restricted_to_the_project(self):
        r = self.check("/latest", 200, {"tag_name": "v9.0.0", "html_url": "https://evil.example/download"})
        self.assertEqual(r.status, updates.NEWER)
        self.assertEqual(r.url, URL_RELEASES)

    def test_default_endpoint_is_the_project_repo(self):
        self.assertEqual(updates.URL_LATEST_API, "https://api.github.com/repos/Napistu69/TekTribe-Audio-Converter/releases/latest")


class SovereigntyAndVersionTests(unittest.TestCase):
    NET_MODULES = {"socket", "ssl", "urllib", "http", "requests", "httpx", "ftplib", "smtplib", "telnetlib", "xmlrpc",
                   "asyncio", "websocket", "websockets", "aiohttp"}

    def imports_of(self, path):
        tree = ast.parse(_read(path))
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                found.add(node.module.split(".")[0])
        return found

    def test_only_updates_py_touches_the_network(self):
        pkg = os.path.join(ROOT, "tektribe_converter")
        offenders = {}
        for name in sorted(os.listdir(pkg)):
            if name.endswith(".py") and name != "updates.py":
                bad = self.imports_of(os.path.join(pkg, name)) & self.NET_MODULES
                if bad:
                    offenders[name] = bad
        self.assertEqual(offenders, {})
        self.assertIn("urllib", self.imports_of(os.path.join(pkg, "updates.py")))
        urls = re.findall(r"https?://[^\s\"')]+", _read(os.path.join(pkg, "updates.py")))
        self.assertTrue(all("api.github.com" in u or u.startswith("http://127") or "github.com" in u for u in urls), urls)

    def test_updates_are_never_automatic_by_default(self):
        gui = _read(os.path.join(ROOT, "tektribe_converter", "gui.py"))
        self.assertIn("if self.settings.check_updates_on_startup", gui)
        self.assertFalse(Settings().check_updates_on_startup)

    def test_single_version_source(self):
        self.assertTrue(re.match(r"^\d+\.\d+\.\d+$", APP_VERSION))
        self.assertEqual(APP_NAME, "TekTribe Audio Converter")
        self.assertFalse(os.path.exists(os.path.join(ROOT, "version_info.txt")), "hand-written version_info.txt is gone")
        import version_info
        text = version_info.render()
        major, minor, patch = (int(n) for n in APP_VERSION.split("."))
        self.assertIn(f"filevers=({major}, {minor}, {patch}, 0)", text)
        self.assertIn(f"StringStruct('FileVersion', '{APP_VERSION}')", text)
        self.assertIn(f"StringStruct('ProductName', '{APP_NAME}')", text)
        compile(text.split("\n", 1)[1].replace("VSVersionInfo", "dict").replace("FixedFileInfo", "dict")
                .replace("StringFileInfo", "list").replace("StringTable", "tuple").replace("StringStruct", "tuple")
                .replace("VarFileInfo", "list").replace("VarStruct", "tuple"), "version", "eval")
        for name in ("tektribe_audio_converter.spec", "build_windows.ps1", os.path.join(".github", "workflows", "release-windows.yml"),
                     "app.py"):
            body = _read(os.path.join(ROOT, name))
            self.assertNotRegex(body, r"\b\d+\.\d+\.\d+\b" if name != "build_windows.ps1" else r"APP_VERSION\s*=\s*\d",
                                f"{name} must not hard-code the app version")

    def test_branding_capitalisation(self):
        for name in ("README.md", os.path.join("tektribe_converter", "gui.py"), os.path.join("tektribe_converter", "dialogs.py")):
            body = _read(os.path.join(ROOT, name))
            self.assertNotRegex(body, r"\bTEKTRIBE\b(?!_)", name)
            self.assertNotRegex(body, r"\bTektribe\b|\bTeKtribe\b|\bTek Tribe\b", name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
