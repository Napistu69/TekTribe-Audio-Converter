"""Small custom Tk widgets in the TekTribe Void theme (flat buttons, chips, panels, status pill)."""
from __future__ import annotations

import tkinter as tk

from . import theme as T


class FlatButton(tk.Label):
    """Flat label-button with hover state. kind: primary (gold), secondary (teal outline), ghost, warn."""

    STYLES = {
        "primary": (T.GOLD, T.TEXT_ON_GOLD, T.GOLD_HOVER, T.GOLD),
        "secondary": (T.VOID_RAISED, T.ICE, T.VOID_HOVER, T.TEAL_DIM),
        "ghost": (T.VOID_PANEL, T.TEXT_MUTED, T.VOID_HOVER, T.VOID_PANEL),
        "warn": (T.AMBER, T.TEXT_ON_GOLD, "#EE9C45", T.AMBER),
    }

    def __init__(self, master, text, command=None, kind="secondary", font=None, padx=14, pady=6, **kw):
        self.kind = kind
        bg, fg, self._hover, border = self.STYLES[kind]
        super().__init__(master, text=text, bg=bg, fg=fg, font=font, padx=padx, pady=pady, cursor="hand2",
                         highlightthickness=1, highlightbackground=border, highlightcolor=border, **kw)
        self._bg, self._fg = bg, fg
        self._command = command
        self._enabled = True
        self.bind("<Enter>", lambda e: self._enabled and self.config(bg=self._hover))
        self.bind("<Leave>", lambda e: self.config(bg=self._bg if self._enabled else T.VOID_RAISED))
        self.bind("<ButtonRelease-1>", self._click)

    def _click(self, _e):
        if self._enabled and self._command:
            self._command()

    def set_kind(self, kind):
        self.kind = kind
        self._bg, self._fg, self._hover, border = self.STYLES[kind]
        self.config(bg=self._bg, fg=self._fg, highlightbackground=border, highlightcolor=border)

    def set_enabled(self, on: bool):
        self._enabled = on
        if on:
            self.config(bg=self._bg, fg=self._fg, cursor="hand2")
        else:
            self.config(bg=T.VOID_RAISED, fg="#476256", cursor="arrow")


class Chip(tk.Label):
    """Toggle chip for a format preset."""

    def __init__(self, master, text, variable: tk.BooleanVar, font=None, on_change=None, **kw):
        super().__init__(master, text=text, font=font, padx=10, pady=4, cursor="hand2",
                         highlightthickness=1, **kw)
        self.var = variable
        self.on_change = on_change
        self.bind("<ButtonRelease-1>", self._toggle)
        self.var.trace_add("write", lambda *a: self._paint())
        self._paint()

    def _toggle(self, _e):
        self.var.set(not self.var.get())
        if self.on_change:
            self.on_change()

    def _paint(self):
        if self.var.get():
            self.config(bg=T.TEAL_DIM, fg=T.ICE, highlightbackground=T.TEAL, highlightcolor=T.TEAL)
        else:
            self.config(bg=T.VOID_RAISED, fg=T.TEXT_MUTED, highlightbackground=T.VOID_LINE, highlightcolor=T.VOID_LINE)


class Panel(tk.Frame):
    """Slate-void panel with a small-caps header and a gold accent tick."""

    def __init__(self, master, title, font_head, px, right=None, **kw):
        super().__init__(master, bg=T.VOID_PANEL, highlightthickness=1, highlightbackground=T.VOID_LINE, **kw)
        head = tk.Frame(self, bg=T.VOID_PANEL)
        head.pack(fill="x", padx=px(14), pady=(px(9), px(5)))
        tk.Frame(head, bg=T.GOLD, width=px(3), height=px(14)).pack(side="left", padx=(0, px(8)))
        tk.Label(head, text=title.upper(), bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=font_head).pack(side="left")
        self.head = head
        self.body = tk.Frame(self, bg=T.VOID_PANEL)
        self.body.pack(fill="both", expand=True, padx=px(14), pady=(0, px(10)))


class StatusPill(tk.Canvas):
    """Rounded status pill: teal when ffmpeg is ready, amber when missing."""

    def __init__(self, master, font, px, **kw):
        super().__init__(master, bg=T.VOID, highlightthickness=0, height=px(28), width=px(170), **kw)
        self.font, self.px = font, px

    def show(self, text, ok: bool):
        self.delete("all")
        color = T.TEAL if ok else T.AMBER
        fill = "#0B271C" if ok else "#2A1A0A"
        px = self.px
        tmp = self.create_text(0, 0, text=text, font=self.font, anchor="nw")
        x1, y1, x2, y2 = self.bbox(tmp)
        self.delete(tmp)
        w, h = (x2 - x1) + px(40), px(28)
        self.config(width=w, height=h)
        r = h // 2
        self.create_oval(1, 1, h - 1, h - 1, fill=fill, outline=color)
        self.create_oval(w - h, 1, w - 1, h - 1, fill=fill, outline=color)
        self.create_rectangle(r, 1, w - r, h - 1, fill=fill, outline="")
        self.create_line(r, 1, w - r, 1, fill=color)
        self.create_line(r, h - 1, w - r, h - 1, fill=color)
        self.create_oval(px(11), h // 2 - px(4), px(19), h // 2 + px(4), fill=color, outline="")
        self.create_text(px(27), h // 2, text=text, font=self.font, fill=T.ICE if ok else "#F3C58C", anchor="w")


def draw_mark(canvas: tk.Canvas, size: int):
    """TekTribe app mark: gold ring with a teal waveform (geometric, no doctrine-excluded colours)."""
    s = size
    w = max(2, s // 12)
    canvas.create_oval(w, w, s - w, s - w, outline=T.GOLD, width=w)
    pts = [0.22, 0.5, 0.34, 0.5, 0.42, 0.28, 0.52, 0.72, 0.6, 0.38, 0.67, 0.5, 0.78, 0.5]
    canvas.create_line(*[p * s for p in pts], fill=T.CYAN, width=max(2, s // 16), capstyle="round", joinstyle="round")
