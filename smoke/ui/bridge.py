"""Qt <-> JavaScript bridge exposed to the web UI over QWebChannel."""

from __future__ import annotations

import getpass
import json
import os
import platform
import socket
import threading

from PySide6.QtCore import QObject, QTimer, Slot, Signal

from smoke.config import APP_NAME, APP_TAGLINE, APP_VERSION, DATA_DIR
from smoke.core.assistant import Assistant
from smoke.core.focus_lock import (
    FocusWatchdog,
    focus_state_active,
    read_focus_state,
    write_focus_state,
)
from smoke.core.telemetry import TelemetryService
from smoke.database.store import Store


def _dumps(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def _display_name(raw: str) -> str:
    parts = [part for part in raw.replace("_", " ").replace(".", " ").split() if part]
    if not parts:
        return "Friend"
    if raw.isupper():  # e.g. Windows' "USER" -> "User"
        return " ".join(part[:1].upper() + part[1:].lower() for part in parts[:2])
    return " ".join(part[:1].upper() + part[1:] for part in parts[:2])


class SmokeBridge(QObject):
    replyReady = Signal(str, str, str)          # request_id, reply, meta_json
    telemetryUpdated = Signal(str)              # telemetry_json
    modelStatusChanged = Signal(str)            # status_json
    dataChanged = Signal(str)                   # "tasks" | "notes" | "messages"
    focusLockChanged = Signal(bool)             # host-level lock state

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store = Store()
        self.telemetry = TelemetryService()
        self.assistant = Assistant(self.store, self.telemetry)
        self._first_telemetry = True
        self._model_check_busy = False
        self._closing = False
        # If a Focus Lock session was saved before the app closed (or was
        # ended), hold the host lock from the very first moment on startup.
        self._focus_lock_locked = focus_state_active()
        self._focus_watchdog = FocusWatchdog()
        if self._focus_lock_locked:
            self._focus_watchdog.start()

        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(2000)
        self._telemetry_timer.timeout.connect(self._emit_telemetry)

        self._model_timer = QTimer(self)
        self._model_timer.setInterval(15000)
        self._model_timer.timeout.connect(self.refresh_model_status)

        self._care_timer = QTimer(self)
        self._care_timer.setInterval(300000)
        self._care_timer.timeout.connect(self._maintain_store)

    # ----------------------------------------------------------- lifecycle
    def start_background_checks(self) -> None:
        self.refresh_model_status()
        self._telemetry_timer.start()
        self._model_timer.start()
        self._care_timer.start()
        QTimer.singleShot(40, self._emit_telemetry)

    def shutdown(self) -> None:
        self._closing = True
        self._focus_watchdog.stop()
        self._telemetry_timer.stop()
        self._model_timer.stop()
        self._care_timer.stop()

    # ----------------------------------------------------------- Focus Lock
    @Slot(bool)
    def set_focus_lock_locked(self, locked: bool) -> None:
        """Mirror the UI's Focus Lock state so the window can refuse to close."""
        locked = bool(locked)
        if locked == self._focus_lock_locked:
            if locked:
                # Idempotent: restarts the watchdog if it ever went away.
                self._focus_watchdog.start()
            return
        self._focus_lock_locked = locked
        if locked:
            self._focus_watchdog.start()
        else:
            self._focus_watchdog.stop()
        self.focusLockChanged.emit(locked)

    def is_focus_lock_locked(self) -> bool:
        return self._focus_lock_locked

    @Slot(str)
    def save_focus_state(self, payload_json: str) -> None:
        """Persist (or clear) the active Focus Lock session to disk."""
        try:
            payload = json.loads(payload_json)
        except Exception:
            payload = None
        write_focus_state(payload)

    @Slot(result=str)
    def get_focus_state(self) -> str:
        """Return the saved active Focus Lock session, if any."""
        try:
            return _dumps(read_focus_state())
        except Exception:
            return _dumps({})

    def _maintain_store(self) -> None:
        if self._closing:
            return
        try:
            self.store.maintain()
        except Exception:
            pass

    # -------------------------------------------------------------- profile
    @Slot(result=str)
    def get_profile(self) -> str:
        raw_user = os.environ.get("SMOKE_USER_NAME", "").strip() or getpass.getuser() or "Friend"
        name = _display_name(raw_user)
        initials = "".join(part[0].upper() for part in name.split()[:2]) or "S"
        return _dumps(
            {
                "name": name,
                "initials": initials,
                "hostname": socket.gethostname(),
                "system": platform.system(),
                "release": platform.release(),
                "app_name": APP_NAME,
                "tagline": APP_TAGLINE,
                "version": APP_VERSION,
                "data_dir": str(DATA_DIR),
            }
        )

    # ---------------------------------------------------------------- tasks
    @Slot(result=str)
    def get_tasks(self) -> str:
        try:
            return _dumps({"ok": True, "tasks": self.store.list_tasks()})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc), "tasks": []})

    @Slot(str, result=str)
    def add_task(self, title: str) -> str:
        try:
            task = self.store.add_task(title)
            self.dataChanged.emit("tasks")
            return _dumps({"ok": True, "task": task})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc)})

    @Slot(int, result=str)
    def toggle_task(self, task_id: int) -> str:
        try:
            task = self.store.toggle_task(task_id)
            if task is None:
                return _dumps({"ok": False, "error": f"Task #{task_id} was not found."})
            self.dataChanged.emit("tasks")
            return _dumps({"ok": True, "task": task})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc)})

    @Slot(int, result=str)
    def delete_task(self, task_id: int) -> str:
        try:
            if not self.store.delete_task(task_id):
                return _dumps({"ok": False, "error": f"Task #{task_id} was not found."})
            self.dataChanged.emit("tasks")
            return _dumps({"ok": True})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc)})

    @Slot(result=str)
    def clear_completed(self) -> str:
        try:
            removed = self.store.clear_completed()
            if removed:
                self.dataChanged.emit("tasks")
            return _dumps({"ok": True, "removed": removed})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc)})

    # ---------------------------------------------------------------- notes
    @Slot(result=str)
    def get_notes(self) -> str:
        try:
            return _dumps({"ok": True, "notes": self.store.list_notes()})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc), "notes": []})

    @Slot(str, str, result=str)
    def add_note(self, title: str, body: str) -> str:
        try:
            note = self.store.add_note(title, body)
            self.dataChanged.emit("notes")
            return _dumps({"ok": True, "note": note})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc)})

    @Slot(int, result=str)
    def delete_note(self, note_id: int) -> str:
        try:
            if not self.store.delete_note(note_id):
                return _dumps({"ok": False, "error": f"Note #{note_id} was not found."})
            self.dataChanged.emit("notes")
            return _dumps({"ok": True})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc)})

    # ------------------------------------------------------------- messages
    @Slot(result=str)
    def get_messages(self) -> str:
        try:
            return _dumps({"ok": True, "messages": self.store.list_messages(80)})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc), "messages": []})

    @Slot(result=str)
    def clear_messages(self) -> str:
        try:
            removed = self.store.clear_messages()
            self.dataChanged.emit("messages")
            return _dumps({"ok": True, "removed": removed})
        except Exception as exc:
            return _dumps({"ok": False, "error": str(exc)})

    @Slot(str, str)
    def send_message(self, text: str, request_id: str) -> None:
        message = (text or "").strip()
        if not message:
            return
        if len(message) > 4000:
            meta = {"source": "builtin", "changed": []}
            self.replyReady.emit(
                request_id,
                "That message is over 4,000 characters. Please shorten it and try again.",
                _dumps(meta),
            )
            return
        try:
            history = [
                {"role": item["role"], "content": item["content"]}
                for item in self.store.list_messages(12)
            ]
            self.store.add_message("user", message)
        except Exception as exc:
            self.replyReady.emit(
                request_id,
                f"I couldn't save that message: {exc}",
                _dumps({"source": "builtin", "changed": []}),
            )
            return
        thread = threading.Thread(
            target=self._reply_worker,
            args=(request_id, message, history),
            daemon=True,
            name="smoke-reply",
        )
        thread.start()

    def _reply_worker(self, request_id: str, message: str, history: list[dict]) -> None:
        try:
            reply, meta = self.assistant.handle(message, history=history)
        except Exception as exc:  # never leave the UI stuck on "thinking"
            reply = f"Something went wrong while handling that: {exc}"
            meta = {"source": "builtin", "changed": []}
        if self._closing:
            return
        source = str(meta.get("source", "builtin"))
        try:
            self.store.add_message("assistant", reply, source)
        except Exception:
            pass
        for domain in meta.get("changed") or []:
            self.dataChanged.emit(str(domain))
        model_status = meta.get("model_status")
        if isinstance(model_status, dict):
            self.modelStatusChanged.emit(_dumps(model_status))
        meta["changed"] = [str(d) for d in (meta.get("changed") or [])]
        self.replyReady.emit(request_id, reply, _dumps(meta))

    # ------------------------------------------------------------ telemetry
    def _emit_telemetry(self) -> None:
        try:
            self.telemetryUpdated.emit(_dumps(self.telemetry.sample(interval=None)))
        except Exception:
            pass

    @Slot(result=str)
    def get_telemetry(self) -> str:
        try:
            interval = 0.05 if self._first_telemetry else None
            self._first_telemetry = False
            return _dumps(self.telemetry.sample(interval=interval))
        except Exception as exc:
            return _dumps({"error": str(exc), "state": "ONLINE"})

    # ----------------------------------------------------------- model info
    @Slot(result=str)
    def get_model_status(self) -> str:
        try:
            return _dumps(self.assistant.ollama.status())
        except Exception as exc:
            return _dumps({"connected": False, "available": False, "detail": str(exc)})

    @Slot()
    def refresh_model_status(self) -> None:
        if self._model_check_busy:
            return
        self._model_check_busy = True
        thread = threading.Thread(target=self._model_check_worker, daemon=True, name="smoke-model-check")
        thread.start()

    def _model_check_worker(self) -> None:
        try:
            info = self.assistant.ollama.status(force=True)
            if not self._closing:
                self.modelStatusChanged.emit(_dumps(info))
        except Exception:
            pass
        finally:
            self._model_check_busy = False
