"""Input guard for Focus Lock (Windows only).

While a focus session is locked, a low-level keyboard hook swallows the
shortcuts that would otherwise leave SMOKE or change the desktop:

- the left and right Windows keys and every key held with them
  (Start menu, Win+D, Win+Tab, Win+Ctrl+D / Win+Ctrl+Arrows for virtual
  desktops, Win+L, Win+E, Win+R, Win+Shift+S, ...)
- Alt+Tab / Alt+Shift+Tab / Ctrl+Alt+Tab
- Alt+Esc, Alt+F4, Alt+Space and Ctrl+Esc

A low-level mouse hook also swallows mouse clicks that land outside SMOKE's
own windows (taskbar, desktop, other apps). Clicks inside Task Manager are
allowed, and Ctrl+Shift+Esc is deliberately left alone so Task Manager stays
usable to end SMOKE if needed. Ctrl+Alt+Del is handled by Windows' secure
attention sequence and cannot be intercepted by a user-mode app.

The hooks only exist while Focus Lock is active and never store or inspect
typed text beyond the virtual-key code.
"""

from __future__ import annotations

import os
import sys
import threading

# Extra info tag on the Alt tap SMOKE itself sends to release Windows'
# foreground lock; the guard lets that synthetic event through.
NUDGE_MARK = 0x534D4F4B  # "SMOK"

_IS_WINDOWS = sys.platform == "win32"


def guard_enabled() -> bool:
    """Host-level input guard (disabled together with focus guard for automation)."""
    return os.environ.get("SMOKE_NO_FOCUS_GUARD", "").strip().lower() not in {
        "1",
        "true",
        "yes",
        "on",
    }


def _process_image_name(pid: int) -> str:
    """Return the lower-case executable name for a PID, or '' if unknown."""
    if not _IS_WINDOWS or pid <= 0:
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        # PROCESS_QUERY_LIMITED_INFORMATION
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(520)
            buffer = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return os.path.basename(buffer.value).lower()
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass
    return ""


def _window_pid(hwnd: int) -> int:
    if not _IS_WINDOWS or not hwnd:
        return 0
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(wintypes.HWND(int(hwnd)), ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


def task_manager_window_open() -> bool:
    """True while a visible, non-minimized Task Manager window exists."""
    if not _IS_WINDOWS:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int

        names: dict[int, str] = {}

        def is_taskmgr(pid: int) -> bool:
            if pid <= 0:
                return False
            if pid not in names:
                names[pid] = _process_image_name(pid)
            return names[pid] == "taskmgr.exe"

        foreground = user32.GetForegroundWindow()
        if foreground and is_taskmgr(_window_pid(int(foreground))):
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL

        found = False

        def _callback(hwnd, _lparam):
            nonlocal found
            try:
                if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                    return True
                if user32.GetWindowTextLengthW(hwnd) <= 0:
                    return True
                if is_taskmgr(_window_pid(int(hwnd))):
                    found = True
                    return False
            except Exception:
                pass
            return True

        callback = WNDENUMPROC(_callback)
        user32.EnumWindows(callback, 0)
        return found
    except Exception:
        return False


class ShortcutGuard:
    """Installs / removes the Focus Lock input hooks on a worker thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._stop_event = threading.Event()
        self._window_handle = 0

    def start(self, window_handle: int | None = None) -> None:
        if not _IS_WINDOWS or not guard_enabled():
            return
        with self._lock:
            if window_handle:
                self._window_handle = int(window_handle)
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run, name="smoke-shortcut-guard", daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            thread = self._thread
            tid = self._thread_id
            self._thread = None
            self._thread_id = 0
        self._stop_event.set()
        if thread is None or not thread.is_alive():
            return
        if tid and _IS_WINDOWS:
            try:
                import ctypes
                from ctypes import wintypes

                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.PostThreadMessageW.argtypes = [
                    wintypes.DWORD,
                    wintypes.UINT,
                    wintypes.WPARAM,
                    wintypes.LPARAM,
                ]
                user32.PostThreadMessageW.restype = wintypes.BOOL
                user32.PostThreadMessageW(wintypes.DWORD(tid), 0x0012, 0, 0)  # WM_QUIT
            except Exception:
                pass
        thread.join(timeout=2.0)

    def is_running(self) -> bool:
        with self._lock:
            return (
                self._thread is not None
                and self._thread.is_alive()
                and self._thread_id != 0
            )

    # ------------------------------------------------------------ worker side
    def _run(self) -> None:
        if not _IS_WINDOWS:
            return
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        except Exception:
            return

        hooks: list[int] = []
        try:
            WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
            HC_ACTION = 0
            WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101
            WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0104, 0x0105
            VK_TAB, VK_ESCAPE, VK_SPACE, VK_F4, VK_SLEEP = 0x09, 0x1B, 0x20, 0x73, 0x5F
            VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12
            VK_LWIN, VK_RWIN = 0x5B, 0x5C
            VK_LSHIFT, VK_RSHIFT = 0xA0, 0xA1
            VK_LCONTROL, VK_RCONTROL = 0xA2, 0xA3
            VK_LMENU, VK_RMENU = 0xA4, 0xA5
            BUTTON_DOWN_EVENTS = {0x0201, 0x0204, 0x0207, 0x020B}
            GA_ROOT = 2

            class KBDLLHOOKSTRUCT(ctypes.Structure):
                _fields_ = [
                    ("vkCode", wintypes.DWORD),
                    ("scanCode", wintypes.DWORD),
                    ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t),
                ]

            class MSLLHOOKSTRUCT(ctypes.Structure):
                _fields_ = [
                    ("pt", wintypes.POINT),
                    ("mouseData", wintypes.DWORD),
                    ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t),
                ]

            LRESULT = ctypes.c_ssize_t
            HOOKPROC = ctypes.WINFUNCTYPE(
                LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
            )

            user32.CallNextHookEx.argtypes = [
                wintypes.HHOOK,
                ctypes.c_int,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            user32.CallNextHookEx.restype = LRESULT
            user32.SetWindowsHookExW.argtypes = [
                ctypes.c_int,
                HOOKPROC,
                wintypes.HMODULE,
                wintypes.DWORD,
            ]
            user32.SetWindowsHookExW.restype = wintypes.HHOOK
            user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
            user32.UnhookWindowsHookEx.restype = wintypes.BOOL
            user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
            user32.GetAsyncKeyState.restype = ctypes.c_short
            user32.GetMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG),
                wintypes.HWND,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user32.GetMessageW.restype = ctypes.c_int
            user32.PeekMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG),
                wintypes.HWND,
                wintypes.UINT,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user32.PeekMessageW.restype = wintypes.BOOL
            user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.WindowFromPoint.argtypes = [wintypes.POINT]
            user32.WindowFromPoint.restype = wintypes.HWND
            user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            user32.GetAncestor.restype = wintypes.HWND
            user32.GetWindowThreadProcessId.argtypes = [
                wintypes.HWND,
                ctypes.POINTER(wintypes.DWORD),
            ]
            user32.GetWindowThreadProcessId.restype = wintypes.DWORD
            user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            user32.GetWindowRect.restype = wintypes.BOOL
            kernel32.GetCurrentThreadId.argtypes = []
            kernel32.GetCurrentThreadId.restype = wintypes.DWORD
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE

            own_pid = os.getpid()
            kb_state = {"win": False, "alt": False, "ctrl": False, "shift": False}

            def is_down(vk: int) -> bool:
                return bool(user32.GetAsyncKeyState(vk) & 0x8000)

            def alt_down() -> bool:
                return kb_state["alt"] or is_down(VK_MENU)

            def ctrl_down() -> bool:
                return kb_state["ctrl"] or is_down(VK_CONTROL)

            def shift_down() -> bool:
                return kb_state["shift"] or is_down(VK_SHIFT)

            def should_block(vk: int, down: bool) -> bool:
                if vk in (VK_LWIN, VK_RWIN):
                    kb_state["win"] = down
                    return True
                if kb_state["win"]:
                    # Any key held with a Windows key is swallowed too:
                    # Win+D, Win+L, Win+R, Win+Tab, Win+Ctrl+D/Arrows...
                    return True
                if vk in (VK_MENU, VK_LMENU, VK_RMENU):
                    kb_state["alt"] = down
                    return False
                if vk in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL):
                    kb_state["ctrl"] = down
                    return False
                if vk in (VK_SHIFT, VK_LSHIFT, VK_RSHIFT):
                    kb_state["shift"] = down
                    return False
                if vk == VK_TAB and alt_down():
                    return True  # Alt+Tab, Alt+Shift+Tab, Ctrl+Alt+Tab
                if vk == VK_ESCAPE and (
                    alt_down() or (ctrl_down() and not shift_down())
                ):
                    # Alt+Esc and Ctrl+Esc, but never Ctrl+Shift+Esc (Task Manager).
                    return True
                if vk == VK_F4 and alt_down():
                    return True  # Alt+F4
                if vk == VK_SPACE and alt_down():
                    return True  # Alt+Space (window menu)
                if (
                    vk == VK_SLEEP
                    or 0xA6 <= vk <= 0xAC  # hardware browser keys
                    or 0xB4 <= vk <= 0xB7  # launch mail / media select / app keys
                ):
                    return True
                return False

            def kb_proc(n_code, w_param, l_param):
                try:
                    if n_code == HC_ACTION and not self._stop_event.is_set():
                        kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                        # Let SMOKE's own tagged Alt tap through; every other
                        # event (real or injected) is filtered by the same rules.
                        if kb.dwExtraInfo != NUDGE_MARK:
                            down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                            up = w_param in (WM_KEYUP, WM_SYSKEYUP)
                            if (down or up) and should_block(int(kb.vkCode), down):
                                return 1
                except Exception:
                    pass
                return user32.CallNextHookEx(None, n_code, w_param, l_param)

            def window_pid(hwnd: int) -> int:
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
                return int(pid.value)

            def mouse_allowed(x: int, y: int) -> bool:
                """Clicks are allowed on SMOKE itself and on Task Manager."""
                try:
                    hwnd = user32.WindowFromPoint(wintypes.POINT(x, y))
                except Exception:
                    hwnd = None
                if hwnd:
                    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
                    target = int(root)
                    if target:
                        pid = window_pid(target)
                        if pid == own_pid:
                            return True
                        if pid and _process_image_name(pid) == "taskmgr.exe":
                            return True
                smoke_hwnd = int(self._window_handle)
                if smoke_hwnd:
                    rect = wintypes.RECT()
                    if user32.GetWindowRect(wintypes.HWND(smoke_hwnd), ctypes.byref(rect)):
                        if rect.left <= x < rect.right and rect.top <= y < rect.bottom:
                            return True
                return False

            def mouse_proc(n_code, w_param, l_param):
                try:
                    if (
                        n_code == HC_ACTION
                        and w_param in BUTTON_DOWN_EVENTS
                        and not self._stop_event.is_set()
                    ):
                        ms = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                        if ms.dwExtraInfo != NUDGE_MARK and not mouse_allowed(
                            int(ms.pt.x), int(ms.pt.y)
                        ):
                            return 1
                except Exception:
                    pass
                return user32.CallNextHookEx(None, n_code, w_param, l_param)

            kb_callback = HOOKPROC(kb_proc)
            mouse_callback = HOOKPROC(mouse_proc)
            msg = wintypes.MSG()
            # Make sure this thread owns a message queue before publishing its
            # id, so a WM_QUIT posted by stop() can never be lost.
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            with self._lock:
                if self._stop_event.is_set():
                    return
                self._thread_id = int(kernel32.GetCurrentThreadId())

            module = kernel32.GetModuleHandleW(None)
            kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kb_callback, module, 0)
            if kb_hook:
                hooks.append(int(kb_hook))
            mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse_callback, module, 0)
            if mouse_hook:
                hooks.append(int(mouse_hook))
            if not hooks:
                return

            while not self._stop_event.is_set():
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            pass
        finally:
            for hook in hooks:
                try:
                    user32.UnhookWindowsHookEx(wintypes.HHOOK(hook))
                except Exception:
                    pass
            with self._lock:
                if threading.current_thread() is self._thread:
                    self._thread_id = 0


