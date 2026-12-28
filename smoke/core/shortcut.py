"""Create a Desktop shortcut for the packaged portable app on first launch.

The portable Windows build is a plain folder (SMOKE.exe + _internal), so there
is no installer to place an icon on the Desktop. This module fills that gap:
when the frozen app starts, it creates ``SMOKE.lnk`` on the user's Desktop once.
It is deliberately best-effort and never blocks or breaks startup.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from smoke.config import APP_NAME, WEB_DIR

SHORTCUT_NAME = f"{APP_NAME}.lnk"
_DESCRIPTION = f"{APP_NAME} — Personal intelligence, running locally"


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def desktop_dir() -> Path | None:
    """Return the user's Desktop folder, honouring OneDrive/redirected desktops.

    ``SMOKE_DESKTOP_DIR`` overrides the destination (used by tests and by anyone
    who wants the shortcut somewhere else).
    """
    override = os.environ.get("SMOKE_DESKTOP_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
        folder_id = _GUID(
            0xB4BFCC3A,
            0xDB2C,
            0x424C,
            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41),
        )
        path_ptr = ctypes.c_wchar_p()
        result = ctypes.windll.shell32.SHGetKnownFolderPath(
            ctypes.byref(folder_id), 0, None, ctypes.byref(path_ptr)
        )
        if result == 0 and path_ptr.value:
            value = Path(path_ptr.value)
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)
            return value
    except Exception:
        pass
    return Path.home() / "Desktop"


def _launch_target() -> tuple[Path, str, Path, Path | None]:
    """Return (target exe, arguments, working dir, icon file) for the shortcut."""
    icon = WEB_DIR / "icon.ico"
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return exe, "", exe.parent, icon if icon.exists() else exe
    # Running from source: point at pythonw -m smoke in the project root.
    python_exe = Path(sys.executable).resolve()
    pythonw = python_exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else python_exe
    project_root = Path(__file__).resolve().parents[2]
    return launcher, "-m smoke", project_root, icon if icon.exists() else launcher


def ensure_desktop_shortcut(desktop: Path | None = None) -> str:
    """Create ``<Desktop>/SMOKE.lnk`` if it does not exist yet.

    Returns one of ``"created"``, ``"exists"``, ``"disabled"``,
    ``"unsupported"`` or ``"failed"``. Never raises.
    """
    if sys.platform != "win32":
        return "unsupported"
    if _env_flag("SMOKE_NO_DESKTOP_SHORTCUT"):
        return "disabled"
    try:
        folder = desktop if desktop is not None else desktop_dir()
        if folder is None:
            return "unsupported"
        shortcut = folder / SHORTCUT_NAME
        if shortcut.exists():
            return "exists"

        target, arguments, workdir, icon = _launch_target()
        folder.mkdir(parents=True, exist_ok=True)

        # WScript.Shell ships with every Windows 10/11 install and writes the
        # real .lnk format without adding a Python COM dependency.
        powershell = shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"
        script = (
            "$ErrorActionPreference = 'Stop'; "
            "$shell = New-Object -ComObject WScript.Shell; "
            "$lnk = $shell.CreateShortcut($env:SMOKE_LNK_PATH); "
            "$lnk.TargetPath = $env:SMOKE_LNK_TARGET; "
            "$lnk.Arguments = $env:SMOKE_LNK_ARGS; "
            "$lnk.WorkingDirectory = $env:SMOKE_LNK_WORKDIR; "
            "$lnk.Description = $env:SMOKE_LNK_DESC; "
            "if ($env:SMOKE_LNK_ICON) { $lnk.IconLocation = $env:SMOKE_LNK_ICON }; "
            "$lnk.Save()"
        )
        env = os.environ.copy()
        env.update(
            {
                "SMOKE_LNK_PATH": str(shortcut),
                "SMOKE_LNK_TARGET": str(target),
                "SMOKE_LNK_ARGS": arguments,
                "SMOKE_LNK_WORKDIR": str(workdir),
                "SMOKE_LNK_DESC": _DESCRIPTION,
                "SMOKE_LNK_ICON": f"{icon},0" if icon else "",
            }
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
        completed = subprocess.run(
            [
                powershell,
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-Command",
                script,
            ],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=False,
            creationflags=creationflags,
        )
        if completed.returncode == 0 and shortcut.exists():
            return "created"
        return "failed"
    except Exception:
        return "failed"


def ensure_shortcut_async() -> None:
    """Kick off shortcut creation in the background (packaged Windows builds only).

    Source checkouts (``python -m smoke``) do not touch the Desktop; set
    ``SMOKE_NO_DESKTOP_SHORTCUT=1`` to opt a packaged build out as well.
    """
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    if _env_flag("SMOKE_NO_DESKTOP_SHORTCUT"):
        return
    threading.Thread(
        target=ensure_desktop_shortcut, name="smoke-desktop-shortcut", daemon=True
    ).start()
