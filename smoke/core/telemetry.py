"""Live system telemetry, honest sampling and lightweight auto-care.

Every value surfaced here comes straight from the operating system:

* CPU is measured from real ``psutil.cpu_times()`` deltas between samples.
* Memory reports both usable RAM (what Windows can allocate) and the
  physically installed total (e.g. 8 GB installed, 5.9 GB usable).
* Storage aggregates every fixed drive/partition instead of only ``C:``.
* Uptime uses the monotonic Windows tick counter (unaffected by clock
  changes), while screen time tracks the current logon session.
* A small care engine keeps rolling averages, validates readings, and
  periodically trims SMOKE's own memory footprint during pressure.
"""

from __future__ import annotations

import ctypes
import gc
import os
import platform
import socket
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone

try:  # psutil is listed in requirements.txt, but degrade gracefully if missing.
    import psutil  # type: ignore
except Exception:  # pragma: no cover - exercised only when psutil is absent
    psutil = None  # type: ignore

_GB = float(1024**3)


@dataclass(frozen=True)
class StatusSnapshot:
    state: str
    timestamp: str


def get_status() -> StatusSnapshot:
    return StatusSnapshot(
        state="ONLINE",
        timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def _format_uptime(seconds: float) -> str:
    total = int(max(0, seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _iso_local(epoch_seconds: float) -> str:
    try:
        return datetime.fromtimestamp(epoch_seconds).astimezone().isoformat(timespec="seconds")
    except Exception:
        return ""


def _pretty_local(iso_value: str) -> str:
    try:
        return datetime.fromisoformat(iso_value).strftime("%d %b %Y %H:%M")
    except Exception:
        return ""


# --------------------------------------------------------------- Windows APIs
def _windows_tick_seconds() -> float | None:
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        return kernel32.GetTickCount64() / 1000.0
    except Exception:
        return None


def _windows_installed_ram_bytes() -> int | None:
    """Physically installed RAM (includes memory reserved by the iGPU)."""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        kilobytes = ctypes.c_ulonglong(0)
        ok = kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kilobytes))
        if ok and kilobytes.value > 0:
            return int(kilobytes.value) * 1024
    except Exception:
        pass
    return None


def _windows_session_seconds() -> float | None:
    """Seconds since the current interactive logon (screen time)."""
    if os.name != "nt":
        return None
    try:
        import ctypes.wintypes as wt

        wtsapi32 = ctypes.windll.wtsapi32

        class _WtsInfo(ctypes.Structure):
            _fields_ = [
                ("State", ctypes.c_int),
                ("SessionId", wt.DWORD),
                ("IncomingBytes", wt.DWORD),
                ("OutgoingBytes", wt.DWORD),
                ("IncomingFrames", wt.DWORD),
                ("OutgoingFrames", wt.DWORD),
                ("IncomingCompressedBytes", wt.DWORD),
                ("OutgoingCompressedBytes", wt.DWORD),
                ("WinStationName", wt.WCHAR * 32),
                ("Domain", wt.WCHAR * 17),
                ("UserName", wt.WCHAR * 21),
                ("ConnectTime", ctypes.c_longlong),
                ("DisconnectTime", ctypes.c_longlong),
                ("LastInputTime", ctypes.c_longlong),
                ("LogonTime", ctypes.c_longlong),
                ("CurrentTime", ctypes.c_longlong),
            ]

        buffer = ctypes.c_void_p()
        size = wt.DWORD()
        ok = wtsapi32.WTSQuerySessionInformationW(
            None, 0xFFFFFFFF, 24, ctypes.byref(buffer), ctypes.byref(size)
        )
        if not ok or not buffer.value:
            return None
        try:
            if size.value < ctypes.sizeof(_WtsInfo):
                return None
            info = ctypes.cast(buffer, ctypes.POINTER(_WtsInfo)).contents
            logon = int(info.LogonTime)
            current = int(info.CurrentTime)
            if logon <= 0 or current <= logon:
                return None
            return (current - logon) / 10_000_000.0
        finally:
            wtsapi32.WTSFreeMemory(buffer)
    except Exception:
        return None


def _windows_session_started() -> float | None:
    """Wall-clock logon timestamp for the current interactive session."""
    if os.name != "nt":
        return None
    try:
        import ctypes.wintypes as wt

        wtsapi32 = ctypes.windll.wtsapi32

        class _WtsInfo(ctypes.Structure):
            _fields_ = [
                ("State", ctypes.c_int),
                ("SessionId", wt.DWORD),
                ("IncomingBytes", wt.DWORD),
                ("OutgoingBytes", wt.DWORD),
                ("IncomingFrames", wt.DWORD),
                ("OutgoingFrames", wt.DWORD),
                ("IncomingCompressedBytes", wt.DWORD),
                ("OutgoingCompressedBytes", wt.DWORD),
                ("WinStationName", wt.WCHAR * 32),
                ("Domain", wt.WCHAR * 17),
                ("UserName", wt.WCHAR * 21),
                ("ConnectTime", ctypes.c_longlong),
                ("DisconnectTime", ctypes.c_longlong),
                ("LastInputTime", ctypes.c_longlong),
                ("LogonTime", ctypes.c_longlong),
                ("CurrentTime", ctypes.c_longlong),
            ]

        buffer = ctypes.c_void_p()
        size = wt.DWORD()
        ok = wtsapi32.WTSQuerySessionInformationW(
            None, 0xFFFFFFFF, 24, ctypes.byref(buffer), ctypes.byref(size)
        )
        if not ok or not buffer.value:
            return None
        try:
            if size.value < ctypes.sizeof(_WtsInfo):
                return None
            info = ctypes.cast(buffer, ctypes.POINTER(_WtsInfo)).contents
            logon = int(info.LogonTime)
            if logon <= 0:
                return None
            return logon / 10_000_000.0 - 11_644_473_600.0
        finally:
            wtsapi32.WTSFreeMemory(buffer)
    except Exception:
        return None


def _trim_own_memory() -> bool:
    """Collect unused Python objects and trim SMOKE's own working set."""
    try:
        gc.collect()
    except Exception:
        pass
    if os.name != "nt":
        return False
    try:
        import ctypes.wintypes as wt

        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.EmptyWorkingSet.argtypes = [ctypes.c_void_p]
        psapi.EmptyWorkingSet.restype = wt.BOOL
        return bool(psapi.EmptyWorkingSet(kernel32.GetCurrentProcess()))
    except Exception:
        return False


# ------------------------------------------------------------------ sampling
def _read_cpu_times() -> tuple[float, float]:
    times = psutil.cpu_times()._asdict()
    idle = float(times.get("idle", 0.0)) + float(times.get("iowait", 0.0))
    total = sum(
        float(times.get(key, 0.0))
        for key in ("user", "nice", "system", "idle", "iowait", "irq", "softirq", "steal", "interrupt", "dpc")
    )
    return total, idle


def _fixed_storage() -> dict:
    """Aggregate all mounted fixed drives into one honest storage figure."""
    drives: list[dict] = []
    total = used = 0.0
    if os.name == "nt":
        try:
            for part in psutil.disk_partitions(all=False):
                opts = (part.opts or "").lower()
                fstype = (part.fstype or "").upper()
                if "fixed" not in opts and fstype not in {"NTFS", "FAT32", "EXFAT", "REFS"}:
                    continue
                if "cdrom" in opts or "removable" in opts:
                    continue
                try:
                    usage = psutil.disk_usage(part.mountpoint)
                except (OSError, PermissionError):
                    continue
                if usage.total <= 0:
                    continue
                label = part.device.rstrip("\\") or part.mountpoint
                drives.append(
                    {
                        "device": label,
                        "mount": part.mountpoint,
                        "total_gb": round(usage.total / _GB, 1),
                        "used_gb": round(usage.used / _GB, 1),
                        "free_gb": round(usage.free / _GB, 1),
                        "percent": round(float(usage.percent), 1),
                    }
                )
                total += usage.total
                used += usage.used
        except Exception:
            drives = []
            total = used = 0.0
    if not drives:
        path = os.environ.get("SystemDrive", "C:") + "\\" if os.name == "nt" else "/"
        usage = psutil.disk_usage(path)
        total, used = float(usage.total), float(usage.used)
        drives.append(
            {
                "device": path,
                "mount": path,
                "total_gb": round(total / _GB, 1),
                "used_gb": round(used / _GB, 1),
                "free_gb": round(float(usage.free) / _GB, 1),
                "percent": round(float(usage.percent), 1),
            }
        )
    total = max(total, 1.0)
    return {
        "percent": round(max(0.0, min(100.0, used / total * 100.0)), 1),
        "used_gb": round(used / _GB, 1),
        "total_gb": round(total / _GB, 1),
        "drives": drives,
    }


class _CareEngine:
    """Small maintenance algorithm driven by real telemetry samples.

    It keeps a bounded history for rolling averages, computes a transparent
    health score, and performs safe self-care on SMOKE itself: garbage
    collection plus trimming its own working set on a routine interval or
    when the machine is under sustained memory/CPU pressure. It never kills
    user processes or deletes user data.
    """

    ROUTINE_INTERVAL = 300.0
    PRESSURE_COOLDOWN = 120.0
    MEMORY_PRESSURE = 88.0
    CPU_PRESSURE = 92.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._history: deque[tuple[float, float, float, float]] = deque(maxlen=90)
        self._cpu_avg: float | None = None
        self._ram_avg: float | None = None
        self._last_routine = time.monotonic()
        self._last_pressure = 0.0
        self._actions = 0
        self._last_action = "Watching system"
        self._last_action_at = ""
        self._health = 100
        self._health_label = "Optimal"

    def observe(self, cpu: float, ram: float, disk: float) -> dict:
        now = time.monotonic()
        with self._lock:
            cpu = max(0.0, min(100.0, float(cpu)))
            ram = max(0.0, min(100.0, float(ram)))
            disk = max(0.0, min(100.0, float(disk)))
            self._history.append((now, cpu, ram, disk))
            self._cpu_avg = cpu if self._cpu_avg is None else self._cpu_avg * 0.7 + cpu * 0.3
            self._ram_avg = ram if self._ram_avg is None else self._ram_avg * 0.7 + ram * 0.3
            self._health = int(
                round(max(0.0, min(100.0, 100.0 - (0.35 * cpu + 0.45 * ram + 0.20 * disk))))
            )
            self._health_label = (
                "Optimal"
                if self._health >= 80
                else "Stable"
                if self._health >= 60
                else "Strained"
                if self._health >= 40
                else "Under pressure"
            )

            action: str | None = None
            if now - self._last_routine >= self.ROUTINE_INTERVAL:
                _trim_own_memory()
                self._last_routine = now
                self._actions += 1
                action = "Routine care · trimmed SMOKE memory"
            elif (ram >= self.MEMORY_PRESSURE or cpu >= self.CPU_PRESSURE) and (
                now - self._last_pressure >= self.PRESSURE_COOLDOWN
            ):
                _trim_own_memory()
                self._last_pressure = now
                self._actions += 1
                action = (
                    "Memory pressure care · trimmed SMOKE memory"
                    if ram >= self.MEMORY_PRESSURE
                    else "High-load care · trimmed SMOKE memory"
                )
            if action:
                self._last_action = action
                self._last_action_at = datetime.now().strftime("%H:%M:%S")

            return {
                "health": self._health,
                "health_label": self._health_label,
                "cpu_avg": round(self._cpu_avg or 0.0, 1),
                "ram_avg": round(self._ram_avg or 0.0, 1),
                "care_actions": self._actions,
                "care_last": self._last_action,
                "care_last_at": self._last_action_at,
                "care_history": len(self._history),
            }


class TelemetryService:
    """Samples CPU, memory, storage and uptime without faking any value."""

    def __init__(self) -> None:
        self.available = psutil is not None
        self._cpu_cores = os.cpu_count() or 0
        self._hostname = socket.gethostname()
        self._system = platform.system() or "Unknown"
        self._release = platform.release()
        self._machine = platform.machine()
        self._lock = threading.RLock()
        self._prev_cpu: tuple[float, float] | None = None
        self._prev_cpu_mono = 0.0
        self._last_cpu = 0.0
        self._started_mono = time.monotonic()
        self._care = _CareEngine()
        if self.available:
            try:
                self._cpu_cores = psutil.cpu_count(logical=True) or self._cpu_cores
                self._prev_cpu = _read_cpu_times()
                self._prev_cpu_mono = time.monotonic()
            except Exception:
                self.available = False

    @property
    def static_info(self) -> dict:
        return {
            "hostname": self._hostname,
            "system": self._system,
            "release": self._release,
            "machine": self._machine,
            "cpu_cores": self._cpu_cores,
            "psutil": self.available,
        }

    def _sample_cpu(self, interval: float | None) -> float:
        now = time.monotonic()
        if self._prev_cpu is None:
            self._prev_cpu = _read_cpu_times()
            self._prev_cpu_mono = now
        elapsed = now - self._prev_cpu_mono
        min_window = 0.2
        if elapsed < min_window:
            # Never report a bogus spike from a tiny delta window. If this is
            # the very first reading wait briefly for a real delta once;
            # otherwise reuse the last calibrated reading.
            if self._last_cpu == 0.0 and interval and interval > 0:
                wait = max(0.05, min(float(interval), min_window))
                time.sleep(wait)
                now = time.monotonic()
            elif self._last_cpu == 0.0 and elapsed < 0.05:
                time.sleep(0.05 - elapsed)
                now = time.monotonic()
            else:
                return self._last_cpu
        total_now, idle_now = _read_cpu_times()
        total_prev, idle_prev = self._prev_cpu
        total_delta = total_now - total_prev
        idle_delta = idle_now - idle_prev
        if total_delta > 0:
            value = 100.0 * (1.0 - max(0.0, min(total_delta, idle_delta)) / total_delta)
        else:
            value = self._last_cpu
        self._prev_cpu = (total_now, idle_now)
        self._prev_cpu_mono = now
        self._last_cpu = round(max(0.0, min(100.0, value)), 1)
        return self._last_cpu

    def sample(self, interval: float | None = None) -> dict:
        data = dict(self.static_info)
        data.update(
            {
                "state": "ONLINE",
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "cpu": 0.0,
                "ram": 0.0,
                "ram_used_gb": 0.0,
                "ram_total_gb": 0.0,
                "ram_usable_gb": 0.0,
                "ram_installed_gb": 0.0,
                "ram_available_gb": 0.0,
                "process_count": 0,
                "uptime_seconds": 0,
                "uptime_label": "--",
                "boot_time": "",
                "screen_seconds": 0,
                "screen_label": "--",
                "screen_started": "",
                "disk": 0.0,
                "disk_used_gb": 0.0,
                "disk_total_gb": 0.0,
                "disk_drives": [],
                "battery": None,
                "health": 100,
                "health_label": "Optimal",
                "care_actions": 0,
                "care_last": "Watching system",
                "care_last_at": "",
            }
        )
        if not self.available:
            data["error"] = "psutil is not installed"
            return data
        try:
            with self._lock:
                data["cpu"] = self._sample_cpu(interval)

                mem = psutil.virtual_memory()
                usable = float(mem.total)
                used = max(0.0, float(mem.total) - float(mem.available))
                installed = _windows_installed_ram_bytes() or int(mem.total)
                data["ram"] = round(max(0.0, min(100.0, used / usable * 100.0)) if usable else 0.0, 1)
                data["ram_used_gb"] = round(used / _GB, 1)
                data["ram_total_gb"] = round(usable / _GB, 1)
                data["ram_usable_gb"] = round(usable / _GB, 1)
                data["ram_installed_gb"] = round(installed / _GB, 1)
                data["ram_available_gb"] = round(float(mem.available) / _GB, 1)

                data["process_count"] = len(psutil.pids())

                # Monotonic uptime on Windows; wall-clock fallback elsewhere.
                tick = _windows_tick_seconds()
                if tick is not None:
                    uptime = tick
                    boot_epoch = time.time() - uptime
                else:
                    boot_epoch = float(psutil.boot_time())
                    uptime = max(0.0, time.time() - boot_epoch)
                data["uptime_seconds"] = int(uptime)
                data["uptime_label"] = _format_uptime(uptime)
                data["boot_time"] = _iso_local(boot_epoch)

                # Screen time: how long the current interactive session has
                # been logged on. Falls back to process uptime elsewhere.
                session_seconds = _windows_session_seconds()
                session_started = _windows_session_started()
                if session_seconds is None:
                    session_started = None
                    try:
                        users = psutil.users()
                        if users:
                            session_started = max(float(u.started) for u in users)
                            session_seconds = max(0.0, time.time() - session_started)
                    except Exception:
                        session_seconds = None
                if session_seconds is None:
                    session_seconds = uptime
                data["screen_seconds"] = int(max(0.0, session_seconds))
                data["screen_label"] = _format_uptime(session_seconds)
                data["screen_started"] = _iso_local(session_started) if session_started else data["boot_time"]

                storage = _fixed_storage()
                data["disk"] = storage["percent"]
                data["disk_used_gb"] = storage["used_gb"]
                data["disk_total_gb"] = storage["total_gb"]
                data["disk_drives"] = storage["drives"]

                battery = psutil.sensors_battery()
                if battery is not None:
                    data["battery"] = {
                        "percent": round(float(battery.percent), 0),
                        "plugged": bool(battery.power_plugged),
                    }

                data.update(self._care.observe(data["cpu"], data["ram"], data["disk"]))
        except Exception as exc:  # keep the UI alive even if a sensor fails
            data["error"] = str(exc)
        return data

    def summary(self) -> str:
        data = self.sample()
        if not self.available or data.get("error"):
            return "System telemetry is unavailable right now (install psutil to enable it)."
        drives = ", ".join(str(item["device"]) for item in data.get("disk_drives", []))
        booted = _pretty_local(data.get("boot_time", ""))
        screen_since = _pretty_local(data.get("screen_started", ""))
        installed = data.get("ram_installed_gb") or 0.0
        usable = data.get("ram_total_gb") or 0.0
        ram_extra = f", {installed:.1f} GB installed" if installed > usable + 0.05 else ""
        lines = [
            f"CPU: {data['cpu']:.1f}% across {data['cpu_cores']} logical cores",
            f"Memory (RAM): {data['ram']:.1f}% — {data['ram_used_gb']} / {usable} GB usable{ram_extra}",
            f"Disk (storage): {data['disk']:.1f}% — {data['disk_used_gb']} / {data['disk_total_gb']} GB"
            + (f" across {drives}" if drives else ""),
            f"Processes: {data['process_count']}",
            f"Uptime (since boot): {data['uptime_label']}" + (f" — booted {booted}" if booted else ""),
            f"Screen time (this session): {data['screen_label']}"
            + (f" — since {screen_since}" if screen_since else ""),
            f"System health: {data['health']}% — {data['health_label']} · Auto-care: {data['care_last']}",
            f"Machine: {data['hostname']} ({data['system']} {data['release']})",
        ]
        return "\n".join(lines)


_shared_service: TelemetryService | None = None


def get_telemetry(interval: float | None = 0.1) -> dict:
    global _shared_service
    if _shared_service is None:
        _shared_service = TelemetryService()
    return _shared_service.sample(interval=interval)
