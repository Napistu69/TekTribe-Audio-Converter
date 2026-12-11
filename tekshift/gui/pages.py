"""TekShift's screens: Convert (drop zone, mode, options, files and queue), Album tags, History and About.

Pages hold no state of their own: everything lives on the window, and refresh() repaints a page from it, because a
look change (theme, text size, scale) rebuilds every widget. Rows of controls wrap at big text sizes."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QIntValidator, QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QPlainTextEdit, QProgressBar, QSizePolicy, QVBoxLayout,
                               QWidget)

from .. import APP_FORMER_NAME, APP_VERSION, GITHUB_REPO
from ..engine import CANCELLED, DONE, ERROR, QUEUED, RUNNING, SKIPPED
from ..media import fmt_duration, fmt_size
from ..presets import (AUDIO_FAMILIES, FAMILY_LABELS, FAMILY_PRESETS, LOUDNESS_LABELS, QUALITIES, QUALITY_LABELS,
                       VIDEO_PRESETS)
from ..tagger import COVER_SIZES
from .parts import LabeledToggle, breakable, breakable_name, fit_combo, flow_box, labelled
from .theme.brand import AppLogo, SplitTitle
from .theme.flowlayout import FlowLayout
from .theme.layout import SideBySide, header, pad, px, scroll_page
from .theme.settings_kit import combo, field
from .theme.widgets import AppMark, GlassPanel, SegmentedControl, button, ibutton, icon_only, label

TITLE_ROLES = ("action", "danger")      # "Tek" in the theme's gold button colour, "Shift" in its ember red
STATUS_TEXT = {QUEUED: "Waiting", RUNNING: "Working", DONE: "Done", ERROR: "Failed", CANCELLED: "Cancelled",
               SKIPPED: "Skipped"}
STATUS_CHIP = {QUEUED: "dim", RUNNING: "accent", DONE: "accent", ERROR: "danger", CANCELLED: "warn", SKIPPED: "warn"}
RATE_LABELS = {0: "Keep", 44100: "44.1 kHz", 48000: "48 kHz", 96000: "96 kHz"}
CHANNEL_LABELS = {0: "Keep", 2: "Stereo", 1: "Mono"}
DEPTH_LABELS = {0: "Keep", 16: "16-bit", 24: "24-bit"}
TAG_LABELS = (("album", "Album"), ("keep", "Keep"), ("strip", "None"))


def title_widget(role: str | None = None) -> SplitTitle:
    t = SplitTitle("Tek", "Shift", first_role=TITLE_ROLES[0], second_role=TITLE_ROLES[1])
    if role:
        t.setProperty("role", role)
    return t


def bar_button(text: str, icon: str | None = None, variant: str | None = None, cb=None):
    b = ibutton(text, icon, variant) if icon else button(text, variant)
    b.keep_full_text = True
    if cb is not None:
        b.clicked.connect(lambda _=False: cb())
    return b


def card(title: str = "", hint: str = "") -> tuple[GlassPanel, QVBoxLayout]:
    c = GlassPanel("card", 14)
    v = QVBoxLayout(c)
    v.setContentsMargins(pad(18), pad(14), pad(18), pad(16))
    v.setSpacing(px(8))
    if title:
        v.addWidget(label(title, "title", wrap=True))
    if hint:
        v.addWidget(label(hint, "caption", wrap=True))
    return c, v


def clear_layout(box) -> None:
    while box.count():
        w = box.takeAt(0).widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()


def _combo_from(mapping: dict, current, name: str, on_change) -> QWidget:
    keys = list(mapping)
    c = fit_combo([mapping[k] for k in keys], keys.index(current) if current in keys else 0, name)
    c.currentIndexChanged.connect(lambda i: on_change(keys[i]))
    return c


# ---------------------------------------------------------------------------------------------- Convert
class DropZone(GlassPanel):
    """Drop files or folders anywhere on it (audio and video mixed)."""

    def __init__(self, win):
        super().__init__("card", 16)
        self.win = win
        self.setAcceptDrops(True)
        self.setAccessibleName("Drop files or folders here")
        v = QVBoxLayout(self)
        v.setContentsMargins(pad(20), pad(18), pad(20), pad(18))
        v.setSpacing(px(8))
        top = QHBoxLayout()
        top.setSpacing(px(12))
        top.addWidget(AppMark(30, "shift"), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(label("Drop audio or video files here", "title", wrap=True))
        col.addWidget(label("Folders too: TekShift finds the media inside. Your originals are only read, never "
                            "changed, and nothing is ever written over.", "caption", wrap=True))
        top.addLayout(col, 1)
        v.addLayout(top)
        box, f = flow_box(px(8))
        self.add_files = bar_button("Add files…", "plus", "primary", win.add_files_dialog)
        self.add_folder = bar_button("Add folder…", "folder", None, win.add_folder_dialog)
        self.clear = bar_button("Clear list", "trash", "flat", win.clear_items)
        for b in (self.add_files, self.add_folder, self.clear):
            f.addWidget(b)
        v.addWidget(box)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and not self.win.running:
            e.acceptProposedAction()
            self.set_hot(True)

    def dragLeaveEvent(self, e):
        self.set_hot(False)

    def dropEvent(self, e):
        self.set_hot(False)
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.win.add_paths(paths)
            e.acceptProposedAction()


class FileRow(GlassPanel):
    def __init__(self, win, item):
        super().__init__("card", 12)
        self.win, self.item = win, item
        h = QHBoxLayout(self)
        h.setContentsMargins(pad(14), pad(8), pad(10), pad(8))
        h.setSpacing(px(10))
        kind = {"audio": "Audio", "video": "Video"}.get(item.kind, "?")
        col = QVBoxLayout()
        col.setSpacing(1)
        name = label(breakable_name(item.filename), "title", wrap=True)
        name.setToolTip(item.source)
        col.addWidget(name)
        bits = [b for b in (fmt_duration(item.duration) if item.duration else "", item.summary(),
                            fmt_size(item.size) if item.size else "") if b]
        meta = QHBoxLayout()                         # the kind chip sits on the detail line, so it never adds width
        meta.setSpacing(px(8))
        meta.addWidget(label(kind, chip="dim" if item.kind == "audio" else "accent"), 0, Qt.AlignTop)
        sub = label(item.error or " · ".join(bits), "caption", wrap=True)
        if item.error:
            sub.setProperty("role", "accent")
        meta.addWidget(sub, 1)
        col.addLayout(meta)
        h.addLayout(col, 1)
        rm = icon_only("close", "Remove from the list")
        rm.setAccessibleName(f"Remove {item.filename}")
        rm.setEnabled(not win.running)
        rm.clicked.connect(lambda _=False, i=item.id: win.remove_item(i))
        h.addWidget(rm, 0, Qt.AlignVCenter)


class JobRow(GlassPanel):
    """One output in the queue: what, where, progress, ETA, encoder, result."""

    def __init__(self, win, job):
        super().__init__("card", 12)
        self.win, self.job = win, job
        v = QVBoxLayout(self)
        v.setContentsMargins(pad(14), pad(10), pad(12), pad(10))
        v.setSpacing(px(4))
        top = QHBoxLayout()
        top.setSpacing(px(10))
        self.chip = label("", chip="dim")
        top.addWidget(self.chip, 0, Qt.AlignVCenter)
        self.name = label("", "title", wrap=True)
        top.addWidget(self.name, 1)
        self.open_btn = icon_only("folder", "Show in folder")
        self.open_btn.setAccessibleName("Show in folder")
        self.open_btn.clicked.connect(lambda _=False: win.open_path(os.path.dirname(job.final_path or job.target)))
        top.addWidget(self.open_btn, 0, Qt.AlignVCenter)
        v.addLayout(top)
        self.detail = label("", "caption", wrap=True)
        v.addWidget(self.detail)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        v.addWidget(self.bar)
        self.error = label("", "caption", wrap=True)
        self.error.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.error)
        self.sync()

    def sync(self):
        j = self.job
        self.chip.setText(STATUS_TEXT.get(j.status, j.status))
        self.chip.setProperty("chip", STATUS_CHIP.get(j.status, "dim"))
        self.chip.style().unpolish(self.chip)
        self.chip.style().polish(self.chip)
        self.name.setText(breakable_name(os.path.basename(j.final_path or j.target) if j.status != SKIPPED
                                         else j.item.filename))
        bits = [j.label if j.status != SKIPPED else "", f"from {j.item.filename}" if j.status != SKIPPED else ""]
        if j.status == RUNNING:
            if j.stage:
                bits.append(j.stage)
            bits.append(f"{j.progress * 100:.0f}%")
            if j.eta is not None:
                bits.append(f"about {fmt_duration(j.eta)} left")
            if j.speed:
                bits.append(f"{j.speed:.1f}× speed")
        if j.encoder and j.status in (RUNNING, DONE):
            bits.append(j.encoder)
        if j.status == DONE and j.final_path and os.path.exists(j.final_path):
            bits.append(fmt_size(os.path.getsize(j.final_path)))
        if j.note:
            bits.append(j.note)
        self.detail.setText(" · ".join(b for b in bits if b))
        self.bar.setVisible(j.status in (RUNNING, QUEUED))
        self.bar.setValue(int(j.progress * 1000))
        self.error.setVisible(bool(j.error))
        self.error.setText(j.error)
        self.open_btn.setVisible(j.status == DONE)


class ConvertPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        s = win.settings
        root = scroll_page(self, 12)
        self.mode = SegmentedControl([("audio", "Audio"), ("video", "Video")], s.mode)
        self.mode.setAccessibleName("Mode: audio or video")
        self.mode.changed.connect(win.set_mode)
        root.addWidget(header("Convert", "Audio to MP3, FLAC, Opus and more, with album tags. Video to MP4, WebM "
                              "or MKV, sized for sharing. All on this PC.", self.mode))
        root.addWidget(DropZone(win))
        root.addWidget(self._audio_options() if s.mode == "audio" else self._video_options())
        root.addWidget(self._output_card())
        # action bar
        bar, f = flow_box(px(10))
        self.start = bar_button("Convert", "shift", "primary", win.start)
        self.cancel = bar_button("Cancel", "close", "danger", win.cancel)
        self.retry = bar_button("Retry failed", "retry", None, win.retry_failed)
        self.clear_done = bar_button("Clear finished", "trash", "flat", win.clear_finished)
        for b in (self.start, self.cancel, self.retry, self.clear_done):
            f.addWidget(b)
        root.addWidget(bar)
        self.overall = QProgressBar()
        self.overall.setRange(0, 1000)
        self.overall.setTextVisible(False)
        root.addWidget(self.overall)
        self.status = label("", "dim", wrap=True)
        root.addWidget(self.status)
        # queue then files
        self.queue_title = label("QUEUE", "eyebrow")
        root.addWidget(self.queue_title)
        self.queue_box = QVBoxLayout()
        self.queue_box.setSpacing(px(6))
        root.addLayout(self.queue_box)
        self.files_title = label("FILES", "eyebrow")
        root.addWidget(self.files_title)
        self.files_box = QVBoxLayout()
        self.files_box.setSpacing(px(6))
        root.addLayout(self.files_box)
        self.empty = label("Nothing added yet.", "faint", wrap=True)
        root.addWidget(self.empty)
        root.addStretch(1)
        self.job_rows: dict[int, JobRow] = {}
        self.refresh()

    # ---- option cards
    def _audio_options(self) -> QWidget:
        win, s = self.win, self.win.settings
        c, v = card("Audio formats", "Pick one or more. With more than one, each format gets its own folder.")
        grid_holder = QWidget()
        g = FlowLayout(grid_holder, spacing=px(14))
        self.family_toggles = {}
        for fam in AUDIO_FAMILIES:
            presets = FAMILY_PRESETS[fam]
            chosen = win.chosen_preset(fam)
            box = QWidget()
            bv = QVBoxLayout(box)
            bv.setContentsMargins(0, 0, 0, 0)
            bv.setSpacing(px(4))
            t = LabeledToggle(FAMILY_LABELS[fam], chosen is not None)
            t.toggled.connect(lambda on, f=fam: win.toggle_family(f, on))
            self.family_toggles[fam] = t
            bv.addWidget(t)
            if len(presets) > 1:
                keys = [p.key for p in presets]
                cb = fit_combo([p.label for p in presets], keys.index(chosen) if chosen in keys else 0, f"{fam} quality")
                cb.currentIndexChanged.connect(lambda i, f=fam, k=keys: win.pick_family_preset(f, k[i]))
                bv.addWidget(cb)
            if fam == "Opus":
                ext = combo([".opus", ".ogg"], 0 if s.default_opus_ext == ".opus" else 1)
                ext.setAccessibleName("Opus file type")
                ext.currentTextChanged.connect(lambda t_: win.update_setting(default_opus_ext=t_))
                bv.addWidget(ext)
            g.addWidget(box)
        v.addWidget(grid_holder)
        row, f = flow_box(px(14))
        f.addWidget(labelled("Sample rate", _combo_from(RATE_LABELS, s.sample_rate, "Sample rate",
                                                         lambda k: win.update_setting(sample_rate=k))))
        f.addWidget(labelled("Channels", _combo_from(CHANNEL_LABELS, s.channels, "Channels",
                                                      lambda k: win.update_setting(channels=k))))
        f.addWidget(labelled("Bit depth (lossless)", _combo_from(DEPTH_LABELS, s.bit_depth, "Bit depth",
                                                                  lambda k: win.update_setting(bit_depth=k))))
        f.addWidget(labelled("Loudness", _combo_from(LOUDNESS_LABELS, s.loudness, "Loudness",
                                                      lambda k: win.update_setting(loudness=k))))
        v.addWidget(row)
        tags = SegmentedControl(list(TAG_LABELS), s.tags_mode)
        tags.setAccessibleName("Tags")
        tags.changed.connect(lambda k: win.update_setting(rebuild=False, tags_mode=k))
        trow, tf = flow_box(px(10))
        tf.addWidget(label("Tags", "dim"))
        tf.addWidget(tags)
        tf.addWidget(bar_button("Edit album tags", "tag", "flat", lambda: win.navigate("album")))
        v.addWidget(trow)
        return c

    def _video_options(self) -> QWidget:
        win, s = self.win, self.win.settings
        vp = VIDEO_PRESETS[s.video_preset]
        c, v = card("Video preset", vp.hint)
        keys = list(VIDEO_PRESETS)
        pc = fit_combo([VIDEO_PRESETS[k].label for k in keys], keys.index(s.video_preset), "Video preset")
        pc.currentIndexChanged.connect(lambda i: win.update_setting(rebuild=True, video_preset=keys[i]))
        v.addWidget(pc)
        row, f = flow_box(px(14))
        if vp.kind == "encode" and not vp.target_mb:
            q = SegmentedControl([(k, QUALITY_LABELS[k]) for k in QUALITIES], s.video_quality)
            q.setAccessibleName("Quality")
            q.changed.connect(lambda k: win.update_setting(video_quality=k))
            f.addWidget(labelled("Quality", q))
        if vp.kind == "encode":
            hw = LabeledToggle("Use the graphics card", s.hardware == "auto",
                               "Faster on NVIDIA, Intel and AMD graphics. Falls back to the CPU on its own.")
            hw.toggled.connect(lambda on: win.update_setting(hardware="auto" if on else "cpu"))
            f.addWidget(hw)
        strip = LabeledToggle("Remove metadata", s.strip_metadata,
                              "Takes out titles, dates and location before sharing.")
        strip.toggled.connect(lambda on: win.update_setting(strip_metadata=on))
        f.addWidget(strip)
        v.addWidget(row)
        if vp.target_mb:
            v.addWidget(label(f"TekShift works out the bitrate from each video's length so the file lands under "
                              f"{vp.target_mb:g} MB, lowers the size if it must, and checks the result.",
                              "caption", wrap=True))
        return c

    def _output_card(self) -> QWidget:
        win = self.win
        c, v = card("Save to")
        self.out_label = label(breakable(win.out_dir or "No folder chosen yet"), "caption", wrap=True)
        self.out_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.out_label)
        row, f = flow_box(px(8))
        f.addWidget(bar_button("Change…", "folder", None, win.choose_out_dir))
        f.addWidget(bar_button("Open", "open", "flat", lambda: win.open_path(win.out_dir)))
        v.addWidget(row)
        return c

    # ---- repaint from window state
    def _clear(self, box):
        clear_layout(box)

    def refresh(self):
        win = self.win
        self._clear(self.files_box)
        for item in win.items:
            self.files_box.addWidget(FileRow(win, item))
        self._clear(self.queue_box)
        self.job_rows = {}
        for job in win.jobs:
            row = JobRow(win, job)
            self.job_rows[job.id] = row
            self.queue_box.addWidget(row)
        self.files_title.setVisible(bool(win.items))
        self.queue_title.setVisible(bool(win.jobs))
        self.empty.setVisible(not win.items and not win.jobs)
        self.sync_status()

    def sync_job(self, job_id: int):
        row = self.job_rows.get(job_id)
        if row is not None:
            row.sync()
        self.sync_status()

    def sync_status(self):
        win = self.win
        n = len(win.items)
        self.start.setLabel(win.start_label())
        self.start.setEnabled(bool(n) and not win.running)
        self.cancel.setVisible(win.running)
        self.retry.setVisible(not win.running and any(j.status in (ERROR, CANCELLED) for j in win.jobs))
        self.clear_done.setVisible(not win.running and bool(win.jobs))
        self.overall.setVisible(win.running)
        self.overall.setValue(int(win.overall_progress() * 1000))
        self.status.setText(win.status_text)
        self.status.setVisible(bool(win.status_text))
        self.out_label.setText(breakable(win.out_dir or "No folder chosen yet"))


# ---------------------------------------------------------------------------------------------- Album tags
class AlbumPage(QWidget):
    FIELDS = (("artist", "Artist"), ("album", "Album"), ("album_artist", "Album artist"), ("year", "Year"),
              ("genre", "Genre"), ("comment", "Comment"))

    def __init__(self, win):
        super().__init__()
        self.win = win
        root = scroll_page(self, 12)
        root.addWidget(header("Album tags", "Used in Audio mode when Tags is set to Album tags. The same as the "
                              "1.x tagger: album fields, cover art, and per-track title, number and lyrics."))
        c, v = card("Album")
        grid_holder = QWidget()
        g = FlowLayout(grid_holder, spacing=px(12))
        self.edits = {}
        for key, name in self.FIELDS:
            e = field(getattr(win.album, key))
            e.setAccessibleName(name)
            e.setMinimumWidth(pad(220))       # pad: grows less than text, so big text stacks the boxes
            e.textChanged.connect(lambda t, k=key: setattr(win.album, k, t.strip()))
            self.edits[key] = e
            box = QWidget()
            bv = QVBoxLayout(box)
            bv.setContentsMargins(0, 0, 0, 0)
            bv.setSpacing(2)
            bv.addWidget(label(name, "dim"))
            bv.addWidget(e)
            g.addWidget(box)
        v.addWidget(grid_holder)
        root.addWidget(c)
        # cover
        c, v = card("Cover art", "PNG or JPEG. Goes into MP3, M4A, ALAC, FLAC, Opus and OGG (not WAV).")
        self.thumb = label("")
        self.thumb.setFixedSize(pad(96), pad(96))
        self.thumb.setAlignment(Qt.AlignCenter)
        self.thumb.setProperty("chip", "dim")
        col_holder = QWidget()
        col = QVBoxLayout(col_holder)
        col.setContentsMargins(0, 0, 0, 0)
        self.cover_label = label("", "caption", wrap=True)
        col.addWidget(self.cover_label)
        row, f = flow_box(px(8))
        f.addWidget(bar_button("Choose…", "folder", None, win.choose_cover))
        f.addWidget(bar_button("Clear", "close", "flat", win.clear_cover))
        size_map = {k: ("Keep original" if not k else f"Shrink to {k} px") for k in COVER_SIZES}
        f.addWidget(_combo_from(size_map, win.settings.cover_max_px, "Cover size",
                                lambda k: win.update_setting(cover_max_px=k)))
        col.addWidget(row)
        v.addWidget(SideBySide(self.thumb, col_holder, min_main=260, spacing=14))
        root.addWidget(c)
        # tracks
        c, v = card("Tracks", "Order here is the track order. Video files give their sound.")
        row, f = flow_box(px(8))
        f.addWidget(bar_button("Number 1…N", "queue", None, win.number_tracks))
        f.addWidget(bar_button("Use file names", "retry", "flat", win.titles_from_names))
        v.addWidget(row)
        self.tracks = QVBoxLayout()
        self.tracks.setSpacing(px(6))
        v.addLayout(self.tracks)
        root.addWidget(c)
        root.addStretch(1)
        self.refresh()

    def refresh(self):
        win = self.win
        for key, e in self.edits.items():
            if e.text() != getattr(win.album, key):
                e.blockSignals(True)
                e.setText(getattr(win.album, key))
                e.blockSignals(False)
        path = win.album.cover_path
        self.cover_label.setText(breakable(path) if path else "No cover chosen.")
        pm = QPixmap(path) if path else QPixmap()
        if not pm.isNull():
            self.thumb.setPixmap(pm.scaled(self.thumb.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.thumb.setPixmap(QPixmap())
            self.thumb.setText("No cover")
        clear_layout(self.tracks)
        items = [i for i in win.items if i.has_audio and not i.error]
        if not items:
            self.tracks.addWidget(label("Add audio files on the Convert screen first.", "faint", wrap=True))
        for pos, item in enumerate(items):
            self.tracks.addWidget(TrackRow(win, item, pos, len(items)))


class TrackRow(GlassPanel):
    def __init__(self, win, item, pos: int, count: int):
        super().__init__("card", 12)
        v = QVBoxLayout(self)
        v.setContentsMargins(pad(12), pad(8), pad(10), pad(8))
        v.setSpacing(px(4))
        top = QHBoxLayout()
        top.setSpacing(pad(8))
        no = field(str(item.track_no or ""))
        no.setValidator(QIntValidator(0, 999))
        no.setMaximumWidth(pad(64))
        no.setMinimumWidth(pad(48))
        no.setAccessibleName(f"Track number for {item.filename}")
        no.textChanged.connect(lambda t: setattr(item, "track_no", int(t) if t.isdigit() else 0))
        top.addWidget(no)
        title = field(item.title)
        title.setAccessibleName(f"Title for {item.filename}")
        title.textChanged.connect(lambda t: setattr(item, "title", t))
        top.addWidget(title, 1)
        up = icon_only("chevron_up", "Move up")
        up.setAccessibleName("Move up")
        up.setEnabled(pos > 0)
        up.clicked.connect(lambda _=False: win.move_item(item.id, -1))
        down = icon_only("chevron_down", "Move down")
        down.setAccessibleName("Move down")
        down.setEnabled(pos < count - 1)
        down.clicked.connect(lambda _=False: win.move_item(item.id, 1))
        top.addWidget(up)
        top.addWidget(down)
        v.addLayout(top)
        meta = FlowLayout(spacing=px(10))
        meta.addWidget(label(breakable_name(item.filename), "caption", wrap=True))
        lyr = bar_button("Lyrics…" if not item.lyrics else "Lyrics ✓", None, "flat")
        meta.addWidget(lyr)
        holder = QWidget()
        holder.setLayout(meta)
        v.addWidget(holder)
        self.lyrics = QPlainTextEdit(item.lyrics)
        self.lyrics.setAccessibleName(f"Lyrics for {item.filename}")
        self.lyrics.setPlaceholderText("Lyrics (optional). Saved into MP3, M4A, FLAC, Opus and OGG.")
        self.lyrics.setFixedHeight(px(110))
        self.lyrics.textChanged.connect(lambda: setattr(item, "lyrics", self.lyrics.toPlainText()))
        self.lyrics.setVisible(item.id in win.lyrics_open)
        v.addWidget(self.lyrics)

        def toggle():
            on = not self.lyrics.isVisible()
            self.lyrics.setVisible(on)
            (win.lyrics_open.add if on else win.lyrics_open.discard)(item.id)
        lyr.clicked.connect(lambda _=False: toggle())


# ---------------------------------------------------------------------------------------------- History
class HistoryPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        root = scroll_page(self, 10)
        root.addWidget(header("History", "Files made since TekShift started. Nothing is kept after you close it.",
                              bar_button("Clear", "trash", "flat", win.clear_history)))
        self.box = QVBoxLayout()
        self.box.setSpacing(px(6))
        root.addLayout(self.box)
        root.addStretch(1)
        self.refresh()

    def refresh(self):
        clear_layout(self.box)
        if not self.win.history:
            self.box.addWidget(label("Nothing converted yet.", "faint", wrap=True))
        for job in reversed(self.win.history):
            self.box.addWidget(JobRow(self.win, job))


# ---------------------------------------------------------------------------------------------- About
class AboutPage(QWidget):
    BUILT_ON = [("FFmpeg (LGPL build)", "LGPL-2.1+", "Does every conversion, as a separate program"),
                ("Qt for Python (PySide6)", "LGPL-3.0", "The windows and controls you see"),
                ("Pillow", "MIT-CMU", "Shrinks cover pictures"),
                ("Python", "PSF", "The language TekShift is written in")]

    def __init__(self, win):
        super().__init__()
        self.win = win
        root = scroll_page(self, 8)
        wrap = QHBoxLayout()
        wrap.addStretch(1)
        panel = GlassPanel("panel", 20)
        panel.setMaximumWidth(px(780))
        panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        wrap.addWidget(panel, 100)
        wrap.addStretch(1)
        root.addLayout(wrap)
        root.addStretch(1)
        v = QVBoxLayout(panel)
        side = min(pad(24), 28)
        v.setContentsMargins(side, pad(28), side, pad(26))
        v.setSpacing(px(8))
        logo = AppLogo(win.logo_path, 68)
        col_holder = QWidget()
        col = QVBoxLayout(col_holder)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(3)
        row = FlowLayout(spacing=10)
        self.title = title_widget("h1")
        row.addWidget(self.title)
        row.addWidget(label(f"v{APP_VERSION}", chip="accent"))
        col.addLayout(row)
        col.addWidget(label("Free audio and video converter with an album tagger. Built for the Tribe; asks nothing "
                            "in return. No account, no cloud, no tracking, no ads, no watermarks. Your files are "
                            "only read, and nothing is ever written over. MIT licence.", "dim", wrap=True))
        col.addWidget(label(f"Formerly {APP_FORMER_NAME}. The GitHub project keeps its old name ({GITHUB_REPO}) so "
                            "old links keep working.", "faint", wrap=True))
        v.addWidget(SideBySide(logo if logo.has_image() else AppMark(68, "shift"), col_holder, min_main=300,
                               spacing=20))
        v.addSpacing(px(10))
        v.addWidget(label("THIS COMPUTER", "eyebrow", wrap=True))
        self.info = {}
        for key, name in (("ffmpeg", "ffmpeg"), ("settings", "Settings folder"), ("display", "Display")):
            v.addWidget(label(name, "title"))
            lb = label("", "caption", wrap=True)
            lb.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.info[key] = lb
            v.addWidget(lb)
        v.addSpacing(px(10))
        v.addWidget(label("BUILT ON", "eyebrow", wrap=True))
        for name, lic, why in self.BUILT_ON:
            r = FlowLayout(spacing=px(14))
            r.setContentsMargins(0, px(7), 0, px(7))
            r.addWidget(label(name, "title", wrap=True))
            r.addWidget(label(why, "caption", wrap=True))
            r.addWidget(label(lic, chip="accent"))
            holder = QWidget()
            holder.setLayout(r)
            v.addWidget(holder)
        v.addSpacing(px(6))
        v.addWidget(label("TekShift only goes online when you ask it to check for updates (one question to GitHub; "
                          "nothing about you or your files is sent). The start-up check is off unless you switch it "
                          "on in Settings. ffmpeg is only allowed to open local files.", "faint", wrap=True))
        v.addSpacing(px(12))
        row = FlowLayout(spacing=10)
        row.setContentsMargins(0, 0, 0, 0)
        self.gh = bar_button("GitHub", "link", "primary", lambda: win.open_url(win.URL_GITHUB))
        self.ov = bar_button("overseer.ae", "link", None, lambda: win.open_url(win.URL_OVERSEER))
        self.up = bar_button("Check updates", "retry", None, lambda: win.check_updates(manual=True))
        self.copy = bar_button("Copy details", "paste", None, win.copy_details)
        for b in (self.gh, self.ov, self.up, self.copy):
            row.addWidget(b)
        holder = QWidget()
        holder.setLayout(row)
        v.addWidget(holder)
        self.update_status = label(win.update_status, "caption", wrap=True)
        v.addWidget(self.update_status)
        self.refresh()

    def refresh(self):
        for key, text in self.win.about_info().items():
            if key in self.info:
                self.info[key].setText(breakable(text))
