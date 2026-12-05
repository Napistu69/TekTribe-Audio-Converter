"""Tk GUI for the TekTribe Audio Converter."""
from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, APP_VERSION, URL_GITHUB, URL_OVERSEER, config, scaling, updates
from . import theme as T
from .dialogs import AboutDialog, SettingsDialog, style_titlebar
from .engine import NAME_PATTERNS, ConvertOptions, Converter, SafetyError
from .ffmpeg_locator import MISSING_HELP, FfmpegInfo, locate, remember
from .models import AUDIO_INPUT_EXTS, AlbumMeta, Track, fmt_duration, probe_source, scan_folder
from .presets import FAMILY_PRESETS, OutputSpec
from .scaling import hair, px
from .settings import Settings
from .widgets import Chip, FlatButton, Link, Panel, ScrollArea, StatusPill, draw_mark

COVER_SIZES = {"Original image": None, "Max 1400 px (JPEG)": 1400, "Max 1000 px (JPEG)": 1000, "Max 600 px (JPEG)": 600}
PROTECTED_HINTS = ("proton drive",)
UI_FONTS = ["Segoe UI Variable Text", "Segoe UI", "Inter", "Noto Sans", "DejaVu Sans"]
MONO_FONTS = ["Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono"]
LOG_LIMIT = 600


def enable_windows_dpi_awareness() -> str:
    """Kept for callers of v1.0: per-monitor DPI awareness before Tk exists (see scaling.make_dpi_aware)."""
    return scaling.make_dpi_aware()


def _pick_font(root, names, fallback):
    fams = set(tkfont.families(root))
    return next((n for n in names if n in fams), fallback)


class App:
    def __init__(self, root: tk.Tk, settings: Settings | None = None):
        self.root = root
        self.settings = settings or Settings.load()
        self.tracks: list[Track] = []
        self.cover_path = ""
        self.cover_img = None
        self._cover_pil = None
        self.cover_info_text = ""
        self.ffmpeg: FfmpegInfo = FfmpegInfo(None, "missing")
        self.events: queue.Queue = queue.Queue()
        self.converter: Converter | None = None
        self.worker: threading.Thread | None = None
        self.last_out = ""
        self.total_jobs = 0
        self.progress_value = 0.0
        self.log_buffer: list[tuple[str, str | None]] = []
        self.update_result: updates.UpdateResult | None = None
        self._checking = False
        self._loading_track = False
        self._ui_ready = False
        self.shell: tk.Frame | None = None

        self.settings.apply_theme()
        self.factor = scaling.resolve(root, self.settings.ui_scale)
        scaling.apply_to_tk(root, self.factor)
        self.f_body = self.f_small = self.f_head = self.f_title = self.f_btn = self.f_cta = self.f_mono = None
        self._fonts()
        self._init_vars()
        self._styles()
        root.title(f"{APP_NAME}  ·  v{APP_VERSION}")
        root.configure(bg=T.VOID)
        self._icon()
        self._build_shell()
        self._place_window(first=True)
        scaling.clamp_when_mapped(root)
        root.bind("<Configure>", lambda e: self._layout_actions() if e.widget is root else None, add="+")
        self._layout_actions()
        style_titlebar(root, T.is_dark(T.VOID))
        self.refresh_ffmpeg()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<Control-comma>", lambda e: self.open_settings())
        root.bind("<F1>", lambda e: self.open_about())
        self._poll_id = self.root.after(60, self._poll)
        if self.settings.check_updates_on_startup:
            self.root.after(1500, lambda: self.check_updates(manual=False))

    # ------------------------------------------------------------------ setup
    def _fonts(self):
        s = self.settings
        families = set(tkfont.families(self.root))
        self.default_family = _pick_font(self.root, UI_FONTS, "TkDefaultFont")
        family = s.font_family if s.font_family in families else self.default_family
        mono = _pick_font(self.root, MONO_FONTS, "TkFixedFont")
        n = s.font_size
        specs = {
            "f_body": dict(family=family, size=n), "f_small": dict(family=family, size=max(7, n - 1)),
            "f_head": dict(family=family, size=max(7, n - 1), weight="bold"),
            "f_title": dict(family=family, size=n + 6, weight="bold"), "f_btn": dict(family=family, size=n, weight="bold"),
            "f_cta": dict(family=family, size=n + 2, weight="bold"), "f_mono": dict(family=mono, size=max(7, n - 1)),
        }
        for name, spec in specs.items():
            font = getattr(self, name)
            if font is None:
                setattr(self, name, tkfont.Font(**spec))
            else:
                font.configure(**spec)

    def _init_vars(self):
        """Variables outlive the widgets, so the whole UI can be rebuilt without losing what was typed."""
        s = self.settings
        self.album_vars = {k: tk.StringVar() for k in ("artist", "album", "album_artist", "year", "genre", "comment")}
        self.preset_vars = {}
        for presets in FAMILY_PRESETS.values():
            for pr in presets:
                self.preset_vars[pr.key] = tk.BooleanVar(value=pr.key in s.default_presets)
        self.opus_ext = tk.StringVar(value=s.default_opus_ext)
        self.force_sub = tk.BooleanVar(value=False)
        self.name_pattern = tk.StringVar(value=NAME_PATTERNS["nn_title"])
        self.cover_size = tk.StringVar(value="Original image")
        self.out_var = tk.StringVar(value=s.default_output_dir or config.load().get("last_output_dir", ""))
        self.t_src = tk.StringVar(value="Select a track")
        self.t_title = tk.StringVar()
        self.t_no = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready")
        self.pct_var = tk.StringVar(value="")
        self.out_var.trace_add("write", lambda *a: self._update_summary())
        self.t_title.trace_add("write", lambda *a: self.apply_track_edits())
        self.t_no.trace_add("write", lambda *a: self.apply_track_edits())

    def _styles(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        arrow = px(16)
        row_h = max(px(28), self.f_body.metrics("linespace") + px(12))
        st.configure(".", background=T.VOID_PANEL, foreground=T.TEXT, fieldbackground=T.VOID_RAISED,
                     bordercolor=T.VOID_LINE, lightcolor=T.VOID_LINE, darkcolor=T.VOID_LINE, troughcolor=T.VOID_RAISED,
                     focuscolor=T.TEAL, selectbackground=T.TEAL_DIM, selectforeground=T.ICE, font=self.f_body)
        st.configure("Treeview", background=T.VOID_RAISED, fieldbackground=T.VOID_RAISED, foreground=T.TEXT,
                     rowheight=row_h, borderwidth=0, font=self.f_body)
        st.map("Treeview", background=[("selected", T.TEAL_DIM)], foreground=[("selected", T.ICE)])
        st.configure("Treeview.Heading", background=T.VOID_PANEL, foreground=T.TEXT_MUTED, font=self.f_head,
                     relief="flat", borderwidth=0, padding=(px(6), px(6)))
        st.map("Treeview.Heading", background=[("active", T.VOID_HOVER)])
        st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        st.configure("Void.Horizontal.TProgressbar", troughcolor=T.VOID_RAISED, background=T.TEAL,
                     lightcolor=T.CYAN, darkcolor=T.TEAL, bordercolor=T.VOID_LINE, thickness=px(8))
        st.configure("Vertical.TScrollbar", background=T.VOID_LINE, troughcolor=T.VOID_RAISED, arrowcolor=T.TEXT_MUTED,
                     bordercolor=T.VOID_RAISED, gripcount=0, arrowsize=arrow)
        st.map("Vertical.TScrollbar", background=[("active", T.TEAL_DIM)])
        st.configure("TCombobox", fieldbackground=T.VOID_RAISED, background=T.VOID_RAISED, foreground=T.TEXT,
                     arrowcolor=T.CYAN, bordercolor=T.VOID_LINE, padding=px(4), arrowsize=arrow)
        st.map("TCombobox", fieldbackground=[("readonly", T.VOID_RAISED)], foreground=[("readonly", T.TEXT)],
               selectbackground=[("readonly", T.VOID_RAISED)], selectforeground=[("readonly", T.TEXT)],
               bordercolor=[("focus", T.TEAL)])
        st.configure("TSpinbox", fieldbackground=T.VOID_RAISED, background=T.VOID_RAISED, foreground=T.TEXT,
                     arrowcolor=T.CYAN, bordercolor=T.VOID_LINE, padding=px(4), arrowsize=arrow)
        st.configure("Void.TCheckbutton", background=T.VOID_PANEL, foreground=T.TEXT_MUTED, indicatorbackground=T.VOID_RAISED,
                     indicatorforeground=T.CYAN, font=self.f_small, indicatorsize=px(14), indicatormargin=px(4))
        st.map("Void.TCheckbutton", background=[("active", T.VOID_PANEL)], indicatorbackground=[("selected", T.TEAL_DIM)])
        self.root.option_add("*TCombobox*Listbox.background", T.VOID_RAISED)
        self.root.option_add("*TCombobox*Listbox.foreground", T.TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", T.TEAL_DIM)
        self.root.option_add("*TCombobox*Listbox.selectForeground", T.ICE)
        self.root.option_add("*TCombobox*Listbox.font", self.f_body)

    def _icon(self):
        here = os.path.join(getattr(sys, "_MEIPASS", config.app_dir()), "assets", "icon.png")
        try:
            self._icon_img = tk.PhotoImage(file=here)
            self.root.iconphoto(True, self._icon_img)
        except Exception:
            pass

    def entry(self, parent, var, **kw):
        return tk.Entry(parent, textvariable=var, bg=T.VOID_RAISED, fg=T.TEXT, insertbackground=T.CYAN,
                        relief="flat", highlightthickness=hair(), highlightbackground=T.VOID_LINE, highlightcolor=T.TEAL,
                        font=self.f_body, disabledbackground=T.VOID_PANEL, readonlybackground=T.VOID_PANEL, **kw)

    def label(self, parent, text, muted=True, font=None, **kw):
        return tk.Label(parent, text=text, bg=kw.pop("bg", T.VOID_PANEL), fg=T.TEXT_MUTED if muted else T.TEXT,
                        font=font or self.f_small, **kw)

    # ------------------------------------------------------------------ display info
    def auto_percent(self) -> int:
        return int(round(scaling.auto_factor(self.root) * 100))

    def display_summary(self) -> str:
        mode = "Auto" if not self.settings.ui_scale else "manual"
        dpi = scaling.detect_dpi(self.root)
        wx, wy, ww, wh = scaling.work_area(self.root)
        return (f"UI scale {self.factor * 100:.0f}% ({mode}), system {dpi:.0f} DPI, "
                f"screen {self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}, "
                f"work area {ww}x{wh} at {wx},{wy}, DPI awareness: {scaling.AWARENESS}")

    # ------------------------------------------------------------------ shell / layout
    def _build_shell(self):
        if self.shell is not None:
            self.shell.destroy()
        self._ui_ready = False
        self.shell = tk.Frame(self.root, bg=T.VOID)
        self.shell.pack(fill="both", expand=True)
        self._build(self.shell)
        self._ui_ready = True
        self.refresh_tree()
        self._paint_cover()
        self._sync_buttons()
        self.progress["value"] = self.progress_value
        self._paint_ffmpeg()
        self._paint_update_label()

    def _build(self, parent):
        # Four bands, placed by _layout_shell: header, scrolling body, pinned CONVERT/actions, links.
        # The action band has a reserved minimum height and is never given up to the body or clamp.
        self._chrome = parent
        self._shell_key = None

        self._head_bar = tk.Frame(parent, bg=T.VOID)
        head = tk.Frame(self._head_bar, bg=T.VOID)
        head.pack(fill="x", padx=px(22), pady=(px(12), px(8)))
        mark = tk.Canvas(head, width=px(40), height=px(40), bg=T.VOID, highlightthickness=0)
        draw_mark(mark, px(40))
        mark.pack(side="left", padx=(0, px(12)))
        titles = tk.Frame(head, bg=T.VOID)
        titles.pack(side="left")
        row = tk.Frame(titles, bg=T.VOID)
        row.pack(anchor="w")
        tk.Label(row, text="TekTribe", bg=T.VOID, fg=T.GOLD, font=self.f_title).pack(side="left")
        tk.Label(row, text=" Audio Converter", bg=T.VOID, fg=T.TEXT, font=self.f_title).pack(side="left")
        tk.Label(titles, text="WAV masters  →  M4A · MP3 · Opus · FLAC     local conversion · no telemetry · no DRM",
                 bg=T.VOID, fg=T.TEXT_MUTED, font=self.f_small).pack(anchor="w")
        right = tk.Frame(head, bg=T.VOID)
        right.pack(side="right")
        FlatButton(right, "⚙  Settings", self.open_settings, kind="secondary", font=self.f_small).pack(side="right")
        FlatButton(right, "About", self.open_about, kind="ghost", font=self.f_small).pack(side="right", padx=(px(10), px(8)))
        self.locate_btn = FlatButton(right, "Locate ffmpeg.exe", self.locate_ffmpeg, kind="ghost", font=self.f_small)
        self.locate_btn.pack(side="right", padx=(px(10), 0))
        self.pill = StatusPill(right, self.f_small)
        self.pill.pack(side="right")
        tk.Frame(self._head_bar, bg=T.VOID_LINE, height=hair()).pack(fill="x", padx=px(22))

        self._build_actions(parent)
        self._build_footer_links(parent)
        # Body is the only band that shrinks; header and CONVERT stay outside it.
        scroll = ScrollArea(parent, bg=T.VOID)
        self._body_bar = scroll
        parent.bind("<Configure>", self._on_shell_configure, add="+")
        body = scroll.body
        body.columnconfigure(0, weight=3, uniform="c")
        body.columnconfigure(1, weight=2, uniform="c")
        body.rowconfigure(0, weight=1)
        left = tk.Frame(body, bg=T.VOID)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, px(14)))
        rightc = tk.Frame(body, bg=T.VOID)
        rightc.grid(row=0, column=1, sticky="nsew")
        self._build_sources(left)
        self._build_track(left)
        self._build_log(left)
        self._build_album(rightc)
        self._build_formats(rightc)
        self._build_output(rightc)
        self._layout_actions()
        self._layout_shell()

    def chrome_minimums(self) -> tuple[int, int]:
        """Floor for clamp: wide enough and tall enough that CONVERT stays mapped."""
        min_w, min_h = px(200), px(80)
        try:
            min_w = max(min_w, self.convert_btn.winfo_reqwidth() + px(48))
        except Exception:
            pass
        try:
            min_h = max(min_h, self._actions_reserved_height())
        except Exception:
            pass
        return min_w, min_h

    def _place_window(self, first=False, old_factor=None):
        root = self.root
        root.update_idletasks()
        wx, wy, ww, wh = scaling.work_area(root)
        deco_w, deco_h = scaling.decoration(root)
        max_w, max_h = max(80, ww - deco_w), max(80, wh - deco_h)
        # A modest floor only: never pin minsize to the work area, or clamp cannot shrink
        # the frame (title bar included) back inside it.
        root.minsize(min(px(400), max_w), min(px(300), max_h))
        try:
            root.maxsize(max_w, max_h)
        except tk.TclError:
            pass
        if first:
            nat_w, nat_h = self.natural_size()
            w, h = max(min(px(1280), max_w), min(nat_w, max_w)), \
                   max(min(px(780), max_h), min(nat_h, max_h))
            x, y = wx + (ww - w) // 2, wy + (wh - h) // 3
            m = re.match(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$", self.settings.window_geometry or "")
            if self.settings.remember_window and m:
                w, h = min(max_w, max(int(m[1]), min(px(640), max_w))), min(max_h, max(int(m[2]), min(px(400), max_h)))
                x, y = int(m[3]), int(m[4])
            mw, mh = self.chrome_minimums()
            scaling.clamp_window(root, width=w, height=h, x=x, y=y, grow=True, min_width=mw, min_height=mh)
            if self.settings.remember_window and self.settings.window_zoomed:
                try:
                    root.state("zoomed")
                except tk.TclError:
                    pass
        else:
            ratio = (self.factor / old_factor) if old_factor else 1.0
            w = min(max_w, int(round(root.winfo_width() * ratio)))
            h = min(max_h, int(round(root.winfo_height() * ratio)))
            mw, mh = self.chrome_minimums()
            scaling.clamp_window(root, width=w, height=h, grow=True, min_width=mw, min_height=mh)
        self._layout_actions()
        self._layout_shell()

    def _build_footer_links(self, parent):
        bar = self._links_bar = tk.Frame(parent, bg=T.VOID)
        inner = tk.Frame(bar, bg=T.VOID)
        inner.pack(fill="x", padx=px(22), pady=(0, px(8)))
        bar = inner
        tk.Label(bar, text=f"{APP_NAME} v{APP_VERSION}  ·  MIT", bg=T.VOID, fg=T.TEXT_MUTED, font=self.f_small).pack(side="left")
        sep = lambda: tk.Label(bar, text="·", bg=T.VOID, fg=T.TEXT_MUTED, font=self.f_small).pack(side="left", padx=px(6))
        sep()
        Link(bar, "GitHub", URL_GITHUB, self.f_small).pack(side="left")
        sep()
        Link(bar, "overseer.ae", URL_OVERSEER, self.f_small).pack(side="left")
        sep()
        Link(bar, "Check for updates", "", self.f_small, command=self.check_updates_manual).pack(side="left")
        self.update_lbl = Link(bar, "", "", self.f_small, command=self._open_release_page)
        self.update_lbl.config(fg=T.GOLD)
        self.update_lbl.pack(side="right")

    def _build_sources(self, parent):
        p = Panel(parent, "Source masters  ·  read-only", self.f_head)
        p.pack(fill="both", expand=True)
        self.count_lbl = self.label(p.head, "", font=self.f_small)
        self.count_lbl.pack(side="right")
        bar = tk.Frame(p.body, bg=T.VOID_PANEL)
        bar.pack(fill="x", pady=(0, px(8)))
        FlatButton(bar, "+ Add files", self.add_files, font=self.f_btn).pack(side="left")
        FlatButton(bar, "+ Add folder", self.add_folder, font=self.f_btn).pack(side="left", padx=px(8))
        FlatButton(bar, "Remove", self.remove_selected, kind="ghost", font=self.f_small).pack(side="left")
        FlatButton(bar, "Clear", self.clear_tracks, kind="ghost", font=self.f_small).pack(side="left", padx=px(4))
        FlatButton(bar, "▼", lambda: self.move(1), kind="ghost", font=self.f_small, padx=10).pack(side="right")
        FlatButton(bar, "▲", lambda: self.move(-1), kind="ghost", font=self.f_small, padx=10).pack(side="right", padx=px(4))
        wrap = tk.Frame(p.body, bg=T.VOID_RAISED, highlightthickness=hair(), highlightbackground=T.VOID_LINE)
        wrap.pack(fill="both", expand=True)
        cols = ("no", "title", "file", "len", "fmt")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="extended", height=4)
        for c, text, w, anchor, stretch in [("no", "#", 40, "center", False), ("title", "Title", 210, "w", True),
                                             ("file", "Source file", 190, "w", True), ("len", "Length", 62, "e", False),
                                             ("fmt", "Format", 104, "e", False)]:
            self.tree.heading(c, text=text, anchor=anchor)
            self.tree.column(c, width=int(px(w) * max(1.0, self.settings.font_size / 9)), anchor=anchor, stretch=stretch)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.load_track_editor())
        self.tree.tag_configure("odd", background=T.ROW_ALT)
        self.empty_hint = tk.Label(wrap, text="Add WAV / FLAC / AIFF masters.  Originals are only read, never changed.",
                                   bg=T.VOID_RAISED, fg=T.TEXT_MUTED, font=self.f_small)

    def _build_track(self, parent):
        p = Panel(parent, "Track details", self.f_head)
        p.pack(fill="x", pady=(px(12), 0))
        b = p.body
        b.columnconfigure(1, weight=1)
        self.label(b, "Source").grid(row=0, column=0, sticky="w", pady=px(3))
        tk.Label(b, textvariable=self.t_src, bg=T.VOID_PANEL, fg=T.ICE, font=self.f_small, anchor="w").grid(
            row=0, column=1, columnspan=4, sticky="ew", padx=(px(10), 0))
        self.label(b, "Title").grid(row=1, column=0, sticky="w", pady=px(4))
        self.e_title = self.entry(b, self.t_title)
        self.e_title.grid(row=1, column=1, sticky="ew", padx=(px(10), px(14)), ipady=px(4))
        self.label(b, "Track #").grid(row=1, column=2, sticky="w")
        self.e_no = ttk.Spinbox(b, from_=0, to=999, textvariable=self.t_no, width=5, font=self.f_body)
        self.e_no.grid(row=1, column=3, sticky="w", padx=(px(8), px(14)))
        self.lyrics_btn = FlatButton(b, "Lyrics…", self.edit_lyrics, font=self.f_small)
        self.lyrics_btn.grid(row=1, column=4, sticky="e")

    def _build_log(self, parent):
        p = Panel(parent, "Status log", self.f_head)
        p.pack(fill="x", pady=(px(12), 0))
        self.log = tk.Text(p.body, height=5, bg=T.VOID, fg=T.TEXT_MUTED, font=self.f_mono, relief="flat",
                           highlightthickness=hair(), highlightbackground=T.VOID_LINE, wrap="word", state="disabled",
                           padx=px(8), pady=px(6))
        self.log.pack(fill="x")
        for tag, color in (("ok", T.TEAL), ("warn", T.AMBER), ("err", T.ERROR), ("gold", T.GOLD), ("info", T.ICE)):
            self.log.tag_configure(tag, foreground=color)
        self.log.configure(state="normal")
        for text, tag in self.log_buffer:
            self.log.insert("end", text + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")

    def _build_album(self, parent):
        p = Panel(parent, "Album  ·  applies to every track", self.f_head)
        p.pack(fill="x")
        b = p.body
        fields = tk.Frame(b, bg=T.VOID_PANEL)
        fields.pack(side="left", fill="both", expand=True)
        fields.columnconfigure(1, weight=1)
        for i, (key, label) in enumerate([("artist", "Artist"), ("album", "Album"), ("album_artist", "Album artist"),
                                          ("year", "Year"), ("genre", "Genre"), ("comment", "Comment")]):
            self.label(fields, label).grid(row=i, column=0, sticky="w", pady=px(2))
            self.entry(fields, self.album_vars[key]).grid(row=i, column=1, sticky="ew", padx=(px(10), px(14)), ipady=px(2))
        cov = tk.Frame(b, bg=T.VOID_PANEL)
        cov.pack(side="right", fill="y")
        size = px(124)
        self.cover_canvas = tk.Canvas(cov, width=size, height=size, bg=T.VOID_RAISED, highlightthickness=hair(),
                                      highlightbackground=T.VOID_LINE)
        self.cover_canvas.pack()
        btns = tk.Frame(cov, bg=T.VOID_PANEL)
        btns.pack(fill="x", pady=(px(6), 0))
        FlatButton(btns, "Cover art…", self.choose_cover, font=self.f_small, padx=10).pack(side="left")
        FlatButton(btns, "Clear", self.clear_cover, kind="ghost", font=self.f_small, padx=8).pack(side="right")
        self.cover_info = self.label(cov, "PNG or JPEG", font=self.f_small)
        self.cover_info.pack(pady=(px(4), 0))
        ttk.Combobox(cov, textvariable=self.cover_size, values=list(COVER_SIZES), state="readonly", width=18,
                     font=self.f_small).pack(pady=(px(4), 0))

    def _build_formats(self, parent):
        p = Panel(parent, "Formats  ·  pick any, single or batch", self.f_head)
        p.pack(fill="x", pady=(px(12), 0))
        b = p.body
        for r, (fam, presets) in enumerate(FAMILY_PRESETS.items()):
            self.label(b, fam, muted=False, font=self.f_btn).grid(row=r, column=0, sticky="w")
            chips = tk.Frame(b, bg=T.VOID_PANEL)
            chips.grid(row=r, column=1, sticky="w", padx=(px(14), 0), pady=px(3))
            for pr in presets:
                Chip(chips, pr.label.replace(" kbps", "k"), self.preset_vars[pr.key], font=self.f_small,
                     on_change=self._update_summary).pack(side="left", padx=(0, px(6)))
            if fam == "Opus":
                ttk.Combobox(chips, textvariable=self.opus_ext, values=[".opus", ".ogg"], state="readonly", width=6,
                             font=self.f_small).pack(side="left", padx=(px(6), 0))
        b.columnconfigure(1, weight=1)
        self.label(b, "AAC-LC + faststart  ·  LAME with ID3v2.3  ·  libopus VBR  ·  FLAC level 8", font=self.f_small).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(px(6), 0))
        row = tk.Frame(b, bg=T.VOID_PANEL)
        row.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(px(6), 0))
        ttk.Checkbutton(row, text="Subfolders for one format too", variable=self.force_sub,
                        style="Void.TCheckbutton", command=self._update_summary).pack(side="left")
        ttk.Combobox(row, textvariable=self.name_pattern, values=list(NAME_PATTERNS.values()), state="readonly",
                     width=15, font=self.f_small).pack(side="right")
        self.label(row, "Filenames").pack(side="right", padx=(0, px(8)))

    def _build_output(self, parent):
        p = Panel(parent, "Output folder  ·  originals are never overwritten", self.f_head)
        p.pack(fill="x", pady=(px(12), 0))
        row = tk.Frame(p.body, bg=T.VOID_PANEL)
        row.pack(fill="x")
        self.entry(row, self.out_var).pack(side="left", fill="x", expand=True, ipady=px(4))
        FlatButton(row, "Browse…", self.choose_output, font=self.f_small).pack(side="left", padx=(px(8), 0))
        self.summary = self.label(p.body, "", font=self.f_small, anchor="w", justify="left")
        self.summary.pack(fill="x", pady=(px(6), 0))

    def _build_actions(self, parent):
        """Full-width footer: status + progress on the left, actions on the right.

        When the buttons no longer fit beside the progress bar (large font on a small
        work area) they wrap onto their own row so CONVERT stays visible.
        """
        bar = self._actions_bar = tk.Frame(parent, bg=T.VOID)
        tk.Frame(bar, bg=T.VOID_LINE, height=hair()).pack(fill="x", padx=px(22))
        inner = tk.Frame(bar, bg=T.VOID)
        inner.pack(fill="x", padx=px(22), pady=(px(10), px(6)))
        btns = tk.Frame(inner, bg=T.VOID)
        self.open_btn = FlatButton(btns, "Open output folder", self.open_output, font=self.f_btn, pady=10)
        self.cancel_btn = FlatButton(btns, "Cancel", self.cancel, kind="ghost", font=self.f_btn, pady=10)
        self.convert_btn = FlatButton(btns, "CONVERT", self.start, kind="primary", font=self.f_cta, padx=34, pady=10)
        prog = tk.Frame(inner, bg=T.VOID)
        top = tk.Frame(prog, bg=T.VOID)
        top.pack(fill="x")
        tk.Label(top, textvariable=self.status_var, bg=T.VOID, fg=T.TEXT_MUTED, font=self.f_small).pack(side="left")
        tk.Label(top, textvariable=self.pct_var, bg=T.VOID, fg=T.CYAN, font=self.f_head).pack(side="right")
        self.progress = ttk.Progressbar(prog, style="Void.Horizontal.TProgressbar", maximum=1000)
        self.progress.pack(fill="x", pady=(px(6), 0))
        self._actions_inner, self._actions_btns, self._actions_prog = inner, btns, prog
        self._actions_mode = None
        self._layout_actions()
        inner.bind("<Configure>", lambda e: self._layout_actions())

    def _layout_actions(self):
        """Keep CONVERT on screen: one row when there is room, otherwise wrap the buttons."""
        inner = getattr(self, "_actions_inner", None)
        if not inner:
            return
        btns, prog = self._actions_btns, self._actions_prog
        buttons = (self.open_btn, self.cancel_btn, self.convert_btn)
        inner.update_idletasks()
        avail = inner.winfo_width() if inner.winfo_width() > 1 else max(1, self.root.winfo_width() - px(44))
        btn_need = sum(b.winfo_reqwidth() for b in buttons) + px(16)
        prog_need = prog.winfo_reqwidth()
        if btn_need + prog_need + px(24) <= avail:
            mode = "row"
        elif btn_need <= avail:
            mode = "split"
        else:
            mode = "stack"
        # Re-run when the available width changes, or a button was unmapped after a clamp.
        key = (mode, avail)
        try:
            mapped = all(b.winfo_ismapped() or not b.winfo_exists() for b in buttons)
        except Exception:
            mapped = False
        if key == self._actions_mode and mapped:
            return
        self._actions_mode = key
        for b in buttons:
            b.pack_forget()
        btns.pack_forget()
        prog.pack_forget()
        if mode == "row":
            self.open_btn.pack(side="left")
            self.cancel_btn.pack(side="left", padx=px(8))
            self.convert_btn.pack(side="left")
            btns.pack(side="right")
            prog.pack(side="left", fill="x", expand=True, padx=(0, px(24)))
        elif mode == "split":
            self.open_btn.pack(side="left")
            self.cancel_btn.pack(side="left", padx=px(8))
            self.convert_btn.pack(side="left")
            prog.pack(side="top", fill="x")
            btns.pack(side="bottom", anchor="e", pady=(px(6), 0))
        else:
            # Widest first at the bottom: CONVERT stays the last, fully visible button.
            prog.pack(side="top", fill="x")
            btns.pack(side="bottom", anchor="e", fill="x", pady=(px(6), 0))
            self.convert_btn.pack(side="bottom", anchor="e")
            self.cancel_btn.pack(side="bottom", anchor="e", pady=(px(4), px(4)))
            self.open_btn.pack(side="bottom", anchor="e")

    def _actions_reserved_height(self) -> int:
        """Minimum height of the pinned CONVERT/action band (divider + at least one button row)."""
        btn_h = px(36)
        try:
            btn_h = max(btn_h, self.convert_btn.winfo_reqheight())
        except Exception:
            pass
        try:
            self._actions_bar.update_idletasks()
            bar_h = self._actions_bar.winfo_reqheight()
        except Exception:
            bar_h = 0
        return max(btn_h + px(28), bar_h, px(48))

    def _on_shell_configure(self, event):
        if event.widget is not getattr(self, "_chrome", None):
            return
        self._layout_actions()
        self._layout_shell()

    def _layout_shell(self):
        """Place header, scrolling body, pinned actions and links. CONVERT keeps a reserved height."""
        parent = getattr(self, "_chrome", None)
        actions = getattr(self, "_actions_bar", None)
        if parent is None or actions is None or getattr(self, "_body_bar", None) is None:
            return
        self._update_shell_request()
        parent.update_idletasks()
        W, H = max(1, parent.winfo_width()), max(1, parent.winfo_height())
        if W <= 1 or H <= 1:
            return
        hh = max(1, self._head_bar.winfo_reqheight())
        lh = max(1, self._links_bar.winfo_reqheight())
        ah = self._actions_reserved_height()
        if hh + ah + lh <= H:
            body_h = H - hh - ah - lh
        else:
            # Desktop smaller than chrome: drop the body first, then links, then header.
            # The CONVERT band keeps its reserved height unless the window is shorter than that.
            ah = min(ah, H)
            leftover = max(0, H - ah)
            hh = min(hh, leftover)
            lh = min(lh, max(0, leftover - hh))
            body_h = max(0, H - hh - ah - lh)
        y_body = hh
        y_act = hh + body_h
        y_links = hh + body_h + ah
        key = (W, H, hh, body_h, ah, lh)
        if key == self._shell_key:
            return
        self._shell_key = key
        self._head_bar.place(x=0, y=0, width=W, height=hh)
        self._body_bar.place(x=0, y=y_body, width=W, height=body_h)
        self._actions_bar.place(x=0, y=y_act, width=W, height=ah)
        self._links_bar.place(x=0, y=y_links, width=W, height=lh)
        self._update_shell_request()

    def natural_size(self):
        """Unclamped content size of the four chrome bands (header, body, actions, links)."""
        self._update_shell_request()
        parent = getattr(self, "_chrome", None)
        if parent is None:
            return 1, 1
        try:
            w, h = int(parent.cget("width") or 0), int(parent.cget("height") or 0)
        except Exception:
            w = h = 0
        if w <= 1:
            w = max(1, parent.winfo_reqwidth())
        if h <= 1:
            h = max(1, parent.winfo_reqheight())
        return w, h

    def _update_shell_request(self):
        """Keep a meaningful requested size so first placement and tests can see the natural chrome."""
        parent = getattr(self, "_chrome", None)
        if parent is None or getattr(self, "_body_bar", None) is None:
            return 1, 1
        try:
            parent.update_idletasks()
            nat_w = max(
                self._head_bar.winfo_reqwidth(),
                self._body_bar.winfo_reqwidth(),
                self._actions_bar.winfo_reqwidth(),
                self._links_bar.winfo_reqwidth(),
                1,
            )
            body_nat = self._body_bar.winfo_reqheight()
            try:
                body_nat = max(body_nat, self._body_bar.body.winfo_reqheight())
            except Exception:
                pass
            nat_h = (self._head_bar.winfo_reqheight()
                     + body_nat
                     + self._actions_reserved_height()
                     + self._links_bar.winfo_reqheight())
            parent.configure(width=nat_w, height=nat_h)
            return nat_w, nat_h
        except Exception:
            return 1, 1

    # ------------------------------------------------------------------ settings, about, updates
    def open_settings(self):
        if getattr(self, "_settings_win", None) is not None:
            try:
                if self._settings_win.win.winfo_exists():
                    self._settings_win.win.lift()
                    return
            except tk.TclError:
                pass
        self._settings_win = SettingsDialog(self)
        return self._settings_win

    def open_about(self):
        return AboutDialog(self)

    def apply_settings(self, new: Settings):
        """Validate, persist, then re-skin: new theme, fonts, scale. The UI is rebuilt; nothing typed is lost."""
        old_factor = self.factor
        self.settings = new
        new.save()
        new.apply_theme()
        self.factor = scaling.resolve(self.root, new.ui_scale)
        scaling.apply_to_tk(self.root, self.factor)
        self._fonts()
        self._styles()
        self.root.configure(bg=T.VOID)
        self._build_shell()
        self._place_window(first=False, old_factor=old_factor)
        style_titlebar(self.root, T.is_dark(T.VOID))

    def check_updates_manual(self):
        self.check_updates(manual=True)

    def check_updates(self, manual: bool):
        if self._checking:
            return
        self._checking = True
        if manual:
            self.status_var.set("Checking GitHub for a newer version…")

        def work():
            self.events.put(("update_result", {"result": updates.check_latest(), "manual": manual}))
        threading.Thread(target=work, daemon=True).start()

    def _open_release_page(self):
        if self.update_result and self.update_result.update_available:
            webbrowser.open(self.update_result.url)

    def _paint_update_label(self):
        r = self.update_result
        text = f"Update available: {r.latest.lstrip('vV')}  ·  open release page" if r and r.update_available else ""
        try:
            self.update_lbl.config(text=text)
        except (tk.TclError, AttributeError):
            pass

    def _on_update_result(self, res: updates.UpdateResult, manual: bool):
        self._checking = False
        self.update_result = res
        self._paint_update_label()
        if self.status_var.get().startswith("Checking GitHub"):
            self.status_var.set("Ready")
        self.log_line(res.message, "gold" if res.update_available else ("warn" if res.status == updates.ERROR else "info"))
        if not manual:
            return
        parent = self.root.grab_current() or self.root
        if res.update_available:
            if messagebox.askyesno("Update available", f"{res.message}\n\nOpen the release page in your browser?", parent=parent):
                webbrowser.open(res.url)
        elif res.status == updates.ERROR:
            messagebox.showwarning("Check for updates", res.message, parent=parent)
        else:
            messagebox.showinfo("Check for updates", res.message, parent=parent)

    def on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Conversion running", "A conversion is still running. Cancel it and quit?"):
                return
            self.cancel()
        if self.settings.remember_window:
            try:
                zoomed = self.root.state() == "zoomed"
                s = self.settings
                s.window_zoomed = zoomed
                if not zoomed:
                    s.window_geometry = self.root.geometry()
                s.save()
            except tk.TclError:
                pass
        self.stop_timers()
        self.root.destroy()

    # ------------------------------------------------------------------ ffmpeg
    def refresh_ffmpeg(self, log=True):
        self.ffmpeg = locate()
        self._paint_ffmpeg(log)

    def _paint_ffmpeg(self, log=False):
        if self.ffmpeg.ok:
            self.pill.show(f"ffmpeg ready · {self.ffmpeg.source}", True)
            self.locate_btn.set_kind("ghost")
            self.locate_btn.config(text="Change ffmpeg…")
        else:
            self.pill.show("ffmpeg missing", False)
            self.locate_btn.set_kind("warn")
            self.locate_btn.config(text="Locate ffmpeg.exe")
            if log:
                self.log_line(MISSING_HELP.replace("\n\n", " "), "warn")

    def locate_ffmpeg(self):
        ft = [("ffmpeg", "ffmpeg.exe"), ("All files", "*.*")] if os.name == "nt" else [("All files", "*")]
        path = filedialog.askopenfilename(title="Locate ffmpeg", filetypes=ft)
        if not path:
            if not self.ffmpeg.ok:
                messagebox.showinfo("ffmpeg", MISSING_HELP)
            return
        try:
            remember(path)
        except ValueError as exc:
            messagebox.showerror("ffmpeg", str(exc))
            return
        self.refresh_ffmpeg()
        self.log_line(f"ffmpeg set: {self.ffmpeg.path}", "ok")

    # ------------------------------------------------------------------ tracks
    def add_paths(self, paths):
        known = {os.path.normcase(os.path.abspath(t.source)) for t in self.tracks}
        added = 0
        for p in paths:
            if os.path.normcase(os.path.abspath(p)) in known:
                continue
            t = probe_source(p)
            t.track_no = len(self.tracks) + 1
            self.tracks.append(t)
            added += 1
        if added:
            self.log_line(f"Added {added} master(s), read-only.", "info")
        self.refresh_tree()

    def add_files(self):
        exts = " ".join(f"*{e}" for e in AUDIO_INPUT_EXTS)
        paths = filedialog.askopenfilenames(title="Add masters (read-only)", filetypes=[("Audio masters", exts), ("All files", "*.*")])
        if paths:
            self.add_paths(paths)

    def add_folder(self):
        folder = filedialog.askdirectory(title="Scan a folder for masters (read-only)")
        if folder:
            found = scan_folder(folder)
            if not found:
                self.log_line(f"No WAV / FLAC / AIFF files in {folder}", "warn")
            self.add_paths(found)

    def selected_indices(self):
        return sorted(self.tree.index(i) for i in self.tree.selection())

    def remove_selected(self):
        for i in reversed(self.selected_indices()):
            del self.tracks[i]
        self.renumber()

    def clear_tracks(self):
        self.tracks.clear()
        self.refresh_tree()

    def move(self, delta):
        sel = self.selected_indices()
        if len(sel) != 1:
            return
        i, j = sel[0], sel[0] + delta
        if 0 <= j < len(self.tracks):
            self.tracks[i], self.tracks[j] = self.tracks[j], self.tracks[i]
            self.renumber(select=j)

    def renumber(self, select=None):
        for n, t in enumerate(self.tracks, 1):
            t.track_no = n
        self.refresh_tree(select)

    def refresh_tree(self, select=None):
        if not self._ui_ready:
            return
        if select is None:
            select = getattr(self, "_keep_selection", None)
        self.tree.delete(*self.tree.get_children())
        for n, t in enumerate(self.tracks):
            fmt = f"{t.sample_rate / 1000:g}k · {t.bits}-bit" if t.sample_rate else "?"
            if t.channels == 1:
                fmt += " · mono"
            self.tree.insert("", "end", iid=str(n), values=(t.track_no or "", t.title, t.filename, fmt_duration(t.duration), fmt),
                             tags=("odd",) if n % 2 else ())
        if self.tracks:
            self.empty_hint.place_forget()
            total = sum(t.duration for t in self.tracks)
            self.count_lbl.config(text=f"{len(self.tracks)} track(s) · {fmt_duration(total)}")
        else:
            self.empty_hint.place(relx=0.5, rely=0.5, anchor="center")
            self.count_lbl.config(text="")
        if select is not None and self.tracks and 0 <= select < len(self.tracks):
            self.tree.selection_set(str(select))
        self.load_track_editor()
        self._update_summary()

    def current_track(self):
        sel = self.selected_indices()
        return (sel[0], self.tracks[sel[0]]) if len(sel) == 1 else (None, None)

    def load_track_editor(self):
        i, t = self.current_track()
        self._keep_selection = i
        self._loading_track = True
        if t is None:
            self.t_src.set("Select one track to edit its title, number and lyrics")
            self.t_title.set("")
            self.t_no.set("")
        else:
            rate = f"{t.sample_rate / 1000:g} kHz / {t.bits}-bit / {t.channels} ch" if t.sample_rate else ""
            self.t_src.set(f"{t.filename}   ·   {fmt_duration(t.duration)}   ·   {rate}")
            self.t_title.set(t.title)
            self.t_no.set(str(t.track_no))
        self._loading_track = False
        self._paint_lyrics_btn(t)

    def _paint_lyrics_btn(self, t):
        lines = len([l for l in (t.lyrics if t else "").splitlines() if l.strip()])
        self.lyrics_btn.config(text=f"Lyrics · {lines} lines" if lines else "Lyrics…")

    def apply_track_edits(self):
        if self._loading_track or not self._ui_ready:
            return
        i, t = self.current_track()
        if t is None:
            return
        t.title = self.t_title.get()
        try:
            t.track_no = max(0, int(self.t_no.get() or 0))
        except ValueError:
            return
        self.tree.item(str(i), values=(t.track_no or "", t.title, *self.tree.item(str(i), "values")[2:]))

    def edit_lyrics(self):
        i, t = self.current_track()
        if t is None:
            messagebox.showinfo("Lyrics", "Select one track first.")
            return
        dlg = tk.Toplevel(self.root, bg=T.VOID_PANEL)
        dlg.title(f"Lyrics · {t.title}")
        dlg.transient(self.root)
        dlg.geometry(f"{px(560)}x{px(520)}")
        style_titlebar(dlg, T.is_dark(T.VOID))
        tk.Label(dlg, text=f"LYRICS  ·  {t.title}", bg=T.VOID_PANEL, fg=T.GOLD, font=self.f_head).pack(anchor="w", padx=px(16), pady=(px(14), px(6)))
        txt = tk.Text(dlg, bg=T.VOID_RAISED, fg=T.TEXT, insertbackground=T.CYAN, font=self.f_body, relief="flat",
                      highlightthickness=hair(), highlightbackground=T.VOID_LINE, highlightcolor=T.TEAL, wrap="word",
                      padx=px(10), pady=px(8), undo=True)
        txt.pack(fill="both", expand=True, padx=px(16))
        txt.insert("1.0", t.lyrics)
        row = tk.Frame(dlg, bg=T.VOID_PANEL)
        row.pack(fill="x", padx=px(16), pady=px(12))

        def save():
            t.lyrics = txt.get("1.0", "end-1c").strip("\n")
            self._paint_lyrics_btn(t)
            dlg.destroy()
        FlatButton(row, "Save lyrics", save, kind="primary", font=self.f_btn).pack(side="right")
        FlatButton(row, "Cancel", dlg.destroy, kind="ghost", font=self.f_btn).pack(side="right", padx=px(8))
        FlatButton(row, "Clear", lambda: txt.delete("1.0", "end"), kind="ghost", font=self.f_small).pack(side="left")
        dlg.grab_set()
        txt.focus_set()

    # ------------------------------------------------------------------ cover
    def _paint_cover(self):
        c = self.cover_canvas
        c.delete("all")
        s = int(c["width"])
        if self._cover_pil is not None:
            from PIL import Image, ImageTk
            thumb = self._cover_pil.copy()                 # re-made at the current scale, so it stays sharp after a rescale
            thumb.thumbnail((s - px(4), s - px(4)), Image.LANCZOS)
            self.cover_img = ImageTk.PhotoImage(thumb)
            c.create_image(s // 2, s // 2, image=self.cover_img)
            self.cover_info.config(text=self.cover_info_text, fg=T.ICE)
        else:
            m = px(8)
            c.create_rectangle(m, m, s - m, s - m, outline=T.VOID_LINE, dash=(4, 4))
            c.create_text(s // 2, s // 2, text="No cover art", fill=T.TEXT_MUTED, font=self.f_small)
            self.cover_info.config(text="PNG or JPEG", fg=T.TEXT_MUTED)

    def set_cover(self, path):
        from PIL import Image
        try:
            img = Image.open(path)
            img.load()
            if (img.format or "").upper() not in ("PNG", "JPEG"):
                raise ValueError("Cover art must be PNG or JPEG")
        except Exception as exc:
            messagebox.showerror("Cover art", str(exc))
            return
        self.cover_path = path
        self._cover_pil = img.convert("RGB")
        self._cover_pil.thumbnail((900, 900), Image.LANCZOS)
        kb = os.path.getsize(path) / 1024
        size = f"{kb / 1024:.1f} MB" if kb > 1024 else f"{kb:.0f} KB"
        self.cover_info_text = f"{img.format} · {img.size[0]}×{img.size[1]} · {size}"
        self._paint_cover()

    def choose_cover(self):
        path = filedialog.askopenfilename(title="Cover art (PNG or JPEG)", filetypes=[("Images", "*.png *.jpg *.jpeg")])
        if path:
            self.set_cover(path)

    def clear_cover(self):
        self.cover_path = ""
        self.cover_img = None
        self._cover_pil = None
        self.cover_info_text = ""
        self._paint_cover()

    # ------------------------------------------------------------------ output / summary
    def choose_output(self):
        d = filedialog.askdirectory(title="Output folder (new files only)")
        if d:
            self.out_var.set(d)

    def selected_specs(self) -> list[OutputSpec]:
        specs = []
        for key, var in self.preset_vars.items():
            if var.get():
                specs.append(OutputSpec(key, self.opus_ext.get() if key.startswith("opus") else ""))
        return specs

    def _update_summary(self):
        if not self._ui_ready:
            return
        specs = self.selected_specs()
        fams = sorted({s.preset.family for s in specs}, key=["M4A", "MP3", "Opus", "FLAC"].index)
        n = len(self.tracks) * len(specs)
        if not specs:
            self.summary.config(text="Pick at least one format.", fg=T.AMBER)
            return
        layout = "subfolders " + " · ".join(f"{f}/" for f in fams) if (len(fams) > 1 or self.force_sub.get()) else "files go straight into the folder"
        self.summary.config(text=f"{len(specs)} preset(s) × {len(self.tracks)} track(s) = {n} file(s)  ·  {layout}", fg=T.TEXT_MUTED)

    # ------------------------------------------------------------------ run
    def album_meta(self) -> AlbumMeta:
        v = {k: var.get().strip() for k, var in self.album_vars.items()}
        return AlbumMeta(cover_path=self.cover_path, cover_max_px=COVER_SIZES[self.cover_size.get()], **v)

    @property
    def running(self) -> bool:
        return bool(self.worker and self.worker.is_alive())

    def start(self):
        if self.running:
            return
        if not self.ffmpeg.ok:
            messagebox.showwarning("ffmpeg missing", MISSING_HELP)
            return
        if not self.tracks:
            messagebox.showinfo("Nothing to convert", "Add at least one master first.")
            return
        specs = self.selected_specs()
        out = self.out_var.get().strip()
        if not specs:
            messagebox.showinfo("No format", "Pick at least one output format.")
            return
        if not out:
            messagebox.showinfo("Output folder", "Choose an output folder first.")
            return
        low = os.path.normcase(os.path.abspath(out)).lower()
        if any(h in low for h in PROTECTED_HINTS) or low.replace("/", "\\").startswith("c:\\tektribe"):
            if not messagebox.askyesno("Protected location",
                                       "The output folder is inside C:\\TekTribe or Proton Drive.\n\n"
                                       "Nothing existing will be overwritten, but new files will be added there. Continue?"):
                return
        pattern = next(k for k, v in NAME_PATTERNS.items() if v == self.name_pattern.get())
        opts = ConvertOptions(out_dir=out, specs=specs, subfolders=True if self.force_sub.get() else None, name_pattern=pattern)
        tracks = [Track(**vars(t)) for t in self.tracks]  # snapshot so edits mid-run don't race
        try:
            os.makedirs(out, exist_ok=True)
            self.converter = Converter(self.ffmpeg.path, self.album_meta(), tracks, opts,
                                       on_event=lambda kind, **kw: self.events.put((kind, kw)))
            self.converter.plan()  # validate safety + names before starting
        except (SafetyError, ValueError, OSError) as exc:
            messagebox.showerror("Cannot start", str(exc))
            self.log_line(str(exc), "err")
            return
        config.update(last_output_dir=out)
        self.last_out = out
        self._set_progress(0, "")
        self.status_var.set("Converting…")
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()
        self._sync_buttons()

    def _work(self):
        try:
            self.converter.run()
        except Exception as exc:
            self.events.put(("fatal", {"error": str(exc)}))

    def cancel(self):
        if self.converter:
            self.converter.stop()
            self.status_var.set("Cancelling…")

    def open_output(self):
        if not self.last_out or not os.path.isdir(self.last_out):
            return
        if os.name == "nt":
            os.startfile(self.last_out)  # noqa: S606  (opens Explorer, local only)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", self.last_out])
        else:
            subprocess.Popen(["xdg-open", self.last_out])

    def _set_progress(self, value: float, pct_text: str):
        self.progress_value = value
        self.progress["value"] = value
        self.pct_var.set(pct_text)

    def _poll(self):
        try:
            while True:
                kind, kw = self.events.get_nowait()
                self._handle(kind, kw)
        except queue.Empty:
            pass
        self._poll_id = self.root.after(60, self._poll)

    def stop_timers(self):
        try:
            self.root.after_cancel(self._poll_id)
        except (tk.TclError, AttributeError, ValueError):
            pass

    def _handle(self, kind, kw):
        if kind == "start":
            self.total_jobs = kw["total"]
            self.log_line(f"Starting {kw['total']} conversion(s) → {self.last_out}", "gold")
        elif kind == "job_start":
            j = kw["job"]
            self.status_var.set(f"[{kw['index'] + 1}/{self.total_jobs}] {j.track.title} → {j.spec.preset.family} {j.spec.preset.label}")
        elif kind == "progress":
            self._set_progress(kw["overall"] * 1000, f"{kw['overall'] * 100:.0f}%")
        elif kind == "job_done":
            j = kw["job"]
            frac = (kw["index"] + 1) / self.total_jobs
            self._set_progress(frac * 1000, f"{frac * 100:.0f}%")
            size = os.path.getsize(j.final_path) / (1024 * 1024)
            self.log_line(f"✓ {os.path.relpath(j.final_path, self.last_out)}  ({size:.1f} MB, tagged)", "ok")
        elif kind == "job_error":
            self.log_line(f"✗ {kw['job'].track.filename} → {kw['job'].spec.preset.family}: {kw['error']}", "err")
        elif kind == "job_cancelled":
            self.log_line("Cancelled. Partial output was discarded.", "warn")
        elif kind == "finished":
            jobs = kw["jobs"]
            done = sum(j.status == "done" for j in jobs)
            errs = sum(j.status == "error" for j in jobs)
            msg = f"Finished: {done}/{len(jobs)} file(s)" + (f", {errs} error(s)" if errs else "") + (" · cancelled" if kw["cancelled"] else "")
            self.status_var.set(msg)
            self.log_line(msg, "warn" if errs or kw["cancelled"] else "gold")
            self._idle()
            if self.settings.open_output_when_done and done and not kw["cancelled"]:
                self.open_output()
        elif kind == "fatal":
            self.log_line(f"Stopped: {kw['error']}", "err")
            self.status_var.set("Stopped")
            self._idle()
        elif kind == "update_result":
            self._on_update_result(kw["result"], kw["manual"])

    def _sync_buttons(self):
        running = self.running
        self.convert_btn.set_enabled(not running)
        self.cancel_btn.set_enabled(running)
        self.open_btn.set_enabled(not running and bool(self.last_out and os.path.isdir(self.last_out)))

    def _idle(self):
        # "finished" is queued by the worker just before its thread exits, so don't trust is_alive() here
        self.convert_btn.set_enabled(True)
        self.cancel_btn.set_enabled(False)
        self.open_btn.set_enabled(bool(self.last_out and os.path.isdir(self.last_out)))

    def log_line(self, text, tag=None):
        self.log_buffer.append((text, tag))
        del self.log_buffer[:-LOG_LIMIT]
        if not self._ui_ready:
            return
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")


def main():
    scaling.make_dpi_aware()        # must happen before the first Tk() so Windows doesn't bitmap-scale us
    root = tk.Tk()
    App(root)
    root.mainloop()
