"""Main window: a Qt shell hosting the SMOKE web UI in Qt WebEngine."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow

from smoke.config import APP_NAME, COLORS, WEB_DIR
from smoke.ui.bridge import SmokeBridge


def app_icon() -> QIcon:
    """Load the multi-size brand mark (ICO first so Windows taskbar works)."""
    for name in ("icon.ico", "icon.svg"):
        path = WEB_DIR / name
        if not path.exists():
            continue
        icon = QIcon(str(path))
        if not icon.isNull() and (icon.availableSizes() or name.endswith(".svg")):
            return icon
    return QIcon()


def set_windows_app_id(app_id: str = "SMOKE.PersonalIntelligence.Desktop") -> None:
    """Give SMOKE its own taskbar identity instead of sharing pythonw's."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


class SmokeWebPage(QWebEnginePage):
    """Surface JavaScript warnings/errors on stderr for easier debugging."""

    def javaScriptConsoleMessage(self, level, message, line_number, source_id) -> None:  # type: ignore[override]
        try:
            if level in (
                QWebEnginePage.JavaScriptConsoleMessageLevel.WarningMessageLevel,
                QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel,
            ):
                print(f"[smoke-ui] {message} ({source_id}:{line_number})", file=sys.stderr)
        except Exception:
            pass


class SmokeWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — Personal Intelligence")
        self.setStyleSheet(f"QMainWindow {{ background-color: {COLORS['obsidian']}; }}")

        icon = app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
            app = QApplication.instance()
            if app is not None:
                app.setWindowIcon(icon)

        self.bridge = SmokeBridge(self)
        self.channel = QWebChannel(self)
        self.channel.registerObject("smoke", self.bridge)

        self.view = QWebEngineView(self)
        self.page = SmokeWebPage(self.view)
        self.view.setPage(self.page)
        self.page.setWebChannel(self.channel)
        self.page.setBackgroundColor(QColor(COLORS["obsidian"]))

        settings = self.view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.FocusOnNavigationEnabled, True)
        try:
            settings.setAttribute(QWebEngineSettings.WebAttribute.ScrollAnimatorEnabled, True)
        except Exception:
            pass

        self.setCentralWidget(self.view)
        self._place_window()

        index_file = WEB_DIR / "index.html"
        if index_file.exists():
            self.view.load(QUrl.fromLocalFile(str(index_file)))
        else:
            self.view.setHtml(
                f"<body style='background:{COLORS['obsidian']};color:{COLORS['soft_white']};font-family:Segoe UI;padding:40px'>"
                "<h2>SMOKE UI is missing</h2><p>Expected smoke/web/index.html.</p></body>"
            )
        self.bridge.start_background_checks()

    def _place_window(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            self.resize(1320, 860)
            self.setMinimumSize(1040, 680)
            return
        available = screen.availableGeometry()
        width = min(1320, int(available.width() * 0.94))
        height = min(860, int(available.height() * 0.92))
        self.resize(width, height)
        self.setMinimumSize(min(1040, width), min(680, height))
        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        self.move(frame.topLeft())

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self.bridge.is_focus_lock_locked():
            # The X button, Alt+F4 and taskbar Close must not bypass Focus Lock.
            event.ignore()
            try:
                self.page.runJavaScript(
                    "window.__smoke && window.__smoke.notifyCloseBlocked && window.__smoke.notifyCloseBlocked();"
                )
            except Exception:
                pass
            return
        try:
            self.bridge.shutdown()
        except Exception:
            pass
        super().closeEvent(event)
