"""Built-in offline skills with an optional local model for open-ended chat."""

from __future__ import annotations

import ast
import json
import math
import operator
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any

from smoke.config import OLLAMA_MODEL, OLLAMA_URL
from smoke.core.telemetry import TelemetryService
from smoke.database.store import Store

HELP_TEXT = """Here is what I can do right now, entirely on this machine:

• Tasks — "add task Review the proposal", "show tasks", "done 3", "delete task 3", "clear completed"
• Notes — "note Buy batteries for the sensor", "show notes", "delete note 2"
• System — "system status" for live CPU, memory, disk and uptime
• Math — "calculate (48 * 12) / 3"
• Time — "what time is it?"

Everything runs on this machine. Just type what you need."""

LIST_TASKS_PHRASES = {
    "tasks",
    "list tasks",
    "show tasks",
    "my tasks",
    "show my tasks",
    "all tasks",
    "open tasks",
    "what are my tasks",
    "what's on my list",
    "whats on my list",
    "to do list",
    "todo list",
    "todo",
    "what do i have to do",
    "what's left",
    "whats left",
}

LIST_NOTES_PHRASES = {
    "notes",
    "list notes",
    "show notes",
    "my notes",
    "show my notes",
    "all notes",
    "read notes",
}

STATUS_PHRASES = {
    "status",
    "system",
    "system status",
    "telemetry",
    "system telemetry",
    "system info",
    "system health",
    "about this pc",
    "check system",
    "check status",
    "how is the system",
    "how's the system",
    "hows the system",
}

HELP_PHRASES = {
    "help",
    "commands",
    "what can you do",
    "what can i ask",
    "what can i ask you",
    "what do you do",
    "capabilities",
    "how does this work",
    "what are your skills",
}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    """Tiny stdlib client for a local Ollama server (no extra dependency)."""

    def __init__(self, base_url: str | None = None, preferred_model: str | None = None) -> None:
        self.base_url = (base_url or OLLAMA_URL).rstrip("/")
        self.preferred_model = (preferred_model if preferred_model is not None else OLLAMA_MODEL).strip()
        self._lock = threading.Lock()
        self._cached_at = 0.0
        self._cached: dict | None = None

    def _request_json(self, path: str, payload: dict | None = None, timeout: float = 1.5) -> Any:
        
        url = f"{self.base_url}{path}"
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method="POST" if payload is not None else "GET")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
        return json.loads(raw)

    def status(self, force: bool = False) -> dict:
        with self._lock:
            now = time.time()
            if not force and self._cached is not None and now - self._cached_at < 5.0:
                return dict(self._cached)
            info = {
                "connected": False,
                "available": False,
                "model": self.preferred_model or "llama3.2",
                "models": [],
                "detail": "No local model running",
            }
            try:
                data = self._request_json("/api/tags", timeout=1.2)
                names = []
                for item in data.get("models", []) if isinstance(data, dict) else []:
                    name = str(item.get("name", "")).strip() if isinstance(item, dict) else ""
                    if name:
                        names.append(name)
                info["connected"] = True
                info["models"] = names
                chat_models = [name for name in names if "embed" not in name.lower()]
                if not chat_models:
                    info["detail"] = "No chat model available"
                else:
                    chosen = None
                    if self.preferred_model:
                        lowered = {name.lower(): name for name in chat_models}
                        chosen = lowered.get(self.preferred_model.lower())
                        if chosen is None and ":" not in self.preferred_model:
                            chosen = lowered.get(f"{self.preferred_model.lower()}:latest")
                        if chosen is not None:
                            info["model"] = chosen
                    else:
                        lowered = {name.lower(): name for name in chat_models}
                        chosen = lowered.get("llama3.2:latest") or lowered.get("llama3.2") or chat_models[0]
                        info["model"] = chosen
                    if chosen is None:
                        info["detail"] = f"Model '{self.preferred_model}' is not available"
                    else:
                        info["available"] = True
                        info["detail"] = "Local model ready"
            except Exception:
                pass
            self._cached = dict(info)
            self._cached_at = now
            return dict(info)

    def chat(self, messages: list[dict], system_prompt: str, timeout: float = 120.0) -> str:
        info = self.status()
        if not info.get("available"):
            raise OllamaError("No local model is available.")
        payload = {
            "model": info["model"],
            "messages": [{"role": "system", "content": system_prompt}, *messages],
            "stream": False,
            "options": {"temperature": 0.6},
        }
        try:
            data = self._request_json("/api/chat", payload=payload, timeout=timeout)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            raise OllamaError(f"Local model returned HTTP {exc.code}. {detail}".strip()) from exc
        except Exception as exc:
            raise OllamaError(str(exc)) from exc
        message = data.get("message", {}) if isinstance(data, dict) else {}
        content = str(message.get("content", "")).strip()
        if not content:
            raise OllamaError("The local model returned an empty response.")
        return content


def _safe_eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval_node(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("Only numbers are allowed.")
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _safe_eval_node(node.operand)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _safe_eval_node(node.left)
        right = _safe_eval_node(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > 100:
                raise ValueError("That exponent is too large.")
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise ZeroDivisionError
        result = _BIN_OPS[type(node.op)](left, right)
        if isinstance(result, complex) or not math.isfinite(result):
            raise ValueError("That result is not a finite number.")
        return float(result)
    raise ValueError("Unsupported expression.")


def evaluate_math(expression: str) -> str:
    tree = ast.parse(expression, mode="eval")
    value = _safe_eval_node(tree)
    if value.is_integer():
        return str(int(value))
    return f"{value:.10g}"


class Assistant:
    def __init__(
        self,
        store: Store,
        telemetry: TelemetryService | None = None,
        ollama: OllamaClient | None = None,
    ) -> None:
        self.store = store
        self.telemetry = telemetry or TelemetryService()
        self.ollama = ollama or OllamaClient()

    # ------------------------------------------------------------------ utils
    @staticmethod
    def _strip_wake_word(text: str) -> str:
        stripped = re.sub(r"^(?:(?:hey|ok|okay|yo)\s+)?smoke\b[\s,:!\-]*", "", text, flags=re.IGNORECASE)
        return stripped.strip() or text.strip()

    @staticmethod
    def _normalize_bare(text: str) -> str:
        return re.sub(r"\s+", " ", text.lower()).strip().rstrip("?!. ")

    @staticmethod
    def _clean_title(text: str) -> str:
        title = text.strip().strip("\"'").strip()
        return title[:300]

    @staticmethod
    def _format_tasks(tasks: list[dict]) -> str:
        lines = []
        for task in tasks:
            mark = "x" if task["done"] else " "
            lines.append(f"[{mark}] #{task['id']} — {task['title']}")
        return "\n".join(lines)

    def _greeting(self) -> str:
        hour = datetime.now().hour
        if 5 <= hour < 12:
            part = "Good morning"
        elif 12 <= hour < 18:
            part = "Good afternoon"
        elif 18 <= hour < 22:
            part = "Good evening"
        else:
            part = "Burning the midnight oil"
        stats = self.store.stats()
        open_tasks = stats["tasks_open"]
        notes = stats["notes_total"]
        bits = [f"{part}! I'm SMOKE, your local assistant."]
        if open_tasks:
            bits.append(f"You have {open_tasks} open task{'s' if open_tasks != 1 else ''}.")
        else:
            bits.append("Your task list is clear.")
        if notes:
            bits.append(f"{notes} note{'s' if notes != 1 else ''} saved.")
        bits.append("Type `help` to see what I can do.")
        return " ".join(bits)

    def _build_system_prompt(self) -> str:
        tasks = [t for t in self.store.list_tasks() if not t["done"]][:20]
        notes = self.store.list_notes()[:8]
        task_lines = "\n".join(f"- #{t['id']} {t['title']}" for t in tasks) or "- (none)"
        note_lines = "\n".join(
            f"- {n['title']}: {n['body'][:140].replace(chr(10), ' ')}" for n in notes
        ) or "- (none)"
        now = datetime.now().astimezone().strftime("%A, %d %B %Y, %H:%M")
        return (
            "You are SMOKE, a concise, friendly, local-first desktop assistant running on the user's own computer.\n"
            f"Current local date and time: {now}.\n"
            "Answer in plain text using short paragraphs or lines beginning with '- '. Do not invent facts.\n\n"
            f"User's open tasks:\n{task_lines}\n\n"
            f"User's saved notes:\n{note_lines}"
        )

    # ----------------------------------------------------------------- handle
    def handle(self, prompt: str, history: list[dict] | None = None) -> tuple[str, dict]:
        original = (prompt or "").strip()
        meta: dict[str, Any] = {"source": "builtin", "changed": []}
        if not original:
            return "Say something and I'll do my best. Type `help` for ideas.", meta

        command = self._strip_wake_word(original)
        lower = command.lower()
        bare = self._normalize_bare(command)
        history = history or []

        # 1. Help / greetings / small talk
        if bare in HELP_PHRASES or bare.startswith("what can you do"):
            return HELP_TEXT, meta
        if re.fullmatch(
            r"(?:hi|hello|hey|yo|hiya|sup|howdy|good\s+(?:morning|afternoon|evening)|what'?s up)",
            bare,
        ):
            return self._greeting(), meta
        if re.fullmatch(r"(?:thanks|thank you|thx|cheers|nice|awesome|perfect|great|cool|got it)", bare):
            return "Anytime. What's next?", meta

        # 2. Time & date
        if re.fullmatch(
            r"(?:what(?:'?s| is) (?:the )?time|what time is it|time|current time|tell me (?:the )?time|got the time)",
            bare,
        ):
            return f"It's {datetime.now().strftime('%H:%M')} local time.", meta
        if re.fullmatch(
            r"(?:what(?:'?s| is) (?:the )?(?:date|today(?:'?s date)?)|what day is it(?: today)?|what(?:'?s| is) today|date|today|tell me (?:the )?date)",
            bare,
        ):
            return f"Today is {datetime.now().strftime('%A, %d %B %Y')}.", meta

        # 3. System telemetry
        if bare in STATUS_PHRASES or re.fullmatch(
            r"(?:how(?:'s| is) (?:the )?system(?: doing)?|show (?:me )?(?:the )?system status)", bare
        ):
            return "System status right now:\n" + self.telemetry.summary(), meta

        # 4. Clear completed tasks
        if bare in {"clear completed", "clear completed tasks", "clear done", "clear done tasks", "remove completed tasks"}:
            removed = self.store.clear_completed()
            meta["changed"] = ["tasks"]
            if removed:
                return f"Cleared {removed} completed task{'s' if removed != 1 else ''}.", meta
            return "There were no completed tasks to clear.", meta

        # 5. Delete task / note (by id)
        match = re.fullmatch(r"(?:delete|remove|drop)\s+task\s*#?(\d+)", bare)
        if match:
            return self._delete_task(int(match.group(1)), meta)
        match = re.fullmatch(r"(?:delete|remove|drop)\s+note\s*#?(\d+)", bare)
        if match:
            note_id = int(match.group(1))
            if self.store.delete_note(note_id):
                meta["changed"] = ["notes"]
                return f"Deleted note #{note_id}.", meta
            return f"I couldn't find a note with #{note_id}.", meta

        # 6. Complete task (numeric id or matching title)
        match = re.fullmatch(
            r"(?:done|complete|finish|check off|mark)\s+(?:task\s*)?#?(\d+)(?:\s+(?:as\s+)?(?:done|complete|completed|finished))?",
            bare,
        ) or re.fullmatch(r"(?:task\s*)?#?(\d+)\s+(?:as\s+)?(?:done|complete|completed|finished)", bare)
        if match:
            return self._complete_task(int(match.group(1)), meta)
        if bare in {"done", "complete", "finish"}:
            return "Which task? Use its number, for example: done 3.", meta

        # 7. Notes list / add
        if bare in LIST_NOTES_PHRASES:
            return self._format_notes(), meta
        if re.fullmatch(r"(?:note|add note|new note|save note|take a note|remember)", bare):
            return "What should the note say? Try: note Buy batteries for the sensor.", meta
        match = re.match(
            r"^(?:note|take a note|save (?:a )?note|add note|new note|jot down)[:\s]+(.+)$",
            command,
            flags=re.IGNORECASE | re.DOTALL,
        ) or re.match(
            r"^remember(?:\s+that)?[:\s]+(?!to\b)(.+)$",
            command,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if match:
            body = match.group(1).strip()
            if body:
                note = self.store.add_note("", body)
                meta["changed"] = ["notes"]
                return (
                    f"Saved note #{note['id']}: \"{note['title']}\".\n"
                    "Say \"show notes\" to read it or \"delete note "
                    f"{note['id']}\" to remove it."
                ), meta
            return "What should the note say? Try: note Buy batteries for the sensor.", meta

        # 8. Add task
        if re.fullmatch(r"(?:add|create|new)\s+(?:a\s+)?task\s*[:\-]?", bare):
            return "What should the task be? Try: add task Review the proposal.", meta
        match = re.match(
            r"^(?:add|create|new)\s+(?:a\s+)?task(?:\s*[:\-]\s*|\s+)(.+)$",
            command,
            flags=re.IGNORECASE | re.DOTALL,
        ) or re.match(r"^todo(?:\s*[:\-]\s*|\s+)(.+)$", command, flags=re.IGNORECASE | re.DOTALL)
        if match is None and not re.match(r"^add\s+note\b", lower):
            match = re.match(
                r"^(?:add|remind me to|remind me|remember to|don'?t forget to|i need to|i have to|i must)\s+(.+)$",
                command,
                flags=re.IGNORECASE | re.DOTALL,
            )
        if match:
            title = self._clean_title(match.group(1))
            if title:
                task = self.store.add_task(title)
                meta["changed"] = ["tasks"]
                return f"Added task #{task['id']}: {task['title']}.", meta
            return "What should the task be? Try: add task Review the proposal.", meta

        # 9. List tasks
        if bare in LIST_TASKS_PHRASES or re.fullmatch(
            r"(?:list|show)(?: me)?(?: my)? (?:tasks|to-?dos?)(?: please)?", bare
        ):
            return self._format_tasks_reply(), meta

        # 10. Delete task with generic wording ("delete 3") after note-specific check
        match = re.fullmatch(r"(?:delete|remove|drop)\s+#?(\d+)", bare)
        if match:
            return self._delete_task(int(match.group(1)), meta)

        # 11. Math
        math_reply = self._try_math(bare)
        if math_reply is not None:
            return math_reply, meta

        # 12. Optional local LLM, otherwise helpful offline fallback
        return self._fallback(original, history, meta)

    def _complete_task(self, task_id: int, meta: dict) -> tuple[str, dict]:
        task = self.store.get_task(task_id)
        if task is None:
            return f"I couldn't find a task with #{task_id}.", meta
        if task["done"]:
            return f"Task #{task_id} is already done: {task['title']}.", meta
        updated = self.store.set_task_done(task_id, True)
        meta["changed"] = ["tasks"]
        if updated is None:
            return f"I couldn't find a task with #{task_id}.", meta
        return f"Nice — marked #{task_id} done: {updated['title']}.", meta

    def _delete_task(self, task_id: int, meta: dict) -> tuple[str, dict]:
        task = self.store.get_task(task_id)
        if task is None:
            return f"I couldn't find a task with #{task_id}.", meta
        self.store.delete_task(task_id)
        meta["changed"] = ["tasks"]
        return f"Deleted task #{task_id}: {task['title']}.", meta

    def _format_tasks_reply(self) -> str:
        tasks = self.store.list_tasks()
        if not tasks:
            return "Your task list is empty. Add one with: add task Review the proposal."
        open_count = sum(1 for t in tasks if not t["done"])
        done_count = len(tasks) - open_count
        header = f"You have {open_count} open task{'s' if open_count != 1 else ''}"
        if done_count:
            header += f" and {done_count} completed"
        lines = [header + ":"]
        for task in sorted(tasks, key=lambda t: (t["done"], t["id"])):
            mark = "x" if task["done"] else " "
            lines.append(f"[{mark}] #{task['id']} — {task['title']}")
        return "\n".join(lines)

    def _format_notes(self) -> str:
        notes = self.store.list_notes()
        if not notes:
            return "You don't have any notes yet. Save one with: note Buy batteries for the sensor."
        lines = [f"You have {len(notes)} saved note{'s' if len(notes) != 1 else ''}:"]
        for note in notes:
            snippet = " ".join(note["body"].split())
            if len(snippet) > 90:
                snippet = snippet[:87].rstrip() + "..."
            line = f"#{note['id']} — {note['title']}"
            if snippet and snippet.lower() != note["title"].lower():
                line += f": {snippet}"
            lines.append(line)
        return "\n".join(lines)

    def _try_math(self, bare: str) -> str | None:
        expression = None
        cleaned = bare.rstrip("?").strip()
        match = re.match(
            r"^(?:calculate|calc|claculate|calcluate|compute|solve|evaluate|eval|work out|what(?:'?s| is))\s+(.+)$",
            cleaned,
        )
        word_op = re.match(
            r"^(multiply|times|divide|add|subtract)\s+(-?\d+(?:\.\d+)?)\s+(and|by|from|to|plus|with)\s+(-?\d+(?:\.\d+)?)$",
            cleaned,
        )
        if word_op:
            op, a, connector, b = word_op.groups()
            if op in {"multiply", "times"}:
                expression = f"{a}*{b}"
            elif op == "divide":
                expression = f"{a}/{b}"
            elif op == "add":
                expression = f"{a}+{b}"
            else:
                expression = f"{b}-{a}" if connector == "from" else f"{a}-{b}"
        elif match:
            candidate = match.group(1).strip().rstrip("=").strip()
            if re.fullmatch(r"[\d\s+\-*/%().^]+", candidate) and re.search(r"\d", candidate) and re.search(r"[+\-*/%^]", candidate):
                expression = candidate
        elif re.fullmatch(r"[\d\s+\-*/%().^]+", cleaned) and re.search(r"\d", cleaned) and re.search(r"[+\-*/%^]", cleaned):
            expression = cleaned
        if expression is None:
            return None
        expression = expression.replace("^", "**").replace(",", "")
        if len(expression) > 120:
            return "That expression is a bit too long for me."
        try:
            result = evaluate_math(expression)
            return f"{expression.replace('**', '^')} = {result}"
        except ZeroDivisionError:
            return "That divides by zero, which is undefined."
        except Exception:
            return "I couldn't evaluate that expression. Try plain arithmetic like: calculate (48 * 12) / 3."

    def _fallback(self, original: str, history: list[dict], meta: dict) -> tuple[str, dict]:
        status = self.ollama.status(force=True)
        meta["model_status"] = status
        if status.get("available"):
            messages = []
            for item in history[-10:]:
                role = item.get("role")
                content = str(item.get("content", "")).strip()
                if role in {"user", "assistant"} and content:
                    messages.append({"role": role, "content": content[:4000]})
            messages.append({"role": "user", "content": original[:4000]})
            try:
                answer = self.ollama.chat(messages, self._build_system_prompt())
                meta["source"] = "ollama"
                meta["model"] = status.get("model", "")
                return answer, meta
            except OllamaError as exc:
                meta["source"] = "builtin"
                return (
                    "I tried to use the local model, but it didn't answer cleanly.\n"
                    f"Details: {exc}\n\n"
                    "Built-in skills still work — type `help`."
                ), meta

        lines = [
            "I can't answer that one on my own yet, but I can handle a lot offline:",
            "• Tasks — \"add task …\", \"show my tasks\", \"done 1\"",
            "• Notes — \"note …\", \"show notes\"",
            "• System — \"system status\"",
            "• Math — \"calculate (48 * 12) / 3\"",
            "Type `help` for the full list.",
        ]
        if len(original) >= 24 and not original.endswith("?"):
            lines.append("If you just want to keep this thought, say: note " + original[:80])
        return "\n".join(lines), meta
