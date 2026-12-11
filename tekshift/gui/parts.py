"""TekShift building blocks on top of the glass kit: rows that wrap, a switch with words, path labels."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QWidget

from .theme.flowlayout import FlowLayout
from .theme.layout import px
from .theme.manager import css_color, manager
from .theme.widgets import ToggleSwitch, label

ZWSP = "\u200b"


def breakable(path: str) -> str:
    """A path that a wrapping label may break after each folder separator (long paths have no spaces)."""
    return (path or "").replace("\\", "\\" + ZWSP).replace("/", "/" + ZWSP)


def tone_colour(tone: str | None):
    t = manager().theme
    return css_color({"good": t.ok, "warn": t.warn, "danger": t.danger, "gold": t.action}.get(tone or "", t.text))


class FlowBox(QWidget):
    """A row that wraps. Asks for room for everything on one line, but needs only its widest item."""

    def sizeHint(self) -> QSize:
        lay = self.layout()
        items = [lay.itemAt(i) for i in range(lay.count())]
        items = [it for it in items if it.widget() is None or not it.widget().isHidden()]
        if not items:
            return super().sizeHint()
        m = lay.contentsMargins()
        w = sum(it.sizeHint().width() for it in items) + lay.spacing() * (len(items) - 1) + m.left() + m.right()
        h = max(it.sizeHint().height() for it in items) + m.top() + m.bottom()
        return QSize(w, h)


def flow_box(spacing: int = 8) -> tuple[QWidget, FlowLayout]:
    w = FlowBox()
    f = FlowLayout(w, spacing=spacing)
    f.setContentsMargins(0, 0, 0, 0)
    sp = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
    sp.setHeightForWidth(True)
    w.setSizePolicy(sp)
    return w, f


def labelled(text: str, control: QWidget) -> QWidget:
    """A word and its control; the control drops under the word when the row is narrow."""
    box, f = flow_box(px(8))
    lb = label(text, "dim")
    lb.setWordWrap(False)
    f.addWidget(lb)
    f.addWidget(control)
    return box


class LabeledToggle(QWidget):
    """A switch with its words beside it. Clicking the words flips it too."""
    toggled = Signal(bool)

    def __init__(self, text: str, on: bool, tip: str = ""):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(px(8))
        self.switch = ToggleSwitch(on)
        self.text = label(text)
        h.addWidget(self.switch, 0, Qt.AlignVCenter)
        h.addWidget(self.text, 0, Qt.AlignVCenter)
        self.switch.toggled.connect(self.toggled.emit)
        self.setToolTip(tip)
        self.setAccessibleName(text)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def isChecked(self) -> bool:
        return self.switch.isChecked()

    def setChecked(self, on: bool):
        self.switch.setChecked(on)

    def mousePressEvent(self, e):
        self.switch.toggle()
