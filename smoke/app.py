import argparse
import sys

from smoke.config import APP_NAME, APP_TAGLINE, APP_VERSION
from smoke.core.assistant import Assistant
from smoke.core.telemetry import TelemetryService
from smoke.database.store import Store


def _print_tasks(store: Store) -> None:
    tasks = store.list_tasks()
    if not tasks:
        print("No tasks yet. Add one with: add Buy milk")
        return
    for task in sorted(tasks, key=lambda t: (t["done"], t["id"])):
        status = "x" if task["done"] else " "
        print(f"[{status}] #{task['id']}: {task['title']}")


def _print_notes(store: Store) -> None:
    notes = store.list_notes()
    if not notes:
        print("No notes yet. Save one with: note Buy batteries for the sensor")
        return
    for note in notes:
        print(f"#{note['id']} — {note['title']}")
        if note["body"] and note["body"].strip() != note["title"].strip():
            for line in note["body"].splitlines():
                print(f"    {line}")


def run_text() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    store = Store()
    telemetry = TelemetryService()
    assistant = Assistant(store, telemetry)
    print(f"{APP_NAME} v{APP_VERSION} — {APP_TAGLINE}")
    print("Text mode is ready. Type 'help' for commands, 'exit' to quit.")

    while True:
        try:
            raw = input("smoke> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nShutting down.")
            break
        if not raw:
            continue
        if raw in {"quit", "exit"}:
            break
        command, _, argument = raw.partition(" ")
        command = command.lower()
        argument = argument.strip()

        if command in {"help", "?"}:
            print("Commands:")
            print("  help                         show this help")
            print("  tasks                        list tasks")
            print("  add <task>                   add a task")
            print("  done <id>                    mark a task complete")
            print("  undo <id>                    mark a task as open again")
            print("  del <id>                     delete a task")
            print("  clear                        remove completed tasks")
            print("  notes                        list notes")
            print("  note <text>                  save a quick note")
            print("  delnote <id>                 delete a note")
            print("  status                       live system telemetry")
            print("  chat <message>               ask the assistant (tasks, notes, math and more)")
            print("  clear chat                   clear saved chat history")
            print("  exit                         quit")
        elif command == "tasks":
            _print_tasks(store)
        elif command == "add":
            if not argument:
                print("Usage: add <task title>")
            else:
                try:
                    task = store.add_task(argument)
                    print(f"Added task #{task['id']}: {task['title']}")
                except ValueError as exc:
                    print(exc)
        elif command in {"done", "undo"}:
            try:
                task_id = int(argument.lstrip("#"))
            except ValueError:
                print(f"Usage: {command} <task id>")
                continue
            task = store.set_task_done(task_id, command == "done")
            if task is None:
                print(f"No task with #{task_id}.")
            else:
                state = "done" if task["done"] else "open"
                print(f"Task #{task_id} marked {state}: {task['title']}")
        elif command in {"del", "delete"}:
            try:
                task_id = int(argument.lstrip("#"))
            except ValueError:
                print("Usage: del <task id>")
                continue
            if store.delete_task(task_id):
                print(f"Deleted task #{task_id}.")
            else:
                print(f"No task with #{task_id}.")
        elif command == "clear":
            if argument.lower() == "chat":
                removed = store.clear_messages()
                print(f"Cleared {removed} chat message{'s' if removed != 1 else ''}.")
            else:
                removed = store.clear_completed()
                print(f"Removed {removed} completed task{'s' if removed != 1 else ''}.")
        elif command == "notes":
            _print_notes(store)
        elif command == "note":
            if not argument:
                print("Usage: note <text>")
            else:
                note = store.add_note("", argument)
                print(f"Saved note #{note['id']}: {note['title']}")
        elif command in {"delnote", "deletenote"}:
            try:
                note_id = int(argument.lstrip("#"))
            except ValueError:
                print("Usage: delnote <note id>")
                continue
            print(f"Deleted note #{note_id}." if store.delete_note(note_id) else f"No note with #{note_id}.")
        elif command == "status":
            print(telemetry.summary())
        elif command in {"chat", "ask"}:
            if not argument:
                print("Usage: chat <message>")
                continue
            history = [
                {"role": m["role"], "content": m["content"]}
                for m in store.list_messages(12)
            ]
            store.add_message("user", argument)
            reply, meta = assistant.handle(argument, history=history)
            source = "local model" if meta.get("source") == "ollama" else "built-in"
            store.add_message("assistant", reply, str(meta.get("source", "builtin")))
            print(f"SMOKE ({source}): {reply}")
        else:
            print("Unknown command. Type 'help'.")


def run_desktop() -> None:
    from PySide6.QtWidgets import QApplication

    from smoke.ui.window import SmokeWindow, app_icon, set_windows_app_id

    set_windows_app_id()
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    icon = app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    window = SmokeWindow()
    window.show()
    # Packaged portable builds add a Desktop shortcut on first launch.
    from smoke.core.shortcut import ensure_shortcut_async

    ensure_shortcut_async()
    sys.exit(app.exec())
