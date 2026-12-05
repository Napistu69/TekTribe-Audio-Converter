"""One place for HiDPI / 4K scaling.

Everything that has a size in pixels goes through px(). Fonts are in points, so Tk's own scaling is set
to match: px-per-point = 96 * factor / 72. One number (the factor) therefore drives fonts and pixel sizes.

Order of events at startup (see gui.main): make the process DPI aware -> create Tk -> detect -> set factor.
"""
from __future__ import annotations

import os

MIN_FACTOR, MAX_FACTOR = 0.75, 3.0
UI_SCALE_CHOICES = (100, 125, 150, 175, 200, 225, 250, 275, 300)   # percent; 0 means Auto

_factor = 1.0
AWARENESS = "unknown"   # what make_dpi_aware() managed to set; shown in About


def set_factor(f: float) -> None:
    global _factor
    _factor = min(MAX_FACTOR, max(MIN_FACTOR, float(f)))


def factor() -> float:
    return _factor


def px(n: float) -> int:
    """Scale a design pixel size (authored at 100%). Never collapses a non-zero size to 0."""
    if not n:
        return 0
    v = int(round(n * _factor))
    return v if v else (1 if n > 0 else -1)


def hair() -> int:
    """Hairline border width: 1 px at normal sizes, 2 px once the UI is scaled up a lot."""
    return 1 if _factor < 1.6 else 2


def make_dpi_aware() -> str:
    """Per-monitor DPI awareness on Windows. Must run before Tk() exists. Returns what worked."""
    global AWARENESS
    AWARENESS = _make_dpi_aware()
    return AWARENESS


def _make_dpi_aware() -> str:
    if os.name != "nt":
        return "not-windows"
    import ctypes
    try:  # Windows 10 1703+: per-monitor v2 is the crispest
        ctx = ctypes.c_void_p(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctx):
            return "per-monitor-v2"
    except Exception:
        pass
    try:  # Windows 8.1+: 2 = PROCESS_PER_MONITOR_DPI_AWARE (what the spec asks for)
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return "per-monitor"
    except Exception:
        pass
    try:  # Vista+ fallback: system DPI aware
        ctypes.windll.user32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "none"


def detect_dpi(root) -> float:
    """The real DPI of the monitor the window is on (not Tk's guess)."""
    if os.name == "nt":
        import ctypes
        user32 = ctypes.windll.user32
        try:
            hwnd = int(root.wm_frame(), 16)
        except Exception:
            hwnd = root.winfo_id()
        try:
            dpi = user32.GetDpiForWindow(hwnd)
            if dpi:
                return float(dpi)
        except Exception:
            pass
        try:
            dpi = user32.GetDpiForSystem()
            if dpi:
                return float(dpi)
        except Exception:
            pass
        try:
            pct = ctypes.windll.shcore.GetScaleFactorForDevice(0)   # 100, 125, 150 ...
            if pct:
                return pct * 96 / 100.0
        except Exception:
            pass
    return float(root.winfo_fpixels("1i"))


def auto_factor(root) -> float:
    """Windows' own scale, with one safeguard: a 3000+ px wide screen left at 100% is almost always a
    4K monitor that is too small to read, so Auto starts at 150% there. Settings -> UI scale overrides."""
    f = detect_dpi(root) / 96.0
    if root.winfo_screenwidth() >= 3000 and f < 1.5:
        f = 1.5
    return round(f * 20) / 20   # nearest 5%


def resolve(root, percent: int) -> float:
    """percent == 0 -> Auto, else an explicit 100..300 override."""
    return auto_factor(root) if not percent else percent / 100.0


def apply_to_tk(root, f: float) -> None:
    set_factor(f)
    root.tk.call("tk", "scaling", 96.0 * _factor / 72.0)


def work_area(win=None) -> tuple[int, int, int, int]:
    """Visible desktop (screen minus the taskbar or dock): (x, y, width, height) in pixels.

    On Windows this is the work area of the monitor the window is on (GetMonitorInfo), falling
    back to SystemParametersInfo(SPI_GETWORKAREA). Elsewhere, or if those calls fail, it is the
    full screen of `win`.
    """
    if os.name == "nt":
        area = _windows_work_area(win)
        if area is not None:
            return area
    if win is not None:
        try:
            return (0, 0, int(win.winfo_screenwidth()), int(win.winfo_screenheight()))
        except Exception:
            pass
    return (0, 0, 1920, 1080)


def _windows_work_area(win) -> tuple[int, int, int, int] | None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD)]

    if win is not None:
        try:
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
            hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcWork
                return (r.left, r.top, r.right - r.left, r.bottom - r.top)
        except Exception:
            pass
    try:
        r = RECT()
        if user32.SystemParametersInfoW(48, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
            return (r.left, r.top, r.right - r.left, r.bottom - r.top)
    except Exception:
        pass
    return None


def frame_rect(win) -> tuple[int, int, int, int]:
    """Outer frame of a toplevel (including the title bar), in screen pixels."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class RECT(ctypes.Structure):
                _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                            ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
            r = RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(r)):
                return (r.left, r.top, r.right, r.bottom)
        except Exception:
            pass
    win.update_idletasks()
    # Without a window manager (Xvfb) the client is the frame. Prefer winfo_y when it looks like a frame top.
    try:
        x = int(win.winfo_rootx())
        y = int(win.winfo_y()) if win.winfo_y() <= win.winfo_rooty() else int(win.winfo_rooty())
        return (x, y, x + int(win.winfo_width()), int(win.winfo_rooty()) + int(win.winfo_height()))
    except Exception:
        return (0, 0, 0, 0)


def _typical_decoration() -> tuple[int, int]:
    """Reserve a caption and border when the window is not yet mapped (decoration would measure 0)."""
    if os.name == "nt":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            # SM_CXSIZEFRAME=32, SM_CYSIZEFRAME=33, SM_CYCAPTION=4, SM_CXBORDER=5, SM_CYBORDER=6
            frame_x = user32.GetSystemMetrics(32) or user32.GetSystemMetrics(5)
            frame_y = user32.GetSystemMetrics(33) or user32.GetSystemMetrics(6)
            caption = user32.GetSystemMetrics(4)
            return (max(0, frame_x * 2), max(0, caption + frame_y * 2))
        except Exception:
            return (16, 40)
    return (0, 0)


def decoration(win) -> tuple[int, int]:
    """(extra width, extra height) added by the window frame and title bar."""
    win.update_idletasks()
    fx, fy, fr, fb = frame_rect(win)
    cw, ch = max(1, win.winfo_width()), max(1, win.winfo_height())
    dw, dh = max(0, (fr - fx) - cw), max(0, (fb - fy) - ch)
    # Withdrawn or not-yet-mapped windows have no frame, so the measure is 0. Reserve a typical frame
    # on Windows so the first geometry does not overflow the work area once the title bar appears.
    if (dw, dh) == (0, 0):
        try:
            if not win.winfo_ismapped():
                return _typical_decoration()
        except Exception:
            return _typical_decoration()
    return (dw, dh)


def clamp_window(win, width=None, height=None, x=None, y=None, grow: bool = True,
                 min_width: int = 0, min_height: int = 0) -> tuple[int, int, int, int]:
    """Fit a toplevel into the work area. The title bar stays on-screen and reachable.

    If grow is False the window is never made larger than it already is, except to honour
    min_width/min_height (enough room for a pinned footer). It never exceeds the work area.
    """
    win.update_idletasks()
    wx, wy, ww, wh = work_area(win)
    deco_w, deco_h = decoration(win)
    max_w, max_h = max(80, ww - deco_w), max(80, wh - deco_h)

    def _size(cur, req, given):
        if given is not None:
            return given
        return cur if cur > 1 else req

    w = _size(win.winfo_width(), win.winfo_reqwidth(), width)
    h = _size(win.winfo_height(), win.winfo_reqheight(), height)
    if not grow and win.winfo_width() > 1 and win.winfo_height() > 1:
        w = min(w, win.winfo_width())
        h = min(h, win.winfo_height())
    w = min(max(80, int(w), int(min_width or 0)), max_w)
    h = min(max(80, int(h), int(min_height or 0)), max_h)

    if x is None or y is None:
        fx, fy, fr, fb = frame_rect(win)
        if x is None:
            x = fx
        if y is None:
            y = fy
    x, y = int(x), int(y)
    # Keep the frame inside the work area (title bar at or below the top, bottom above the taskbar).
    x = min(max(wx, x), wx + ww - (w + deco_w))
    y = min(max(wy, y), wy + wh - (h + deco_h))
    win.geometry(f"{w}x{h}+{x}+{y}")
    try:
        win.maxsize(max_w, max_h)
    except Exception:
        pass
    win.update_idletasks()
    # One correction pass in case the frame size we used was a guess (first map, or a WM adjust).
    fx, fy, fr, fb = frame_rect(win)
    dx = dy = dw = dh = 0
    if fx < wx:
        dx = wx - fx
    if fy < wy:
        dy = wy - fy
    if fr + dx > wx + ww:
        dw = (fr + dx) - (wx + ww)
    if fb + dy > wy + wh:
        dh = (fb + dy) - (wy + wh)
    if dx or dy or dw or dh:
        w, h = max(80, win.winfo_width() - dw), max(80, win.winfo_height() - dh)
        win.geometry(f"{w}x{h}+{x + dx}+{y + dy}")
        win.update_idletasks()
    return (win.winfo_width(), win.winfo_height(), win.winfo_rootx(), win.winfo_rooty())


def fit_window(win, parent=None, grow: bool = True) -> tuple[int, int, int, int]:
    """Size a dialog to its content, clamp it to the work area, and centre it over parent if given."""
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    wx, wy, ww, wh = work_area(win)
    deco_w, deco_h = decoration(win)
    w, h = min(w, max(80, ww - deco_w)), min(h, max(80, wh - deco_h))
    if parent is not None:
        try:
            x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
        except Exception:
            x, y = wx + (ww - w) // 2, wy + (wh - h) // 3
    else:
        x, y = wx + (ww - w) // 2, wy + (wh - h) // 3
    return clamp_window(win, width=w, height=h, x=x, y=y, grow=grow)


def clamp_when_mapped(win):
    """Bind once: when the window is first shown, clamp again so the real title bar is accounted for."""
    def _on_map(event):
        if event.widget is not win:
            return
        if getattr(win, "_tektribe_clamped_on_map", False):
            return
        win._tektribe_clamped_on_map = True
        clamp_window(win, grow=False)
    win.bind("<Map>", _on_map, add="+")
