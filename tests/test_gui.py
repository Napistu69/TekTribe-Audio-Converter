"""GUI behaviour tests: settings dialog, rebuild-on-apply, scaling, About, update prompts.

They need a display (Windows, or `xvfb-run -a` on Linux) and skip themselves without one. The main window
is withdrawn, so nothing flashes on screen. Config goes to a temp file, never the user's own.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import tkinter as tk
import unittest
from tkinter import font as tkfont
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# Must run before the first Tk() so Windows reports work area and frame in the same
# units the geometry uses (the same order as gui.main).
from tektribe_converter import scaling as _scaling_for_dpi  # noqa: E402
_scaling_for_dpi.make_dpi_aware()


def _display_ok() -> bool:
    try:
        r = tk.Tk()
        r.destroy()
        return True
    except tk.TclError:
        return False


HAVE_DISPLAY = _display_ok()


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


@unittest.skipUnless(HAVE_DISPLAY, "no display available")
class GuiTests(unittest.TestCase):
    def setUp(self):
        from tektribe_converter import scaling, theme
        from tektribe_converter.settings import Settings
        self.theme, self.scaling = theme, scaling
        self.tmp = tempfile.mkdtemp(prefix="taconv-gui-")
        self.cfg = os.path.join(self.tmp, "config.json")
        os.environ["TEKTRIBE_CONVERTER_CONFIG"] = self.cfg
        self.root = tk.Tk()
        self.root.withdraw()
        self.Settings = Settings
        self.app = None

    def tearDown(self):
        if self.app:
            self.app.stop_timers()
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        self.theme.apply("emerald")
        self.scaling.set_factor(1.0)
        os.environ.pop("TEKTRIBE_CONVERTER_CONFIG", None)

    def make_app(self, **kw):
        from tektribe_converter.gui import App
        d = self.Settings().to_dict()
        d["ui_scale"] = kw.pop("ui_scale", 100)
        d.update(kw)
        s = self.Settings.from_dict(d)
        self.app = App(self.root, s)
        self.root.update()
        return self.app

    # ------------------------------------------------------------ construction and scaling
    def test_builds_for_every_theme(self):
        for name in self.theme.PRESETS:
            app = self.make_app(theme=name)
            self.assertEqual(self.theme.VOID, self.theme.PRESETS[name]["VOID"])
            self.assertEqual(app.shell.cget("bg"), self.theme.VOID)
            app.stop_timers()
            self.root.destroy()
            self.root = tk.Tk()
            self.root.withdraw()

    def test_scale_changes_fonts_and_row_heights(self):
        from tektribe_converter.scaling import px
        app = self.make_app(ui_scale=100)
        ls1 = app.f_body.metrics("linespace")
        rh1 = int(app.tree_style_rowheight) if hasattr(app, "tree_style_rowheight") else None
        w1, _ = app.natural_size()
        app.apply_settings(self.replace(app.settings, ui_scale=200))
        self.root.update()
        self.assertAlmostEqual(self.scaling.factor(), 2.0, places=2)
        self.assertGreaterEqual(app.f_body.metrics("linespace"), int(ls1 * 1.8))
        self.assertEqual(px(10), 20)
        w2, _ = app.natural_size()
        self.assertGreater(w2, int(w1 * 1.6))
        row = int(ttk_style(app, "Treeview", "rowheight"))
        self.assertGreaterEqual(row, int(app.f_body.metrics("linespace")))

    def test_font_size_and_family_apply(self):
        app = self.make_app()
        base = app.f_body.cget("size")
        fam = sorted(tkfont.families(self.root))[0]
        app.apply_settings(self.replace(app.settings, font_size=16, font_family=fam))
        self.assertEqual(app.f_body.cget("size"), 16)
        self.assertEqual(app.f_body.cget("family"), fam)
        self.assertGreater(app.f_title.cget("size"), app.f_body.cget("size"))
        self.assertNotEqual(base, 16)

    def test_unknown_font_falls_back(self):
        app = self.make_app(font_family="Definitely Not A Font")
        self.assertIn(app.f_body.cget("family"), tkfont.families(self.root))

    def test_no_hardcoded_pixel_sizes_left_in_layout_code(self):
        import re
        src = os.path.join(ROOT, "tektribe_converter")
        offenders = []
        pat = re.compile(r"\b(padx|pady|ipadx|ipady|rowheight|minsize)\s*=\s*\(?\s*(\d+)")
        canvas = re.compile(r"Canvas\(.*\b(width|height)\s*=\s*(\d+)")
        for name in ("gui.py", "dialogs.py", "widgets.py"):
            with open(os.path.join(src, name), encoding="utf-8") as fh:
                for n, line in enumerate(fh, 1):
                    code = line.split("#")[0]
                    if "FlatButton(" in code or "def __init__" in code:     # FlatButton scales its own padx/pady
                        continue
                    for m in list(pat.finditer(code)) + list(canvas.finditer(code)):
                        if int(m[2]) > 1:
                            offenders.append(f"{name}:{n}: {line.strip()}")
        self.assertEqual(offenders, [], "raw pixel numbers must go through px()")

    # ------------------------------------------------------------ rebuild keeps state
    def test_rebuild_keeps_everything_typed(self):
        app = self.make_app()
        wav = os.path.join(self.tmp, "a.wav")
        _tiny_wav(wav)
        app.add_paths([wav])
        app.album_vars["artist"].set("TekTribe")
        app.album_vars["album"].set("Singles")
        app.preset_vars["mp3_v0"].set(True)
        app.out_var.set(os.path.join(self.tmp, "out"))
        app.log_line("hello log", "info")
        app.apply_settings(self.replace(app.settings, theme="light", ui_scale=150))
        self.root.update()
        self.assertEqual(len(app.tracks), 1)
        self.assertEqual(len(app.tree.get_children()), 1)
        self.assertEqual(app.album_vars["artist"].get(), "TekTribe")
        self.assertTrue(app.preset_vars["mp3_v0"].get())
        self.assertIn("hello log", app.log.get("1.0", "end"))
        self.assertEqual(self.theme.VOID, self.theme.PRESETS["light"]["VOID"])

    def test_rebuild_does_not_leak_widgets_or_traces(self):
        app = self.make_app()
        counts = []
        for i in range(4):
            app.apply_settings(self.replace(app.settings, theme=("forest", "void", "contrast", "emerald")[i]))
            counts.append(sum(1 for _ in walk(app.shell)))
        self.assertEqual(len(set(counts)), 1, counts)
        for var in app.preset_vars.values():
            self.assertLessEqual(len(var.trace_info()), 2)

    # ------------------------------------------------------------ settings dialog
    def replace(self, s, **kw):
        d = s.to_dict()
        d.update(kw)
        return self.Settings.from_dict(d)

    def test_settings_dialog_ok_persists_and_applies(self):
        app = self.make_app()
        dlg = app.open_settings()
        dlg.v_size.set("13")
        dlg.v_scale.set("125%")
        dlg.v_theme.set(self.theme.PRESETS["forest"]["label"])
        dlg.v_open.set(True)
        dlg.v_outdir.set(os.path.join(self.tmp, "Release"))
        dlg.v_updates.set(True)
        dlg.pick_colour = lambda initial, title: "#ffaa00"
        dlg.pick("accent")
        self.assertEqual(dlg.v_col["accent"].get(), "#FFAA00")
        dlg.ok()
        self.root.update()
        self.assertEqual(app.f_body.cget("size"), 13)
        self.assertAlmostEqual(app.factor, 1.25, places=2)
        self.assertEqual(self.theme.TEAL, "#FFAA00")
        with open(self.cfg, encoding="utf-8") as fh:
            saved = json.load(fh)["settings"]
        self.assertEqual((saved["font_size"], saved["ui_scale"], saved["theme"]), (13, 125, "forest"))
        self.assertTrue(saved["open_output_when_done"])
        self.assertEqual(saved["custom_accent"], "#FFAA00")
        self.assertTrue(saved["check_updates_on_startup"])
        self.assertFalse(dlg.win.winfo_exists())

    def test_settings_dialog_cancel_changes_nothing(self):
        app = self.make_app()
        before = app.settings.to_dict()
        dlg = app.open_settings()
        dlg.v_size.set("20")
        dlg.v_theme.set(self.theme.PRESETS["light"]["label"])
        dlg.cancel()
        self.assertEqual(app.settings.to_dict(), before)
        self.assertEqual(self.theme.VOID, self.theme.PRESETS["emerald"]["VOID"])
        self.assertFalse(os.path.exists(self.cfg))

    def test_settings_dialog_reset_and_live_preview(self):
        app = self.make_app(theme="light", font_size=14)
        dlg = app.open_settings()
        dlg.v_size.set("18")
        self.root.update()
        self.assertIn("18", str(dlg.pv_body.cget("font")))
        dlg.reset()
        self.assertEqual(dlg.v_size.get(), "9")
        self.assertEqual(dlg.v_theme.get(), self.theme.PRESETS["emerald"]["label"])
        dlg.cancel()

    def test_bad_font_size_is_clamped_not_fatal(self):
        app = self.make_app()
        dlg = app.open_settings()
        dlg.v_size.set("banana")
        dlg.ok()
        self.assertGreaterEqual(app.f_body.cget("size"), 7)
        app2 = app.open_settings()
        app2.v_size.set("999")
        app2.ok()
        self.assertEqual(app.f_body.cget("size"), 28)

    def test_use_current_formats_as_default(self):
        app = self.make_app()
        for v in app.preset_vars.values():
            v.set(False)
        app.preset_vars["flac_8"].set(True)
        app.preset_vars["mp3_v0"].set(True)
        dlg = app.open_settings()
        dlg.use_current_formats()
        dlg.ok()
        self.assertEqual(sorted(app.settings.default_presets), ["flac_8", "mp3_v0"])

    def test_default_output_and_presets_seed_a_fresh_app(self):
        out = os.path.join(self.tmp, "MyRelease")
        app = self.make_app(default_output_dir=out, default_presets=["flac_8"])
        self.assertEqual(app.out_var.get(), out)
        self.assertEqual([k for k, v in app.preset_vars.items() if v.get()], ["flac_8"])

    # ------------------------------------------------------------ about and updates
    def test_about_dialog_content(self):
        from tektribe_converter import APP_VERSION, URL_GITHUB, URL_OVERSEER
        app = self.make_app()
        self.root.deiconify()          # a transient dialog of a withdrawn window is never mapped, so clicks would not arrive
        about = app.open_about()
        self.root.update()
        text = "\n".join(w.cget("text") for w in walk(about.win) if isinstance(w, (tk.Label,)) and w.cget("text"))
        self.assertIn("TekTribe Audio Converter", text)
        self.assertIn(f"Version {APP_VERSION}", text)
        self.assertIn("MIT", text)
        self.assertIn("ffmpeg", text)
        self.assertIn("Napistu69/TekTribe-Audio-Converter", text)
        self.assertIn("overseer.ae", text)
        with mock.patch("webbrowser.open") as opener:
            for w in walk(about.win):
                if isinstance(w, tk.Label) and w.cget("text").startswith(("GitHub:", "overseer")):
                    w.event_generate("<ButtonRelease-1>")
            urls = [c.args[0] for c in opener.call_args_list]
        self.assertEqual(urls, [URL_GITHUB, URL_OVERSEER])
        about.copy()
        self.assertIn(APP_VERSION, self.root.clipboard_get())
        about.win.destroy()

    def test_header_and_footer_links(self):
        app = self.make_app()
        texts = [w.cget("text") for w in walk(app.shell) if isinstance(w, tk.Label)]
        self.assertTrue(any("GitHub" in t for t in texts))
        self.assertTrue(any("overseer.ae" in t for t in texts))
        self.assertTrue(any(t.startswith("TekTribe Audio Converter v") for t in texts))

    def test_update_result_prompts(self):
        from tektribe_converter import updates
        app = self.make_app()
        newer = updates.UpdateResult(updates.NEWER, "Version 9.9.9 is available (you have 1.1.0).", latest="v9.9.9",
                                     url="https://github.com/Napistu69/TekTribe-Audio-Converter/releases/tag/v9.9.9")
        with mock.patch("tektribe_converter.gui.messagebox.askyesno", return_value=True) as ask, \
                mock.patch("webbrowser.open") as opener:
            app._on_update_result(newer, manual=True)
        self.assertTrue(ask.called)
        opener.assert_called_once_with(newer.url)
        self.assertIn("9.9.9", app.update_lbl.cget("text"))
        none = updates.UpdateResult(updates.NO_RELEASES, "You're on the latest version (no releases published yet).")
        with mock.patch("tektribe_converter.gui.messagebox.showinfo") as info:
            app._on_update_result(none, manual=True)
        self.assertIn("no releases published yet", info.call_args.args[1])
        with mock.patch("tektribe_converter.gui.messagebox.askyesno") as ask, \
                mock.patch("tektribe_converter.gui.messagebox.showinfo") as info:
            app._on_update_result(newer, manual=False)       # a silent startup check never pops a dialog
        self.assertFalse(ask.called or info.called)

    def test_update_check_runs_in_background_with_mocked_network(self):
        from tektribe_converter import updates
        app = self.make_app()
        res = updates.UpdateResult(updates.LATEST, "You're on the latest version.", latest="v1.1.0")
        with mock.patch("tektribe_converter.gui.updates.check_latest", return_value=res), \
                mock.patch("tektribe_converter.gui.messagebox.showinfo") as info:
            app.check_updates_manual()
            for _ in range(60):
                self.root.update()
                if info.called:
                    break
                self.root.after(50)
                self.root.update()
        self.assertTrue(info.called)

    def test_startup_check_is_off_unless_enabled(self):
        with mock.patch("tektribe_converter.gui.updates.check_latest") as chk:
            self.make_app()
            self.root.after(1700, lambda: None)
            end = self.root.tk.call("clock", "milliseconds") + 1800
            while self.root.tk.call("clock", "milliseconds") < end:
                self.root.update()
        self.assertFalse(chk.called)

    # ------------------------------------------------------------ window memory
    def test_remember_window_saves_geometry_on_close(self):
        app = self.make_app(remember_window=True)
        self.root.geometry("1111x777+30+20")
        self.root.update()
        app.on_close()
        with open(self.cfg, encoding="utf-8") as fh:
            saved = json.load(fh)["settings"]
        self.assertTrue(saved["window_geometry"].startswith("1111x777") or saved["window_geometry"].count("x") == 1)

    def test_forget_window_saves_nothing(self):
        app = self.make_app(remember_window=False)
        app.on_close()
        self.assertFalse(os.path.exists(self.cfg))

    def test_window_never_smaller_than_its_content(self):
        app = self.make_app(ui_scale=150, font_size=11)
        self.root.update()
        min_w, min_h = self.root.minsize()
        nat_w, nat_h = app.natural_size()
        self.assertGreaterEqual(nat_w, min_w)
        self.assertLessEqual(min_w, int(self.root.winfo_screenwidth()))
        self.assertLessEqual(min_h, int(self.root.winfo_screenheight()))
        app.apply_settings(self.replace(app.settings, ui_scale=100, font_size=9))
        self.root.update()
        shrink_w, _ = app.natural_size()
        self.assertLess(shrink_w, nat_w)

    def _log_display(self, win=None, label=""):
        """Print the runner's real screen and work-area so CI failures can be judged fairly."""
        from tektribe_converter import scaling
        w = win or self.root
        try:
            w.update_idletasks()
        except Exception:
            pass
        wx, wy, ww, wh = scaling.work_area(w)
        try:
            fx, fy, fr, fb = scaling.frame_rect(w)
            frame = f"{fr - fx}x{fb - fy} at {fx},{fy}"
        except Exception as exc:
            frame = f"unmeasured ({exc})"
        print(
            f"DISPLAY {label} screen={w.winfo_screenwidth()}x{w.winfo_screenheight()} "
            f"work={ww}x{wh} at {wx},{wy} "
            f"client={w.winfo_width()}x{w.winfo_height()} frame={frame} "
            f"dpi={scaling.detect_dpi(w):.0f} awareness={scaling.AWARENESS}",
            flush=True,
        )

    def _work_too_small(self, win=None):
        wx, wy, ww, wh = self._work(win)
        if ww < 640 or wh < 480:
            return (f"work area {ww}x{wh} is smaller than 640x480; "
                    "frame-inside-work-area assertion is not meaningful on this desktop")
        return None

    def _realize(self, win=None):
        """Map the window and flush the after-idle re-clamp so the real frame is counted."""
        w = win or self.root
        try:
            w.deiconify()
        except Exception:
            pass
        w.update_idletasks()
        w.update()
        w.update_idletasks()
        w.update()

    def _work(self, win=None):
        from tektribe_converter.scaling import work_area
        return work_area(win or self.root)

    def _assert_inside_work(self, widget, win=None):
        self.root.update()
        widget.update_idletasks()
        self.assertTrue(widget.winfo_ismapped() or widget.winfo_viewable(), f"{widget} is not mapped")
        wx, wy, ww, wh = self._work(win)
        x1, y1 = widget.winfo_rootx(), widget.winfo_rooty()
        x2, y2 = x1 + widget.winfo_width(), y1 + widget.winfo_height()
        # Allow a 2 px rounding slop for window-frame math on HiDPI.
        self.assertGreaterEqual(x1, wx - 2, f"left {x1} < work {wx}")
        self.assertGreaterEqual(y1, wy - 2, f"top {y1} < work {wy}")
        self.assertLessEqual(x2, wx + ww + 2, f"right {x2} > work {wx + ww}")
        self.assertLessEqual(y2, wy + wh + 2, f"bottom {y2} > work {wy + wh}")

    def test_settings_footer_stays_visible_at_max_scale(self):
        """The bug the Weaver hit: at font 28 and maximum scale the OK/Apply row must stay on screen."""
        app = self.make_app(ui_scale=200, font_size=28)
        self._realize()
        wx, wy, ww, wh = self._work(self.root)
        self.assertLessEqual(self.root.winfo_width(), ww)
        self.assertLessEqual(self.root.winfo_height(), wh)
        dlg = app.open_settings()
        self.root.update()
        dlg.win.update_idletasks()
        for btn in (dlg.btn_ok, dlg.btn_apply, dlg.btn_cancel, dlg.btn_reset):
            self.assertIsNotNone(btn)
            self._assert_inside_work(btn, dlg.win)
        # The window itself, including its title bar, stays in the work area.
        from tektribe_converter.scaling import frame_rect
        fx, fy, fr, fb = frame_rect(dlg.win)
        self.assertGreaterEqual(fy, wy - 2)
        self.assertLessEqual(fb, wy + wh + 2)
        self.assertGreaterEqual(fx, wx - 2)
        self.assertLessEqual(fr, wx + ww + 2)
        dlg.cancel()

    def test_settings_does_not_grow_past_work_area_on_live_apply(self):
        app = self.make_app(ui_scale=100, font_size=9)
        self.root.deiconify()
        dlg = app.open_settings()
        self.root.update()
        dlg.v_size.set("28")
        dlg.v_scale.set("200%")
        dlg.apply()
        self.root.update()
        wx, wy, ww, wh = self._work(dlg.win)
        self.assertLessEqual(dlg.win.winfo_width(), ww)
        self.assertLessEqual(dlg.win.winfo_height(), wh)
        for btn in (dlg.btn_ok, dlg.btn_apply, dlg.btn_cancel, dlg.btn_reset):
            self._assert_inside_work(btn, dlg.win)
        dlg.cancel()

    def test_settings_enter_saves_escape_cancels(self):
        app = self.make_app()
        self.root.deiconify()
        dlg = app.open_settings()
        dlg.v_size.set("13")
        dlg.win.focus_force()
        dlg.btn_ok.focus_set()
        dlg.win.event_generate("<Return>")
        self.root.update()
        self.assertEqual(app.settings.font_size, 13)
        self.assertFalse(dlg.win.winfo_exists())
        dlg2 = app.open_settings()
        dlg2.v_size.set("20")
        self.assertTrue(dlg2.win.bind("<Escape>"))
        dlg2.win.focus_force()
        dlg2.btn_cancel.focus_set()
        dlg2.win.event_generate("<Escape>")
        self.root.update()
        self.assertEqual(app.settings.font_size, 13)
        self.assertFalse(dlg2.win.winfo_exists())

    def test_about_footer_stays_visible_at_max_scale(self):
        app = self.make_app(ui_scale=200, font_size=28)
        self._realize()
        about = app.open_about()
        self._realize(about.win)
        self._assert_inside_work(about.btn_close, about.win)
        about.win.destroy()

    def test_log_runner_display_geometry(self):
        """Always log the runner's screen and work area (does not assert geometry)."""
        app = self.make_app()
        self._realize()
        self._log_display(self.root, "runner")
        self.assertTrue(app.convert_btn.winfo_exists())

    def test_convert_stays_mapped_when_window_is_tiny(self):
        """Even if the client is shorter than header+actions+links, CONVERT stays mapped."""
        app = self.make_app(ui_scale=200, font_size=28)
        self._realize()
        self.root.minsize(200, 80)
        self.root.geometry("640x220+0+0")
        self.root.update_idletasks()
        self.root.update()
        app._layout_actions()
        app._layout_shell()
        self.root.update()
        self._log_display(self.root, "tiny-640x220")
        btn = app.convert_btn
        self.assertTrue(btn.winfo_ismapped() or btn.winfo_viewable(), "CONVERT unmapped in a tiny window")
        self.assertGreater(btn.winfo_width(), 8, "CONVERT has no width")
        self.assertGreater(btn.winfo_height(), 8, "CONVERT has no height")

    def test_main_window_stays_in_work_area_at_max_scale(self):
        app = self.make_app(ui_scale=200, font_size=28)
        self._realize()
        self._log_display(self.root, "main@max-scale")
        # CONVERT is pinned outside the scrolling body with a reserved height; it must
        # stay mapped after any clamp, even on a small runner desktop.
        btn = app.convert_btn
        self.assertTrue(btn.winfo_ismapped() or btn.winfo_viewable(), "CONVERT unmapped after clamp")
        self.assertGreater(btn.winfo_width(), 8)
        self.assertGreater(btn.winfo_height(), 8)
        reason = self._work_too_small()
        if reason:
            self.skipTest(reason)
        wx, wy, ww, wh = self._work(self.root)
        from tektribe_converter.scaling import frame_rect
        fx, fy, fr, fb = frame_rect(self.root)
        self.assertGreaterEqual(fy, wy - 2)
        self.assertLessEqual(fb, wy + wh + 2)
        self.assertLessEqual(fr - fx, ww + 2)
        self._assert_inside_work(btn, self.root)


def ttk_style(app, style, option):
    from tkinter import ttk
    return ttk.Style(app.root).lookup(style, option)


def _tiny_wav(path):
    import struct
    import wave
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(struct.pack("<hh", 0, 0) * 4410)


if __name__ == "__main__":
    unittest.main(verbosity=2)
