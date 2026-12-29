"""Persistence and watchdog support for Focus Lock.

While Focus Lock is active the session is saved to a small JSON file in the
data directory. If SMOKE is ended (for example from Task Manager) or the
machine restarts, the next launch restores the lock and the remaining time.

A lightweight watchdog child process is also started while the lock is active.
If the main SMOKE process disappears mid-session it relaunches SMOKE, which
restores the lock automatically.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from smoke.config import DATA_DIR

FOCUS_STATE_PATH = DATA_DIR / "focus_lock.json"
_STATE_FIELDS = ("running", "remaining", "endsAt", "minutes", "savedAt")


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def write_focus_state(payload: object) -> None:
    """Persist an active Focus Lock session, or clear it when inactive."""
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not isinstance(payload, dict) or payload.get("active") is not True:
            try:
                FOCUS_STATE_PATH.unlink()
            except FileNotFoundError:
                pass
            return
        clean = {key: payload.get(key) for key in _STATE_FIELDS}
        clean["active"] = True
        tmp = FOCUS_STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(clean), encoding="utf-8")
        os.replace(tmp, FOCUS_STATE_PATH)
    except Exception:
        pass


def read_focus_state() -> dict:
    """Return the saved active Focus Lock session, or an empty dict."""
    try:
        data = json.loads(FOCUS_STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("active") is True:
            return data
    except Exception:
        pass
    return {}


def focus_state_active(now_ms: float | None = None) -> bool:
    """True when a saved Focus Lock session should still hold the lock."""
    data = read_focus_state()
    if not data:
        return False
    if data.get("running") is True:
        try:
            ends_at = float(data.get("endsAt") or 0)
        except (TypeError, ValueError):
            return False
        now = time.time() * 1000 if now_ms is None else now_ms
        if ends_at <= now:
            return False
    return True


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            kernel32.WaitForSingleObject.restype = ctypes.c_uint32
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_int
            SYNCHRONIZE = 0x00100000
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            WAIT_TIMEOUT = 0x00000102
            handle = kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, 0, int(pid))
            if not handle:
                # 87 = ERROR_INVALID_PARAMETER (no such process); anything else
                # (e.g. access denied) means the process may still exist.
                return ctypes.get_last_error() != 87
            try:
                return kernel32.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            pass
    try:
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def _launch_spec() -> tuple[list[str], Path]:
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return [str(exe)], exe.parent
    python = Path(sys.executable).resolve()
    pythonw = python.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else python
    return [str(launcher), "-m", "smoke"], Path(__file__).resolve().parents[2]


def run_watchdog(parent_pid: int) -> int:
    """Relaunch SMOKE once if the parent dies while Focus Lock is active."""
    if sys.platform != "win32" or _env_flag("SMOKE_NO_WATCHDOG"):
        return 0
    while True:
        if not _pid_alive(parent_pid):
            time.sleep(0.35)
            if focus_state_active():
                try:
                    command, cwd = _launch_spec()
                    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                    )
                    subprocess.Popen(
                        command,
                        cwd=str(cwd),
                        env=os.environ.copy(),
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        close_fds=True,
                        creationflags=flags,
                    )
                except Exception:
                    pass
            return 0
        if not focus_state_active():
            return 0
        time.sleep(0.35)


class FocusWatchdog:
    """Owns the watchdog child process for the current SMOKE process."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None

    def start(self) -> None:
        if sys.platform != "win32" or _env_flag("SMOKE_NO_WATCHDOG"):
            return
        if self._proc is not None and self._proc.poll() is None:
            return
        try:
            if getattr(sys, "frozen", False):
                command = [sys.executable, "--watchdog", str(os.getpid())]
                cwd = Path(sys.executable).resolve().parent
            else:
                launcher, cwd = _launch_spec()
                command = [*launcher, "--watchdog", str(os.getpid())]
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._proc = subprocess.Popen(
                command,
                cwd=str(cwd),
                env=os.environ.copy(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=flags,
            )
        except Exception:
            self._proc = None

    def stop(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=1.5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
