"""Main window: a Qt shell hosting the SMOKE web UI in Qt WebEngine."""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow

from smoke.config import APP_NAME, COLORS, WEB_DIR
from smoke.core.shortcut_guard import ShortcutGuard, task_manager_window_open
from smoke.ui.bridge import SmokeBridge


def focus_guard_enabled() -> bool:
    """Host-level topmost/focus-reclaim guard (disable for UI automation)."""
    return os.environ.get("SMOKE_NO_FOCUS_GUARD", "").strip().lower() not in {"1", "true", "yes", "on"}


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
        self._allowed_window_state = self.windowState() & (
            Qt.WindowMinimized | Qt.WindowMaximized | Qt.WindowFullScreen
        )
        self._restoring_window_state = False
        self._restore_pending = False
        self._input_guard = ShortcutGuard()
        self._reclaim_timer = QTimer(self)
        self._reclaim_timer.setInterval(600)
        self._reclaim_timer.timeout.connect(self._reclaim_focus)
        self.bridge.focusLockChanged.connect(self._on_focus_lock_changed)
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
        if self.bridge.is_focus_lock_locked():
            self._on_focus_lock_changed(True)

    # ------------------------------------------------ Focus Lock window guard
    def _set_topmost(self, topmost: bool) -> None:
        """Keep SMOKE above other windows while Focus Lock is active."""
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.windll.user32
                user32.SetWindowPos.argtypes = [
                    wintypes.HWND,
                    wintypes.HWND,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    wintypes.UINT,
                ]
                user32.SetWindowPos.restype = wintypes.BOOL
                user32.SetWindowPos(
                    wintypes.HWND(int(self.winId())),
                    wintypes.HWND(-1 if topmost else -2),
                    0,
                    0,
                    0,
                    0,
                    0x0001 | 0x0002 | 0x0010,  # NOSIZE | NOMOVE | NOACTIVATE
                )
                return
            except Exception:
                pass
        if bool(self.windowFlags() & Qt.WindowStaysOnTopHint) != topmost:
            visible = self.isVisible()
            self.setWindowFlag(Qt.WindowStaysOnTopHint, topmost)
            if visible:
                self.show()

    def _send_to_back(self) -> None:
        """Get out of Task Manager's way without changing focus."""
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.windll.user32
                user32.SetWindowPos.argtypes = [
                    wintypes.HWND,
                    wintypes.HWND,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    wintypes.UINT,
                ]
                user32.SetWindowPos.restype = wintypes.BOOL
                user32.SetWindowPos(
                    wintypes.HWND(int(self.winId())),
                    wintypes.HWND(1),  # HWND_BOTTOM
                    0,
                    0,
                    0,
                    0,
                    0x0001 | 0x0002 | 0x0010,  # NOSIZE | NOMOVE | NOACTIVATE
                )
                return
            except Exception:
                pass
        try:
            self.lower()
        except Exception:
            pass

    def _is_actually_active(self) -> bool:
        """Ask Windows who really owns the foreground, not Qt's cached state."""
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.windll.user32
                user32.GetForegroundWindow.restype = wintypes.HWND
                user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
                user32.GetWindowThreadProcessId.restype = wintypes.DWORD
                foreground = user32.GetForegroundWindow()
                if not foreground:
                    return False
                if int(foreground) == int(self.winId()):
                    return True
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(foreground, ctypes.byref(pid))
                return int(pid.value) == os.getpid()
            except Exception:
                pass
        return self.isActiveWindow()

    def _force_foreground(self) -> None:
        """Bring SMOKE back to the foreground after a task/app switch."""
        self.raise_()
        self.activateWindow()
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            user32.GetForegroundWindow.restype = wintypes.HWND
            user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            user32.GetWindowThreadProcessId.restype = wintypes.DWORD
            user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
            user32.AttachThreadInput.restype = wintypes.BOOL
            user32.BringWindowToTop.argtypes = [wintypes.HWND]
            user32.BringWindowToTop.restype = wintypes.BOOL
            user32.SetForegroundWindow.argtypes = [wintypes.HWND]
            user32.SetForegroundWindow.restype = wintypes.BOOL
            kernel32.GetCurrentThreadId.restype = wintypes.DWORD

            hwnd = int(self.winId())
            foreground = user32.GetForegroundWindow()
            if foreground and int(foreground) == hwnd:
                return
            current_tid = kernel32.GetCurrentThreadId()
            foreground_pid = wintypes.DWORD(0)
            foreground_tid = (
                user32.GetWindowThreadProcessId(foreground, ctypes.byref(foreground_pid))
                if foreground
                else 0
            )
            attached = False
            if foreground_tid and foreground_tid != current_tid:
                attached = bool(user32.AttachThreadInput(current_tid, foreground_tid, True))
            try:
                user32.BringWindowToTop(wintypes.HWND(hwnd))
                user32.SetForegroundWindow(wintypes.HWND(hwnd))
            finally:
                if attached:
                    user32.AttachThreadInput(current_tid, foreground_tid, False)
        except Exception:
            pass

    def _on_focus_lock_changed(self, locked: bool) -> None:
        if not focus_guard_enabled():
            self._reclaim_timer.stop()
            self._input_guard.stop()
            return
        self._set_topmost(bool(locked))
        if locked:
            try:
                self._input_guard.start(int(self.winId()))
            except Exception:
                pass
            if not self._reclaim_timer.isActive():
                self._reclaim_timer.start()
            QTimer.singleShot(0, self._reclaim_focus)
        else:
            self._input_guard.stop()
            self._reclaim_timer.stop()

    def _reclaim_focus(self) -> None:
        if not self.bridge.is_focus_lock_locked() or not focus_guard_enabled():
            self._reclaim_timer.stop()
            self._input_guard.stop()
            return
        if not self.isVisible():
            return
        active = self._is_actually_active()
        relevant = Qt.WindowMinimized | Qt.WindowMaximized | Qt.WindowFullScreen
        if (self.windowState() & relevant) != self._allowed_window_state:
            if not self._restore_pending and not self._restoring_window_state:
                self._restore_pending = True
                QTimer.singleShot(0, self._restore_allowed_window_state)
        if task_manager_window_open():
            # Task Manager is deliberately usable to end SMOKE if needed:
            # drop topmost and do not steal its focus while it is open.
            self._set_topmost(False)
            if not active:
                self._send_to_back()
            return
        self._set_topmost(True)
        if not active and not (self.windowState() & Qt.WindowMinimized):
            self._force_foreground()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        if self.bridge.is_focus_lock_locked() and focus_guard_enabled():
            self._set_topmost(True)
            try:
                self._input_guard.start(int(self.winId()))
            except Exception:
                pass
            QTimer.singleShot(0, self._reclaim_focus)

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

    def _notify_window_action_blocked(self) -> None:
        try:
            self.page.runJavaScript(
                "window.__smoke && window.__smoke.notifyWindowActionBlocked && "
                "window.__smoke.notifyWindowActionBlocked();"
            )
        except Exception:
            pass

    def nativeEvent(self, eventType, message):  # type: ignore[override]
        # Swallow the title-bar minimize/maximize/restore system commands while
        # Focus Lock is active so the buttons do nothing (no flicker).
        if sys.platform == "win32" and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                if self.bridge.is_focus_lock_locked():
                    import ctypes
                    from ctypes import wintypes

                    msg = wintypes.MSG.from_address(int(message))
                    if msg.message == 0x0112 and (msg.wParam & 0xFFF0) in (0xF020, 0xF030, 0xF120):
                        self._notify_window_action_blocked()
                        return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def changeEvent(self, event) -> None:  # type: ignore[override]
        if (
            event.type() == QEvent.Type.ActivationChange
            and self.bridge.is_focus_lock_locked()
            and self.isVisible()
            and not self.isActiveWindow()
        ):
            # Switching to another app/window: pull SMOKE back to the front.
            QTimer.singleShot(90, self._reclaim_focus)
        if event.type() == QEvent.Type.WindowStateChange and not self._restoring_window_state:
            relevant = Qt.WindowMinimized | Qt.WindowMaximized | Qt.WindowFullScreen
            current = self.windowState() & relevant
            if not self.bridge.is_focus_lock_locked():
                self._allowed_window_state = current
            elif current != self._allowed_window_state:
                # Fallback for minimize/maximize/snap paths that do not go
                # through WM_SYSCOMMAND: snap the window back to the state it
                # had when Focus Lock started, after Windows finishes its own
                # transition.
                if not self._restore_pending:
                    self._restore_pending = True
                    QTimer.singleShot(0, self._restore_allowed_window_state)
                self._notify_window_action_blocked()
        super().changeEvent(event)

    def _restore_allowed_window_state(self) -> None:
        self._restore_pending = False
        if not self.bridge.is_focus_lock_locked():
            return
        relevant = Qt.WindowMinimized | Qt.WindowMaximized | Qt.WindowFullScreen
        if (self.windowState() & relevant) == self._allowed_window_state:
            return
        self._restoring_window_state = True
        try:
            if self._allowed_window_state & Qt.WindowFullScreen:
                self.showFullScreen()
            elif self._allowed_window_state & Qt.WindowMaximized:
                self.showMaximized()
            else:
                self.showNormal()
        finally:
            self._restoring_window_state = False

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
        try:
            self._input_guard.stop()
        except Exception:
            pass
        super().closeEvent(event)
