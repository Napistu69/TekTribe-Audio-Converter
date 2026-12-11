"""TekShift's main window: the glass shell wired to the probe, the conversion engine and the queue.

All app state (files, album fields, jobs, history, settings) lives here, never only in widgets, because a look
change rebuilds every widget. Conversions run on one background thread; its callbacks come back through a queued
Qt signal and repaint only the row that changed."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import webbrowser

from PySide6.QtCore import QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFileDialog

from .. import APP_NAME, APP_VERSION, URL_GITHUB, URL_OVERSEER, config, engine, media, updates
from .. import ffmpeg as ff
from ..presets import AUDIO_PRESETS, FAMILY_PRESETS, OutputSpec
from ..settings import Settings
from ..tagger import AlbumMeta
from . import settings_pages
from .pages import TITLE_ROLES, AboutPage, AlbumPage, ConvertPage, HistoryPage
from .tasks import JobBridge, run_task
from .theme.manager import manager
from .theme.settings_kit import PreviewText
from .theme.shell import SETTINGS, GlassShell, NavItem
from .theme.widgets import label


def asset_path(*parts: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "assets", *parts)


def default_open_path(path: str) -> None:
    if not path:
        return
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def suggested_out_dir(mode: str) -> str:
    home = os.path.expanduser("~")
    sub = "Music" if mode == "audio" else "Videos"
    base = os.path.join(home, sub)
    return os.path.join(base if os.path.isdir(base) else home, "TekShift")


class TekShiftWindow(GlassShell):
    URL_GITHUB = URL_GITHUB
    URL_OVERSEER = URL_OVERSEER
    _update_done = Signal(object, bool)

    def __init__(self, settings: Settings | None = None, interactive: bool = True, startup_checks: bool = True,
                 background_probe: bool = True):
        icon = asset_path("icon.png")
        super().__init__(APP_NAME, APP_VERSION, glyph="shift", start_page="convert", defer_build=True,
                         logo_path=icon if os.path.isfile(icon) else None, split_prefix="Tek")
        self.settings = settings or Settings.load()
        self.interactive = interactive           # False in tests: no file pickers pop up by surprise
        self.background_probe = background_probe
        self.items: list[media.MediaItem] = []
        self.jobs: list[engine.Job] = []
        self.history: list[engine.Job] = []
        self.album = AlbumMeta()
        self.out_dir = self.settings.default_output_dir or suggested_out_dir(self.settings.mode)
        self._out_dir_chosen = bool(self.settings.default_output_dir)
        self.running = False
        self.probing = 0
        self.runner: engine.Runner | None = None
        self.status_text = ""
        self.update_status = ""
        self.selfcheck_text = ""
        self.update_busy = False
        self.lyrics_open: set[int] = set()
        self.open_path = default_open_path       # tests replace these two
        self.open_url = webbrowser.open
        self.ff = ff.locate(self.settings.ffmpeg_variant, self.settings.ffmpeg_custom)
        self.bridge = JobBridge()
        self.bridge.job_changed.connect(self._on_job_changed, Qt.QueuedConnection)
        self.bridge.batch_done.connect(self._on_batch_done, Qt.QueuedConnection)
        self._update_done.connect(self._on_update_result)
        self.build()
        if startup_checks and self.settings.check_updates_on_start:
            QTimer.singleShot(1500, lambda: self.check_updates(manual=False))

    # ---- glass shell hooks ----------------------------------------------------------------
    def nav_items(self):
        return [NavItem("convert", "shift", "Convert", lambda: ConvertPage(self)),
                NavItem("album", "tag", "Album tags", lambda: AlbumPage(self)),
                NavItem("history", "history", "History", lambda: HistoryPage(self)),
                NavItem(SETTINGS, "settings", "Settings", None, bottom=True),
                NavItem("about", "info", "About", lambda: AboutPage(self), bottom=True)]

    def settings_sections(self):
        return settings_pages.sections(self)

    def sidebar_footer(self):
        return label(f"v{APP_VERSION} · offline unless you ask", "faint")

    def preview_text(self):
        return PreviewText("01 - Morning Raga.flac", "FLAC → MP3 320 kbps · album tags", "Done", "Convert")

    def badge(self, key):
        if key == "convert":
            n = sum(1 for j in self.jobs if j.status in (engine.QUEUED, engine.RUNNING))
            return str(n) if n else ""
        return ""

    def on_built(self):
        tb = getattr(self, "titlebar", None)
        if tb is not None and hasattr(getattr(tb, "title", None), "first_role"):
            tb.title.first_role, tb.title.second_role = TITLE_ROLES
            tb.title._refresh()

    @property
    def convert_page(self) -> ConvertPage:
        return self.pages["convert"]

    def refresh_pages(self):
        for key in ("convert", "album", "history", "about"):
            page = self.pages.get(key)
            if page is not None:
                page.refresh()
        self.set_badge("convert", self.badge("convert"))

    # ---- settings -----------------------------------------------------------------------
    def update_setting(self, rebuild: bool = False, refresh_ffmpeg: bool = False, **changes):
        for k, v in changes.items():
            setattr(self.settings, k, v)
        try:
            self.settings.save()
        except OSError:
            pass
        if refresh_ffmpeg:
            self.refresh_ffmpeg()
        if rebuild:
            self.rebuild()

    def refresh_ffmpeg(self):
        self.ff = ff.locate(self.settings.ffmpeg_variant, self.settings.ffmpeg_custom)
        lb = getattr(self, "ffmpeg_label", None)
        if lb is not None:
            try:
                lb.setText(self.ffmpeg_text())
            except RuntimeError:
                pass

    def ffmpeg_text(self) -> str:
        i = self.ff
        if not i.ok:
            return ("ffmpeg was not found. Put ffmpeg.exe and ffprobe.exe in the ffmpeg folder beside TekShift, or "
                    "pick one with Choose ffmpeg…")
        return f"{i.path}\n{i.licence} · found via {i.source}\n{i.version}"

    def choose_default_out_dir(self, path: str | None = None):
        path = path if path is not None else self._ask_dir("Default output folder", self.settings.default_output_dir)
        if path:
            self.update_setting(default_output_dir=path, rebuild=True)
            self.out_dir, self._out_dir_chosen = path, True

    def choose_ffmpeg(self, path: str | None = None):
        if path is None and self.interactive:
            path, _ = QFileDialog.getOpenFileName(self, "Choose ffmpeg", "", "ffmpeg (ffmpeg*);;All files (*)")
        if not path:
            return
        info = ff.locate("custom", path)
        if not info.ok or info.source != "custom":
            self.show_message("That isn't ffmpeg", f"{path} did not run as ffmpeg.", [("OK", "primary", None)])
            return
        self.update_setting(ffmpeg_variant="custom", ffmpeg_custom=path, refresh_ffmpeg=True, rebuild=True)

    def run_self_check(self):
        if not self.ff.ok:
            return
        self._selfcheck("Running the self-check (converts a 2-second test tone and video)…")
        from ..diagnose import self_check

        def done(res):
            bad = [k for k, v in res.items() if isinstance(v, dict) and not v.get("ok", True)]
            if res.get("error"):
                bad.append(res["error"])
            self._selfcheck("Self-check passed: audio tags, cover art and video all work." if not bad
                            else "Self-check found problems: " + ", ".join(bad))
        run_task(self_check, self.ff.path, on_done=done,
                 on_failed=lambda exc: self._selfcheck(f"Self-check could not run: {exc}"))

    def _selfcheck(self, text: str):
        self.selfcheck_text = text
        lb = getattr(self, "selfcheck_label", None)
        if lb is not None:
            try:
                lb.setText(text)
            except RuntimeError:
                pass

    # ---- files ------------------------------------------------------------------------------
    def _ask_dir(self, title: str, start: str = "") -> str:
        if not self.interactive:
            return ""
        return QFileDialog.getExistingDirectory(self, title, start or os.path.expanduser("~"))

    def add_files_dialog(self):
        if not self.interactive:
            return
        exts = " ".join("*" + e for e in media.MEDIA_EXTS)
        paths, _ = QFileDialog.getOpenFileNames(self, "Add audio or video files", "",
                                                f"Audio and video ({exts});;All files (*)")
        if paths:
            self.add_paths(paths)

    def add_folder_dialog(self):
        path = self._ask_dir("Add a folder")
        if path:
            self.add_paths([path])

    def add_paths(self, paths: list[str]):
        if self.running:
            return
        if not self.ff.ok:
            self.show_message("ffmpeg is missing", self.ffmpeg_text(), [("Open Settings", "primary",
                                                                         lambda: self.open_settings("ffmpeg"))])
            return
        known = {os.path.normcase(i.source) for i in self.items}
        files = [p for p in media.expand(paths) if os.path.normcase(os.path.abspath(p)) not in known]
        if not files:
            self.set_status("Nothing new to add (only audio and video files are picked up from folders).")
            return
        self.set_status(f"Reading {len(files)} file{'s' if len(files) != 1 else ''}…")
        if not self.background_probe:
            self._probed([media.probe(self.ff.path, p) for p in files])
            return
        self.probing += 1
        path = self.ff.path
        run_task(lambda: [media.probe(path, p) for p in files], on_done=self._probed,
                 on_failed=lambda exc: self.set_status(f"Could not read the files: {exc}"))

    def _probed(self, items: list[media.MediaItem]):
        self.probing = max(0, self.probing - 1)
        self.items.extend(items)
        bad = sum(1 for i in items if i.error)
        self.set_status(f"Added {len(items) - bad} file{'s' if len(items) - bad != 1 else ''}."
                        + (f" {bad} could not be read." if bad else ""))
        ok = [i for i in self.items if not i.error]
        if self.settings.smart_mode and ok:
            want = "video" if any(i.kind == "video" for i in ok) and not any(i.kind == "audio" for i in ok) else \
                ("audio" if all(i.kind == "audio" for i in ok) else self.settings.mode)
            if want != self.settings.mode:
                self.set_mode(want)
                return
        self.refresh_pages()

    def remove_item(self, item_id: int):
        if self.running:
            return
        self.items = [i for i in self.items if i.id != item_id]
        self.refresh_pages()

    def clear_items(self):
        if self.running:
            return
        self.items = []
        self.set_status("")
        self.refresh_pages()

    def move_item(self, item_id: int, delta: int):
        idx = next((n for n, i in enumerate(self.items) if i.id == item_id), None)
        if idx is None:
            return
        audio_idx = [n for n, i in enumerate(self.items) if i.has_audio and not i.error]
        pos = audio_idx.index(idx)
        new = pos + delta
        if 0 <= new < len(audio_idx):
            a, b = audio_idx[pos], audio_idx[new]
            self.items[a], self.items[b] = self.items[b], self.items[a]
            self.refresh_pages()

    def number_tracks(self):
        for n, item in enumerate((i for i in self.items if i.has_audio and not i.error), 1):
            item.track_no = n
        self.refresh_pages()

    def titles_from_names(self):
        for item in self.items:
            m = media._NUMBERED.match(item.stem)
            item.title = m.group(2).strip() if m and m.group(2).strip() else item.stem
        self.refresh_pages()

    def choose_out_dir(self, path: str | None = None):
        path = path if path is not None else self._ask_dir("Save converted files to", self.out_dir)
        if path:
            self.out_dir, self._out_dir_chosen = path, True
            self.refresh_pages()

    def choose_cover(self, path: str | None = None):
        if path is None and self.interactive:
            path, _ = QFileDialog.getOpenFileName(self, "Choose cover art", "", "Pictures (*.png *.jpg *.jpeg)")
        if path:
            try:
                from ..tagger import load_cover
                load_cover(path)
            except Exception as exc:  # noqa: BLE001
                self.show_message("Can't use that picture", str(exc), [("OK", "primary", None)])
                return
            self.album.cover_path = path
            self.refresh_pages()

    def clear_cover(self):
        self.album.cover_path = ""
        self.refresh_pages()

    # ---- audio formats ------------------------------------------------------------------------
    def chosen_preset(self, family: str) -> str | None:
        return next((k for k in self.settings.default_presets if AUDIO_PRESETS[k].family == family), None)

    def toggle_family(self, family: str, on: bool):
        keys = [k for k in self.settings.default_presets if AUDIO_PRESETS[k].family != family]
        if on:
            keys.append(FAMILY_PRESETS[family][0].key if family != "M4A" else "m4a_256")
        self.update_setting(default_presets=keys)
        self.convert_page.sync_status()

    def pick_family_preset(self, family: str, key: str):
        keys = [k for k in self.settings.default_presets if AUDIO_PRESETS[k].family != family] + [key]
        self.update_setting(default_presets=keys)
        self.convert_page.family_toggles[family].setChecked(True)

    def set_mode(self, mode: str):
        if not self._out_dir_chosen:
            self.out_dir = suggested_out_dir(mode)
        self.update_setting(mode=mode, rebuild=True)

    # ---- running ------------------------------------------------------------------------------
    def start_label(self) -> str:
        n = len([i for i in self.items if not i.error])
        what = "Convert" if self.settings.mode == "audio" else VIDEO_VERB.get(self.settings.video_preset, "Convert")
        return f"{what} {n} file{'s' if n != 1 else ''}" if n else what

    def overall_progress(self) -> float:
        live = [j for j in self.jobs if j.status != engine.SKIPPED]
        return sum(1.0 if j.status in engine.FINISHED else j.progress for j in live) / len(live) if live else 0.0

    def set_status(self, text: str):
        self.status_text = text
        page = self.pages.get("convert")
        if page is not None:
            page.sync_status()

    def plan(self) -> list[engine.Job]:
        s = self.settings
        items = [i for i in self.items]
        if s.mode == "audio":
            specs = [OutputSpec(k, s.default_opus_ext if AUDIO_PRESETS[k].family == "Opus" else "")
                     for k in s.default_presets]
            self.album.cover_max_px = s.cover_max_px or None
            self._aopt = engine.AudioOptions(specs, s.sample_rate, s.channels, s.bit_depth, s.loudness, s.tags_mode,
                                             self.album, s.name_pattern,
                                             {"auto": None, "always": True, "never": False}[s.subfolders])
            self._vopt = None
            return engine.plan_audio(items, self.out_dir, self._aopt)
        self._aopt = None
        self._vopt = engine.VideoOptions(s.video_preset, s.video_quality, s.hardware, s.strip_metadata)
        return engine.plan_video(items, self.out_dir, self._vopt)

    def start(self):
        if self.running or not self.items:
            return
        if not self.ff.ok:
            self.add_paths([])
            return
        try:
            jobs = self.plan()
        except (engine.SafetyError, ValueError) as exc:
            self.show_message("Can't start yet", str(exc), [("OK", "primary", None)])
            return
        if not any(j.status == engine.QUEUED for j in jobs):
            self.jobs = jobs
            self.set_status("Nothing to convert in this mode.")
            self.refresh_pages()
            return
        self.jobs = jobs
        self._launch()

    def _launch(self):
        self.running = True
        self.set_status("Converting… your originals are only read.")
        self.refresh_pages()
        self.runner = engine.Runner(self.ff.path, on_change=self.bridge, gpl=self.ff.gpl)
        runner, jobs, aopt, vopt = self.runner, self.jobs, self._aopt, self._vopt

        def work():
            try:
                runner.run(jobs, audio=aopt, video=vopt)
                err = None
            except Exception as exc:  # noqa: BLE001
                err = exc
            self.bridge.batch_done.emit(err)
        threading.Thread(target=work, daemon=True, name="tekshift-runner").start()

    def cancel(self):
        if self.runner is not None:
            self.runner.stop()
            self.set_status("Cancelling…")

    def retry_failed(self):
        if self.running:
            return
        again = [j for j in self.jobs if j.status in (engine.ERROR, engine.CANCELLED)]
        if not again:
            return
        for j in again:
            j.status, j.error, j.progress, j.eta, j.note, j.stage = engine.QUEUED, "", 0.0, None, "", ""
            j.target = engine.unique_path(j.target)
        self._launch()

    def clear_finished(self):
        if self.running:
            return
        self.jobs = [j for j in self.jobs if j.status not in engine.FINISHED]
        self.set_status("")
        self.refresh_pages()

    def clear_history(self):
        self.history = []
        self.refresh_pages()

    def _on_job_changed(self, job_id: int):
        page = self.pages.get("convert")
        if page is not None:
            page.sync_job(job_id)
        self.set_badge("convert", self.badge("convert"))

    def _on_batch_done(self, err):
        self.running = False
        self.runner = None
        done = [j for j in self.jobs if j.status == engine.DONE]
        failed = [j for j in self.jobs if j.status == engine.ERROR]
        cancelled = [j for j in self.jobs if j.status == engine.CANCELLED]
        self.history.extend(j for j in done if j not in self.history)
        if err is not None:
            self.status_text = f"Stopped: {err}"
        else:
            parts = [f"{len(done)} done"] + ([f"{len(failed)} failed"] if failed else []) + \
                    ([f"{len(cancelled)} cancelled"] if cancelled else [])
            self.status_text = "Finished: " + ", ".join(parts) + "."
        self.refresh_pages()
        if done and self.settings.open_output_when_done:
            self.open_path(self.out_dir)

    # ---- updates / about ------------------------------------------------------------------------
    def check_updates(self, manual: bool = True):
        if self.update_busy:
            return
        self.update_busy = True
        if manual:
            self._update_text("Checking GitHub for a newer TekShift…")

        def work():
            self._update_done.emit(updates.check_latest(), manual)
        threading.Thread(target=work, daemon=True).start()

    def _on_update_result(self, res, manual: bool):
        self.update_busy = False
        if manual or res.update_available:
            self._update_text(res.message)
        if res.update_available:
            self.show_toast("TekShift update available", res.message,
                            [("Later", None, None), ("Open release page", "primary", lambda: self.open_url(res.url))])

    def _update_text(self, text: str):
        self.update_status = text
        for lb in (getattr(self, "w_update_status", None), getattr(self.pages.get("about"), "update_status", None)):
            if lb is not None:
                try:
                    lb.setText(text)
                except RuntimeError:
                    pass

    def about_info(self) -> dict:
        scr = self.screen()
        disp = ""
        if scr is not None:
            g = scr.geometry()
            disp = f"{g.width()}×{g.height()} at {round(scr.devicePixelRatio() * 100)}% · text {manager().appearance.font_size} pt"
        return {"ffmpeg": self.ffmpeg_text(), "settings": config.config_dir(), "display": disp}

    def copy_details(self):
        info = self.about_info()
        text = f"{APP_NAME} {APP_VERSION}\n" + "\n".join(f"{k}: {v}" for k, v in info.items())
        QGuiApplication.clipboard().setText(text)
        self.show_toast("Copied", "Version and computer details are on the clipboard.", [("OK", None, None)])

    def closeEvent(self, event):
        if self.running and self.runner is not None:
            self.runner.stop()
        self.settings.window_zoomed = self.isMaximized()
        try:
            self.settings.save()
        except OSError:
            pass
        super().closeEvent(event)


VIDEO_VERB = {"remux_mp4": "Rewrap", "remux_mkv": "Rewrap", "extract_audio": "Extract audio from"}
