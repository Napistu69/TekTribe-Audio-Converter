"""Tk GUI for the TekTribe Audio Converter & Tagger."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, APP_VERSION, config
from . import theme as T
from .engine import NAME_PATTERNS, ConvertOptions, Converter, SafetyError
from .ffmpeg_locator import MISSING_HELP, FfmpegInfo, locate, remember
from .models import AUDIO_INPUT_EXTS, AlbumMeta, Track, fmt_duration, probe_source, scan_folder
from .presets import FAMILY_PRESETS, OutputSpec
from .widgets import Chip, FlatButton, Panel, StatusPill, draw_mark

COVER_SIZES = {"Original image": None, "Max 1400 px (JPEG)": 1400, "Max 1000 px (JPEG)": 1000, "Max 600 px (JPEG)": 600}
PROTECTED_HINTS = ("proton drive",)


def enable_windows_dpi_awareness() -> None:
    """Crisp text on HiDPI Windows. Must run before the Tk root exists."""
    if os.name != "nt":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _pick_font(root, names, fallback):
    fams = set(tkfont.families(root))
    return next((n for n in names if n in fams), fallback)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.tracks: list[Track] = []
        self.cover_path = ""
        self.cover_img = None
        self.ffmpeg: FfmpegInfo = FfmpegInfo(None, "missing")
        self.events: queue.Queue = queue.Queue()
        self.converter: Converter | None = None
        self.worker: threading.Thread | None = None
        self.last_out = ""
        self._loading_track = False

        dpi = root.winfo_fpixels("1i")
        self.scale = max(1.0, dpi / 96.0)
        self.px = lambda n: int(round(n * self.scale))
        self._fonts()
        self._styles()
        root.title(f"{APP_NAME}  ·  v{APP_VERSION}")
        root.configure(bg=T.VOID)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(self.px(1280), int(sw * 0.94)), min(self.px(780), int(sh * 0.88))
        root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        root.minsize(min(self.px(1040), w), min(self.px(640), h))
        self._icon()
        self._build()
        self.refresh_tree()
        self.refresh_ffmpeg()
        cfg = config.load()
        if cfg.get("last_output_dir"):
            self.out_var.set(cfg["last_output_dir"])
        self.root.after(60, self._poll)

    # ------------------------------------------------------------------ setup
    def _fonts(self):
        ui = _pick_font(self.root, ["Segoe UI Variable Text", "Segoe UI", "Inter", "Noto Sans", "DejaVu Sans"], "TkDefaultFont")
        mono = _pick_font(self.root, ["Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono"], "TkFixedFont")
        # 9 pt is the native Windows UI size; everything scales with DPI.
        self.f_body = tkfont.Font(family=ui, size=9)
        self.f_small = tkfont.Font(family=ui, size=8)
        self.f_head = tkfont.Font(family=ui, size=8, weight="bold")
        self.f_title = tkfont.Font(family=ui, size=15, weight="bold")
        self.f_btn = tkfont.Font(family=ui, size=9, weight="bold")
        self.f_cta = tkfont.Font(family=ui, size=11, weight="bold")
        self.f_mono = tkfont.Font(family=mono, size=8)

    def _styles(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", background=T.VOID_PANEL, foreground=T.TEXT, fieldbackground=T.VOID_RAISED,
                     bordercolor=T.VOID_LINE, lightcolor=T.VOID_LINE, darkcolor=T.VOID_LINE, troughcolor=T.VOID_RAISED,
                     focuscolor=T.TEAL, selectbackground=T.TEAL_DIM, selectforeground=T.ICE, font=self.f_body)
        st.configure("Treeview", background=T.VOID_RAISED, fieldbackground=T.VOID_RAISED, foreground=T.TEXT,
                     rowheight=self.px(28), borderwidth=0)
        st.map("Treeview", background=[("selected", T.TEAL_DIM)], foreground=[("selected", T.ICE)])
        st.configure("Treeview.Heading", background=T.VOID_PANEL, foreground=T.TEXT_MUTED, font=self.f_head,
                     relief="flat", borderwidth=0, padding=(self.px(6), self.px(6)))
        st.map("Treeview.Heading", background=[("active", T.VOID_HOVER)])
        st.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        st.configure("Void.Horizontal.TProgressbar", troughcolor=T.VOID_RAISED, background=T.TEAL,
                     lightcolor=T.CYAN, darkcolor=T.TEAL, bordercolor=T.VOID_LINE, thickness=self.px(8))
        st.configure("Vertical.TScrollbar", background=T.VOID_LINE, troughcolor=T.VOID_RAISED, arrowcolor=T.TEXT_MUTED,
                     bordercolor=T.VOID_RAISED, gripcount=0)
        st.map("Vertical.TScrollbar", background=[("active", T.TEAL_DIM)])
        st.configure("TCombobox", fieldbackground=T.VOID_RAISED, background=T.VOID_RAISED, foreground=T.TEXT,
                     arrowcolor=T.CYAN, bordercolor=T.VOID_LINE, padding=self.px(4))
        st.map("TCombobox", fieldbackground=[("readonly", T.VOID_RAISED)], foreground=[("readonly", T.TEXT)],
               selectbackground=[("readonly", T.VOID_RAISED)], selectforeground=[("readonly", T.TEXT)],
               bordercolor=[("focus", T.TEAL)])
        st.configure("TSpinbox", fieldbackground=T.VOID_RAISED, background=T.VOID_RAISED, foreground=T.TEXT,
                     arrowcolor=T.CYAN, bordercolor=T.VOID_LINE, padding=self.px(4))
        st.configure("Void.TCheckbutton", background=T.VOID_PANEL, foreground=T.TEXT_MUTED, indicatorbackground=T.VOID_RAISED,
                     indicatorforeground=T.CYAN, font=self.f_small)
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
                        relief="flat", highlightthickness=1, highlightbackground=T.VOID_LINE, highlightcolor=T.TEAL,
                        font=self.f_body, disabledbackground=T.VOID_PANEL, readonlybackground=T.VOID_PANEL, **kw)

    def label(self, parent, text, muted=True, font=None, **kw):
        return tk.Label(parent, text=text, bg=kw.pop("bg", T.VOID_PANEL), fg=T.TEXT_MUTED if muted else T.TEXT,
                        font=font or self.f_small, **kw)

    # ------------------------------------------------------------------ layout
    def _build(self):
        px = self.px
        # Header
        head = tk.Frame(self.root, bg=T.VOID)
        head.pack(fill="x", padx=px(22), pady=(px(12), px(8)))
        mark = tk.Canvas(head, width=px(40), height=px(40), bg=T.VOID, highlightthickness=0)
        draw_mark(mark, px(40))
        mark.pack(side="left", padx=(0, px(12)))
        titles = tk.Frame(head, bg=T.VOID)
        titles.pack(side="left")
        row = tk.Frame(titles, bg=T.VOID)
        row.pack(anchor="w")
        tk.Label(row, text="TekTribe", bg=T.VOID, fg=T.GOLD, font=self.f_title).pack(side="left")
        tk.Label(row, text="  Audio Converter & Tagger", bg=T.VOID, fg=T.TEXT, font=self.f_title).pack(side="left")
        tk.Label(titles, text="WAV masters  →  M4A · MP3 · Opus · FLAC     100% local · no network · no telemetry · no DRM",
                 bg=T.VOID, fg=T.TEXT_MUTED, font=self.f_small).pack(anchor="w")
        right = tk.Frame(head, bg=T.VOID)
        right.pack(side="right")
        self.locate_btn = FlatButton(right, "Locate ffmpeg.exe", self.locate_ffmpeg, kind="ghost", font=self.f_small)
        self.locate_btn.pack(side="right", padx=(px(10), 0))
        self.pill = StatusPill(right, self.f_small, px)
        self.pill.pack(side="right")
        tk.Frame(self.root, bg=T.VOID_LINE, height=1).pack(fill="x", padx=px(22))

        self._build_actions(self.root)
        body = tk.Frame(self.root, bg=T.VOID)
        body.pack(fill="both", expand=True, padx=px(22), pady=(px(12), px(2)))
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

    def _build_sources(self, parent):
        px = self.px
        p = Panel(parent, "Source masters  ·  read-only", self.f_head, px)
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
        wrap = tk.Frame(p.body, bg=T.VOID_RAISED, highlightthickness=1, highlightbackground=T.VOID_LINE)
        wrap.pack(fill="both", expand=True)
        cols = ("no", "title", "file", "len", "fmt")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="extended", height=4)
        for c, text, w, anchor, stretch in [("no", "#", 40, "center", False), ("title", "Title", 210, "w", True),
                                             ("file", "Source file", 190, "w", True), ("len", "Length", 62, "e", False),
                                             ("fmt", "Format", 104, "e", False)]:
            self.tree.heading(c, text=text, anchor=anchor)
            self.tree.column(c, width=px(w), anchor=anchor, stretch=stretch)
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.load_track_editor())
        self.tree.tag_configure("odd", background="#0D2219")
        self.empty_hint = tk.Label(wrap, text="Add WAV / FLAC / AIFF masters.  Originals are only read, never changed.",
                                   bg=T.VOID_RAISED, fg=T.TEXT_MUTED, font=self.f_small)

    def _build_track(self, parent):
        px = self.px
        p = Panel(parent, "Track details", self.f_head, px)
        p.pack(fill="x", pady=(px(12), 0))
        b = p.body
        b.columnconfigure(1, weight=1)
        self.t_src = tk.StringVar(value="Select a track")
        self.t_title = tk.StringVar()
        self.t_no = tk.StringVar()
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
        self.t_title.trace_add("write", lambda *a: self.apply_track_edits())
        self.t_no.trace_add("write", lambda *a: self.apply_track_edits())

    def _build_log(self, parent):
        px = self.px
        p = Panel(parent, "Status log", self.f_head, px)
        p.pack(fill="x", pady=(px(12), 0))
        self.log = tk.Text(p.body, height=5, bg=T.VOID, fg=T.TEXT_MUTED, font=self.f_mono, relief="flat",
                           highlightthickness=1, highlightbackground=T.VOID_LINE, wrap="word", state="disabled",
                           padx=px(8), pady=px(6))
        self.log.pack(fill="x")
        for tag, color in (("ok", T.TEAL), ("warn", T.AMBER), ("err", T.ERROR), ("gold", T.GOLD), ("info", T.ICE)):
            self.log.tag_configure(tag, foreground=color)

    def _build_album(self, parent):
        px = self.px
        p = Panel(parent, "Album  ·  applies to every track", self.f_head, px)
        p.pack(fill="x")
        b = p.body
        fields = tk.Frame(b, bg=T.VOID_PANEL)
        fields.pack(side="left", fill="both", expand=True)
        fields.columnconfigure(1, weight=1)
        self.album_vars = {}
        for i, (key, label) in enumerate([("artist", "Artist"), ("album", "Album"), ("album_artist", "Album artist"),
                                          ("year", "Year"), ("genre", "Genre"), ("comment", "Comment")]):
            v = tk.StringVar()
            self.album_vars[key] = v
            self.label(fields, label).grid(row=i, column=0, sticky="w", pady=px(2))
            self.entry(fields, v).grid(row=i, column=1, sticky="ew", padx=(px(10), px(14)), ipady=px(2))
        cov = tk.Frame(b, bg=T.VOID_PANEL)
        cov.pack(side="right", fill="y")
        size = px(124)
        self.cover_canvas = tk.Canvas(cov, width=size, height=size, bg=T.VOID_RAISED, highlightthickness=1,
                                      highlightbackground=T.VOID_LINE)
        self.cover_canvas.pack()
        self._cover_placeholder()
        btns = tk.Frame(cov, bg=T.VOID_PANEL)
        btns.pack(fill="x", pady=(px(6), 0))
        FlatButton(btns, "Cover art…", self.choose_cover, font=self.f_small, padx=10).pack(side="left")
        FlatButton(btns, "Clear", self.clear_cover, kind="ghost", font=self.f_small, padx=8).pack(side="right")
        self.cover_info = self.label(cov, "PNG or JPEG", font=self.f_small)
        self.cover_info.pack(pady=(px(4), 0))
        self.cover_size = tk.StringVar(value="Original image")
        ttk.Combobox(cov, textvariable=self.cover_size, values=list(COVER_SIZES), state="readonly", width=18,
                     font=self.f_small).pack(pady=(px(4), 0))

    def _build_formats(self, parent):
        px = self.px
        p = Panel(parent, "Formats  ·  pick any, single or batch", self.f_head, px)
        p.pack(fill="x", pady=(px(12), 0))
        b = p.body
        self.preset_vars: dict[str, tk.BooleanVar] = {}
        defaults = {"m4a_256", "mp3_320", "opus_160", "flac_8"}
        for r, (fam, presets) in enumerate(FAMILY_PRESETS.items()):
            self.label(b, fam, muted=False, font=self.f_btn).grid(row=r, column=0, sticky="w")
            chips = tk.Frame(b, bg=T.VOID_PANEL)
            chips.grid(row=r, column=1, sticky="w", padx=(px(14), 0), pady=px(3))
            for pr in presets:
                v = tk.BooleanVar(value=pr.key in defaults)
                self.preset_vars[pr.key] = v
                Chip(chips, pr.label.replace(" kbps", "k"), v, font=self.f_small, on_change=self._update_summary).pack(
                    side="left", padx=(0, px(6)))
            if fam == "Opus":
                self.opus_ext = tk.StringVar(value=".opus")
                ttk.Combobox(chips, textvariable=self.opus_ext, values=[".opus", ".ogg"], state="readonly", width=6,
                             font=self.f_small).pack(side="left", padx=(px(6), 0))
        b.columnconfigure(1, weight=1)
        self.label(b, "AAC-LC + faststart  ·  LAME with ID3v2.3  ·  libopus VBR  ·  FLAC level 8", font=self.f_small).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(px(6), 0))
        row = tk.Frame(b, bg=T.VOID_PANEL)
        row.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(px(6), 0))
        self.force_sub = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="Subfolders for one format too", variable=self.force_sub,
                        style="Void.TCheckbutton", command=self._update_summary).pack(side="left")
        self.name_pattern = tk.StringVar(value=NAME_PATTERNS["nn_title"])
        ttk.Combobox(row, textvariable=self.name_pattern, values=list(NAME_PATTERNS.values()), state="readonly",
                     width=15, font=self.f_small).pack(side="right")
        self.label(row, "Filenames").pack(side="right", padx=(0, px(8)))

    def _build_output(self, parent):
        px = self.px
        p = Panel(parent, "Output folder  ·  originals are never overwritten", self.f_head, px)
        p.pack(fill="x", pady=(px(12), 0))
        row = tk.Frame(p.body, bg=T.VOID_PANEL)
        row.pack(fill="x")
        self.out_var = tk.StringVar()
        self.entry(row, self.out_var).pack(side="left", fill="x", expand=True, ipady=px(4))
        FlatButton(row, "Browse…", self.choose_output, font=self.f_small).pack(side="left", padx=(px(8), 0))
        self.summary = self.label(p.body, "", font=self.f_small, anchor="w", justify="left")
        self.summary.pack(fill="x", pady=(px(6), 0))
        self.out_var.trace_add("write", lambda *a: self._update_summary())

    def _build_actions(self, parent):
        """Full-width footer: status + progress on the left, actions on the right."""
        px = self.px
        inner = tk.Frame(parent, bg=T.VOID)
        inner.pack(side="bottom", fill="x", padx=px(22), pady=px(14))
        tk.Frame(parent, bg=T.VOID_LINE, height=1).pack(side="bottom", fill="x", padx=px(22))
        btns = tk.Frame(inner, bg=T.VOID)
        btns.pack(side="right")
        self.open_btn = FlatButton(btns, "Open output folder", self.open_output, font=self.f_btn, pady=10)
        self.open_btn.pack(side="left")
        self.open_btn.set_enabled(False)
        self.cancel_btn = FlatButton(btns, "Cancel", self.cancel, kind="ghost", font=self.f_btn, pady=10)
        self.cancel_btn.pack(side="left", padx=px(8))
        self.cancel_btn.set_enabled(False)
        self.convert_btn = FlatButton(btns, "CONVERT", self.start, kind="primary", font=self.f_cta, padx=34, pady=10)
        self.convert_btn.pack(side="left")
        prog = tk.Frame(inner, bg=T.VOID)
        prog.pack(side="left", fill="x", expand=True, padx=(0, px(24)))
        top = tk.Frame(prog, bg=T.VOID)
        top.pack(fill="x")
        self.status_var = tk.StringVar(value="Ready")
        tk.Label(top, textvariable=self.status_var, bg=T.VOID, fg=T.TEXT_MUTED, font=self.f_small).pack(side="left")
        self.pct_var = tk.StringVar(value="")
        tk.Label(top, textvariable=self.pct_var, bg=T.VOID, fg=T.CYAN, font=self.f_head).pack(side="right")
        self.progress = ttk.Progressbar(prog, style="Void.Horizontal.TProgressbar", maximum=1000)
        self.progress.pack(fill="x", pady=(px(6), 0))

    # ------------------------------------------------------------------ ffmpeg
    def refresh_ffmpeg(self):
        self.ffmpeg = locate()
        if self.ffmpeg.ok:
            self.pill.show(f"ffmpeg ready · {self.ffmpeg.source}", True)
            self.locate_btn.set_kind("ghost")
            self.locate_btn.config(text="Change ffmpeg…")
        else:
            self.pill.show("ffmpeg missing", False)
            self.locate_btn.set_kind("warn")
            self.locate_btn.config(text="Locate ffmpeg.exe")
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
        if select is not None and self.tracks:
            self.tree.selection_set(str(select))
        self.load_track_editor()
        self._update_summary()

    def current_track(self):
        sel = self.selected_indices()
        return (sel[0], self.tracks[sel[0]]) if len(sel) == 1 else (None, None)

    def load_track_editor(self):
        i, t = self.current_track()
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
        if self._loading_track:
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
        px = self.px
        dlg = tk.Toplevel(self.root, bg=T.VOID_PANEL)
        dlg.title(f"Lyrics · {t.title}")
        dlg.transient(self.root)
        dlg.geometry(f"{px(560)}x{px(520)}")
        tk.Label(dlg, text=f"LYRICS  ·  {t.title}", bg=T.VOID_PANEL, fg=T.GOLD, font=self.f_head).pack(anchor="w", padx=px(16), pady=(px(14), px(6)))
        txt = tk.Text(dlg, bg=T.VOID_RAISED, fg=T.TEXT, insertbackground=T.CYAN, font=self.f_body, relief="flat",
                      highlightthickness=1, highlightbackground=T.VOID_LINE, highlightcolor=T.TEAL, wrap="word",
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
    def _cover_placeholder(self):
        c = self.cover_canvas
        c.delete("all")
        s = int(c["width"])
        c.create_rectangle(8, 8, s - 8, s - 8, outline=T.VOID_LINE, dash=(4, 4))
        c.create_text(s // 2, s // 2, text="No cover art", fill=T.TEXT_MUTED, font=self.f_small)

    def set_cover(self, path):
        from PIL import Image, ImageTk
        try:
            img = Image.open(path)
            img.load()
            if (img.format or "").upper() not in ("PNG", "JPEG"):
                raise ValueError("Cover art must be PNG or JPEG")
        except Exception as exc:
            messagebox.showerror("Cover art", str(exc))
            return
        self.cover_path = path
        s = int(self.cover_canvas["width"]) - 4
        thumb = img.convert("RGB")
        thumb.thumbnail((s, s), Image.LANCZOS)
        self.cover_img = ImageTk.PhotoImage(thumb)
        c = self.cover_canvas
        c.delete("all")
        c.create_image(int(c["width"]) // 2, int(c["height"]) // 2, image=self.cover_img)
        kb = os.path.getsize(path) / 1024
        size = f"{kb / 1024:.1f} MB" if kb > 1024 else f"{kb:.0f} KB"
        self.cover_info.config(text=f"{img.format} · {img.size[0]}×{img.size[1]} · {size}", fg=T.ICE)

    def choose_cover(self):
        path = filedialog.askopenfilename(title="Cover art (PNG or JPEG)", filetypes=[("Images", "*.png *.jpg *.jpeg")])
        if path:
            self.set_cover(path)

    def clear_cover(self):
        self.cover_path = ""
        self.cover_img = None
        self._cover_placeholder()
        self.cover_info.config(text="PNG or JPEG", fg=T.TEXT_MUTED)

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
        if not hasattr(self, "summary"):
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

    def start(self):
        if self.worker and self.worker.is_alive():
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
        self.progress["value"] = 0
        self.convert_btn.set_enabled(False)
        self.cancel_btn.set_enabled(True)
        self.open_btn.set_enabled(False)
        self.status_var.set("Converting…")
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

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

    def _poll(self):
        try:
            while True:
                kind, kw = self.events.get_nowait()
                self._handle(kind, kw)
        except queue.Empty:
            pass
        self.root.after(60, self._poll)

    def _handle(self, kind, kw):
        if kind == "start":
            self.total_jobs = kw["total"]
            self.log_line(f"Starting {kw['total']} conversion(s) → {self.last_out}", "gold")
        elif kind == "job_start":
            j = kw["job"]
            self.status_var.set(f"[{kw['index'] + 1}/{self.total_jobs}] {j.track.title} → {j.spec.preset.family} {j.spec.preset.label}")
        elif kind == "progress":
            self.progress["value"] = kw["overall"] * 1000
            self.pct_var.set(f"{kw['overall'] * 100:.0f}%")
        elif kind == "job_done":
            j = kw["job"]
            self.progress["value"] = (kw["index"] + 1) / self.total_jobs * 1000
            self.pct_var.set(f"{(kw['index'] + 1) / self.total_jobs * 100:.0f}%")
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
        elif kind == "fatal":
            self.log_line(f"Stopped: {kw['error']}", "err")
            self.status_var.set("Stopped")
            self._idle()

    def _idle(self):
        self.convert_btn.set_enabled(True)
        self.cancel_btn.set_enabled(False)
        self.open_btn.set_enabled(bool(self.last_out and os.path.isdir(self.last_out)))

    def log_line(self, text, tag=None):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")


def main():
    enable_windows_dpi_awareness()
    root = tk.Tk()
    App(root)
    root.mainloop()
