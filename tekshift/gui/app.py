"""Start TekShift: the Qt application, the glass look (appearance.json) and the main window.

`TekShift.exe --diagnose [out.json]` runs the no-window self-check instead (see diagnose.py).
`TekShift.exe file1 file2 folder…` opens with those files added."""
from __future__ import annotations

import os
import sys

from .. import APP_NAME, APP_USER_MODEL_ID, APP_VERSION, config


def set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:  # noqa: BLE001  (cosmetic only)
        pass


def hand_over_legacy_look(settings_dir: str) -> bool:
    """First run after TekTribe Audio Converter 1.1.x: copy its font, size, scale, theme and colours into TekShift's
    appearance.json. Only when TekShift has no look of its own yet; the old file is only read."""
    from ..settings import legacy_look
    from .theme import APPEARANCE_FILE, Appearance
    path = os.path.join(settings_dir, APPEARANCE_FILE)
    if os.path.exists(path):
        return False
    look = legacy_look()
    if not look:
        return False
    try:
        Appearance.from_dict(look).save(path)
    except OSError:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if argv[1:2] == ["--diagnose"]:
        from ..diagnose import run
        return run(argv[2] if len(argv) > 2 else None)
    set_windows_app_id()
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    from .theme.manager import install
    from .theme.wheel import install_wheel_router
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("TekTribe")
    app.setStyle("Fusion")
    from ..settings import Settings
    from .window import TekShiftWindow, asset_path
    if os.path.isfile(asset_path("icon.png")):
        app.setWindowIcon(QIcon(asset_path("icon.png")))
    settings = Settings.load()                 # seeds config.json from 1.1.x once (read-only)
    hand_over_legacy_look(config.config_dir())
    install(config.config_dir())
    install_wheel_router()
    win = TekShiftWindow(settings)
    if settings.window_zoomed:
        win.showMaximized()
    else:
        win.show()
    files = [a for a in argv[1:] if not a.startswith("--") and os.path.exists(a)]
    if files:
        win.add_paths(files)
    return app.exec()
