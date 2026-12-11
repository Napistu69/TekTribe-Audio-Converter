"""Nothing overlaps, nothing is cut short, and nothing scrolls sideways, from a narrow window up to 28 pt text at
200% on a 4K screen: every page (busy, with files, a mixed queue and history), every Settings section and a message.

Offscreen. Window sizes are logical pixels: 2560 is a 4K screen at 150%; 2100 stands in for Windows fonts that run
wider than the box's. The status line, the overall progress bar and every queue row are checked to be as tall as
their text needs (TekLedger's lesson: a strip sized for 10 pt text cut off 28 pt text on the CI runner)."""
import shutil

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtGui import QFontMetrics  # noqa: E402
from PySide6.QtWidgets import (QComboBox, QLabel, QLayout, QProgressBar, QPushButton, QStyle,  # noqa: E402
                               QStyleOptionComboBox, QWidget)

from tekshift import engine  # noqa: E402

from conftest import pump  # noqa: E402

FONT_MAX, SCALE_MAX = 28, 200
BIG = [(2560, 1400), (2100, 1400)]
NARROW = [(900, 800), (1000, 800)]
PAGES = [("convert", "audio"), ("convert", "video"), ("album", "audio"), ("history", "audio"), ("about", "audio")]
SECTIONS = ("output", "ffmpeg", "appearance", "updates")
LONG = "Ākāśa Sessions - 07 - The Long Night of the Weaver (Extended Live Recording at the Grove) [Remaster]"


# ---- helpers ------------------------------------------------------------------------------------
def shown(w: QWidget) -> bool:
    return w.isVisible() and w.width() > 0 and w.height() > 0


def layout_widgets(lay: QLayout) -> list[QWidget]:
    out = []
    for i in range(lay.count()):
        item = lay.itemAt(i)
        if item.widget() is not None:
            out.append(item.widget())
        elif item.layout() is not None:
            out += layout_widgets(item.layout())
    return out


def describe(w: QWidget) -> str:
    t = getattr(w, "_label", None) or (w.text() if hasattr(w, "text") and callable(w.text) else "")
    return f"{type(w).__name__}({t[:40]!r})" if t else (w.accessibleName() or type(w).__name__)


def overlaps(root: QWidget) -> list[str]:
    bad = []
    for w in [root] + root.findChildren(QWidget):
        if not shown(w) or w.layout() is None:
            continue
        kids = [k for k in layout_widgets(w.layout()) if shown(k)]
        for i, a in enumerate(kids):
            for b in kids[i + 1:]:
                if a.geometry().adjusted(0, 0, -1, -1).intersects(b.geometry().adjusted(0, 0, -1, -1)):
                    bad.append(f"{describe(a)} overlaps {describe(b)}")
    return bad


def cut_short(root: QWidget, allowed=()) -> list[str]:
    """Controls whose words do not fit (clipped or ending in '…'), and wrapped text squeezed shorter than it needs."""
    from tekshift.gui.theme.widgets import ElidedLabel, IconTextButton, NavButton, SegmentedControl
    bad = []
    for w in [root] + root.findChildren(QWidget):
        if not shown(w) or w in allowed:
            continue
        if isinstance(w, ElidedLabel):
            if QFontMetrics(w.font()).horizontalAdvance(w._full) > w.width():
                bad.append(f"ElidedLabel {w._full!r}")
        elif isinstance(w, QLabel):
            if not w.text():
                continue
            if w.wordWrap():
                need = w.heightForWidth(w.width())
                if need > w.height() + 1:
                    bad.append(f"label {w.text()[:40]!r} is {w.height()}px tall but needs {need}px")
            elif w.textFormat() != 1 and "<" not in w.text():
                need = QFontMetrics(w.font()).horizontalAdvance(w.text())
                if need > w.contentsRect().width() + 1:
                    bad.append(f"label {w.text()[:40]!r} needs {need}px, has {w.contentsRect().width()}px")
        elif isinstance(w, IconTextButton):
            if w.width() < w.sizeHint().width() - 1:
                bad.append(f"button {w._label!r} ({w.width()}px of {w.sizeHint().width()}px)")
            if w.height() < w.sizeHint().height() - 1:
                bad.append(f"button {w._label!r} is {w.height()}px tall of {w.sizeHint().height()}px")
        elif isinstance(w, QPushButton) and w.text():
            if w.width() < w.sizeHint().width() - 1:
                bad.append(f"button {w.text()!r}")
        elif isinstance(w, SegmentedControl):
            if w._seg_widths(w.width()) != w._natural_widths():
                bad.append(f"segments {[t for _, t in w.items]}")
        elif isinstance(w, NavButton):
            ok = (w.toolTip() == w.text()) if w.icon_only_mode else w.text_room() >= w.label_width()
            if not ok:
                bad.append(f"nav {w.text()!r}")
        elif isinstance(w, QComboBox):
            opt = QStyleOptionComboBox()
            w.initStyleOption(opt)
            field = w.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, w)
            if QFontMetrics(w.font()).horizontalAdvance(w.currentText()) > field.width() + 1:
                bad.append(f"combo {w.currentText()!r} is cut ({field.width()}px for its text)")
            if w.height() < QFontMetrics(w.font()).height():
                bad.append(f"combo {w.currentText()!r} is shorter than its text")
        elif isinstance(w, QProgressBar):          # a thin glass bar with no text: it only has to be really there
            if w.height() < 4 or w.width() < 40:
                bad.append(f"progress bar squashed to {w.width()}×{w.height()}px")
    return bad


def inside(win, w: QWidget) -> bool:
    r = QRect(w.mapTo(win, QPoint(0, 0)), w.size())
    return r.left() >= 0 and r.right() <= win.width()


def fill(win, src, out_dir):
    """A busy window: long names, a failed file, and a queue in every state, plus history."""
    long_wav = src / f"{LONG}.wav"
    if not long_wav.exists():
        shutil.copy(src / "01 First Song.wav", long_wav)
    win.add_paths([str(long_wav), str(src / "second.flac"), str(src / "clip.mp4"), str(src / "notes.txt")])
    win.choose_out_dir(str(out_dir / ("a_really_long_output_folder_name_" * 3) / "Converted"))
    item = win.items[0]
    mk = lambda status, **kw: engine.Job(item, "audio", str(out_dir / f"{LONG} [320k].mp3"), "MP3 · 320 kbps CBR",
                                         status=status, **kw)
    win.jobs = [mk(engine.RUNNING, progress=0.42, eta=73.0, speed=12.5, stage="Converting…", encoder="MP3 · 320 kbps"),
                mk(engine.QUEUED),
                mk(engine.ERROR, error="ffmpeg stopped: Invalid data found when processing input. "
                                       "The file may be damaged or not really audio."),
                mk(engine.CANCELLED),
                engine.Job(win.items[3], "audio", str(out_dir / "notes.txt"), "Skipped", status=engine.SKIPPED,
                           note="Not an audio or video file.")]
    done = mk(engine.DONE, encoder="H.264 · OpenH264", note="Busy footage: lowered to 720p so it fits in 20 MB.")
    win.history = [done]
    win.running = True                               # show Cancel and the overall bar like a live batch
    win.status_text = "Converting… your originals are only read. " + LONG
    win.lyrics_open = {i.id for i in win.items}
    win.album.cover_path = str(src / "cover.jpg")
    win.refresh_pages()


def page_problems(win, key: str) -> list[str]:
    win.navigate(key)
    pump(0.15)
    page = win.pages[key]
    bad = []
    if page.scroll.horizontalScrollBar().maximum() != 0:
        bad.append(f"{key} scrolls sideways by {page.scroll.horizontalScrollBar().maximum()}px")
    bad += overlaps(page) + cut_short(page)
    bad += cut_short(win.titlebar) + cut_short(win.sidebar)
    if key == "convert":
        cp = win.convert_page
        for part in (cp.status, cp.overall):
            if not shown(part):
                bad.append(f"{describe(part)} is hidden while a batch runs")
    return [f"{key}: {b}" for b in bad]


def settings_problems(win) -> list[str]:
    bad = []
    for key in SECTIONS:
        win.open_settings(key)
        pump(0.12)
        panel = win.settings_panel
        sa = panel.pages[key]
        if sa.horizontalScrollBar().maximum() != 0:
            bad.append(f"settings {key} is wider than the window")
        bad += [f"settings {key}: {b}" for b in overlaps(sa.widget()) + cut_short(sa.widget())]
        navs = list(panel.nav_buttons.values())
        bad += [f"settings nav: {b}" for b in cut_short(navs[0].parentWidget())]
    win.settings_panel.close_panel()
    return bad


@pytest.fixture
def src(tmp_path, media_dir):
    d = tmp_path / "src"
    shutil.copytree(media_dir, d)
    return d


def busy_window(make_window, src, tmp_path, mode, **kw):
    win = make_window(mode=mode, video_preset="discord_20", smart_mode=False, **kw)
    fill(win, src, tmp_path)
    return win


@pytest.fixture(autouse=True)
def _not_running(request):
    yield
    # fill() fakes a running batch; let the window close normally
    for w in getattr(request.node, "_wins", []):
        w.running = False


# ---- every page, narrow and at large text ---------------------------------------------------------------------
@pytest.mark.parametrize("width,height", NARROW)
def test_narrow_window_every_page(make_window, src, tmp_path, width, height):
    bad = []
    for mode in ("audio", "video"):
        win = busy_window(make_window, src, tmp_path, mode, width=width, height=height)
        assert win.width() == width
        keys = ["convert"] if mode == "video" else ["convert", "album", "history", "about"]
        for key in keys:
            bad += [f"{mode} {b}" for b in page_problems(win, key)]
        win.running = False
    bad += settings_problems(win)
    assert bad == []


@pytest.mark.parametrize("width,height", BIG)
@pytest.mark.parametrize("key,mode", PAGES)
def test_every_page_at_large_text(make_window, src, tmp_path, width, height, key, mode):
    win = busy_window(make_window, src, tmp_path, mode, width=width, height=height, font_size=FONT_MAX,
                      ui_scale=SCALE_MAX)
    bad = page_problems(win, key)
    win.running = False
    assert bad == []


@pytest.mark.parametrize("width,height", BIG + [(1600, 1000)])
def test_settings_at_large_text(make_window, width, height):
    big = width >= 2000
    win = make_window(width=width, height=height, font_size=FONT_MAX if big else 10, ui_scale=SCALE_MAX if big else 100,
                      default_output_dir="D:\\" + "Music\\Converted with a long folder name\\" * 3)
    assert settings_problems(win) == []


def test_wide_window_back_and_forth(make_window, src, tmp_path):
    win = busy_window(make_window, src, tmp_path, "audio", width=1700, height=1000)
    for w in (900, 1700, 1000, 2400):
        win.resize(w, 1000)
        pump(0.08)
        assert page_problems(win, "convert") == [], w
        assert page_problems(win, "album") == [], w
    win.running = False


@pytest.mark.parametrize("width,height", BIG)
def test_status_and_queue_rows_are_tall_enough_for_big_text(make_window, src, tmp_path, width, height):
    """The status line, the overall bar and each queue row grow with the text (no fixed heights)."""
    from tekshift.gui.pages import JobRow
    win = busy_window(make_window, src, tmp_path, "audio", width=width, height=height, font_size=FONT_MAX,
                      ui_scale=SCALE_MAX)
    win.navigate("convert")
    pump(0.15)
    cp = win.convert_page
    line = QFontMetrics(cp.status.font()).height()
    assert cp.status.height() >= line * 2, "the long status should wrap onto more lines, fully shown"
    assert cp.status.height() >= cp.status.heightForWidth(cp.status.width())
    rows = cp.findChildren(JobRow)
    assert len(rows) == 5
    for row in rows:
        assert row.height() >= row.sizeHint().height() - 1 or row.height() >= row.minimumSizeHint().height()
        assert cut_short(row) == [] and overlaps(row) == []
    win.running = False


@pytest.mark.parametrize("width,height", BIG)
def test_messages_fit_inside_the_window(make_window, width, height):
    win = make_window(width=width, height=height, font_size=FONT_MAX, ui_scale=SCALE_MAX)
    win.show_message("Can't start yet", "The output folder is a source folder or inside one. Pick a separate "
                     "output folder so your originals stay untouched: " + "D:\\" + "a_long_folder\\" * 6,
                     buttons=[("Cancel", "flat", None), ("Open Settings", "primary", None)])
    pump(0.15)
    panel = win.message.panel
    assert inside(win, panel) and cut_short(panel) == [] and overlaps(panel) == []


def test_the_tests_measure_real_fonts(app):
    """The layout tests are only meaningful if text is measured with a real font (see conftest.py)."""
    from PySide6.QtGui import QFontDatabase, QFontInfo
    assert QFontDatabase.families(), "no fonts found: the layout tests would measure a fallback font"
    from tekshift.gui.theme.manager import manager
    assert QFontInfo(manager().ui_font(1.0, 400)).family() in QFontDatabase.families()


def test_dropdowns_use_short_words_only_when_they_must(make_window):
    from tekshift.gui.parts import AdaptiveCombo
    win = make_window(mode="video", video_preset="discord_20", width=1400, height=900)
    pump(0.1)
    preset = next(c for c in win.convert_page.findChildren(AdaptiveCombo) if c.accessibleName() == "Video preset")
    assert preset.currentText() == "Discord 20 MB"
    win2 = make_window(mode="video", video_preset="remux_mp4", width=2100, height=1400, font_size=FONT_MAX,
                       ui_scale=SCALE_MAX)
    pump(0.1)
    combos = {c.accessibleName(): c for c in win2.convert_page.findChildren(AdaptiveCombo)}
    big = combos["Video preset"]
    assert big.full_text() == "Rewrap to MP4"
    assert big.currentText() in ("Rewrap to MP4", "Rewrap MP4") and cut_short(big) == []
    if big.currentText() != big.full_text():
        assert big.toolTip() == big.full_text()                 # the full words are one hover away


def test_settings_nav_words_are_painted_whole(make_window):
    """Regression: the nav painted its words in a box narrower than the room it reported, so
    'Conversion & output' showed as 'Conversion & outpu' while the size check passed."""
    from PySide6.QtGui import QImage, QPainter
    win = make_window(width=1440, height=940)
    win.open_settings("output")
    pump(0.15)
    for key, b in win.settings_panel.nav_buttons.items():
        if b.icon_only_mode:
            continue
        assert b.text_room() >= b.label_width(), key
        img = QImage(b.size(), QImage.Format_ARGB32)
        img.fill(0)
        b.render(img)
        x0 = b.width() - (b.text_room() - b.label_width()) - 14      # just past where the last letter ends
        right_ink = [x for x in range(max(0, x0), b.width()) for y in range(b.height())
                     if img.pixelColor(x, y).alpha() > 200 and img.pixelColor(x, y).lightness() > 150]
        assert not right_ink or max(right_ink) < b.width() - 2, key
    win.settings_panel.close_panel()
