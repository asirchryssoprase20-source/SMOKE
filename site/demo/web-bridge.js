/*
 * SMOKE web demo bridge.
 *
 * The SMOKE desktop app serves smoke/web/* inside Qt WebEngine and exposes a
 * Python object named "smoke" over QWebChannel. This file provides the same
 * object in a normal browser so the unmodified app.js can run as a live demo:
 *
 *   - tasks, notes and chat are persisted in localStorage (this browser only)
 *   - the built-in assistant skills are ported from smoke/core/assistant.py
 *   - system telemetry is simulated (a browser cannot read CPU / RAM / disks)
 *
 * It is intentionally honest about what the demo is: no network calls are made
 * and no real machine telemetry is collected.
 */
(() => {
  "use strict";

  const APP_VERSION = "0.2.0";
  const STORAGE_KEY = "smoke.web.demo.v1";
  const MAX_MESSAGES = 80;

  // ------------------------------------------------------------------ helpers
  const pad2 = (n) => String(n).padStart(2, "0");

  const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, "+00:00");

  const isoAt = (ms) => new Date(ms).toISOString().replace(/\.\d{3}Z$/, "+00:00");

  function isoLocal(ms) {
    const d = new Date(ms);
    const off = -d.getTimezoneOffset();
    const sign = off >= 0 ? "+" : "-";
    const abs = Math.abs(off);
    return (
      `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}` +
      `T${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}` +
      `${sign}${pad2(Math.floor(abs / 60))}:${pad2(abs % 60)}`
    );
  }

  const collapse = (value) => String(value ?? "").replace(/\s+/g, " ").trim();
  const round1 = (value) => Math.round(value * 10) / 10;
  const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));

  function formatUptime(seconds) {
    const total = Math.max(0, Math.floor(seconds));
    const days = Math.floor(total / 86400);
    const hours = Math.floor((total % 86400) / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    if (days) return `${days}d ${hours}h ${minutes}m`;
    if (hours) return `${hours}h ${minutes}m`;
    return `${minutes}m`;
  }

  const MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const MONTHS_LONG = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
  ];
  const DAYS_LONG = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

  function prettyLocal(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return `${pad2(d.getDate())} ${MONTHS_SHORT[d.getMonth()]} ${d.getFullYear()} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  }

  // ------------------------------------------------------------------ storage
  function seedData() {
    const t = Date.now();
    return {
      nextTaskId: 4,
      nextNoteId: 2,
      nextMessageId: 1,
      tasks: [
        { id: 1, title: "Add a task from the Assistant", done: false, created_at: isoAt(t - 12 * 60 * 1000) },
        { id: 2, title: "Try the 25-minute focus timer", done: false, created_at: isoAt(t - 40 * 60 * 1000) },
        { id: 3, title: "Explore the notes view", done: true, created_at: isoAt(t - 95 * 60 * 1000) },
      ],
      notes: [
        {
          id: 1,
          title: "Welcome to SMOKE",
          body:
            "This is the real SMOKE desktop interface running in your browser. Tasks, notes and chat are saved in this browser only — nothing is sent to a server. Try asking the Assistant: system status, calculate (48 * 12) / 3, or add task Review the proposal.",
          created_at: isoAt(t - 30 * 60 * 1000),
        },
      ],
      messages: [],
    };
  }

  function loadData() {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (
          parsed &&
          Array.isArray(parsed.tasks) &&
          Array.isArray(parsed.notes) &&
          Array.isArray(parsed.messages)
        ) {
          const maxTask = parsed.tasks.reduce((m, t) => Math.max(m, Number(t.id) || 0), 0);
          const maxNote = parsed.notes.reduce((m, n) => Math.max(m, Number(n.id) || 0), 0);
          const maxMsg = parsed.messages.reduce((m, x) => Math.max(m, Number(x.id) || 0), 0);
          parsed.nextTaskId = Math.max(Number(parsed.nextTaskId) || 1, maxTask + 1);
          parsed.nextNoteId = Math.max(Number(parsed.nextNoteId) || 1, maxNote + 1);
          parsed.nextMessageId = Math.max(Number(parsed.nextMessageId) || 1, maxMsg + 1);
          return parsed;
        }
      }
    } catch (error) {
      // Storage can be unavailable (private mode, embedded webviews); fall through.
    }
    const fresh = seedData();
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(fresh));
    } catch (error) {
      /* in-memory demo still works */
    }
    return fresh;
  }

  const data = loadData();

  function persist() {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
    } catch (error) {
      /* ignore quota / privacy errors */
    }
  }

  // --------------------------------------------------------------- data model
  function listTasks() {
    // Matches Store.list_tasks(): open first, then newest first inside each group.
    return [...data.tasks].sort((a, b) => Number(Boolean(a.done)) - Number(Boolean(b.done)) || b.id - a.id);
  }

  function getTask(id) {
    return data.tasks.find((task) => task.id === Number(id)) || null;
  }

  function addTaskRecord(title) {
    const clean = collapse(title).slice(0, 300);
    if (!clean) throw new Error("Task title cannot be empty.");
    const task = { id: data.nextTaskId++, title: clean, done: false, created_at: nowIso() };
    data.tasks.push(task);
    persist();
    return task;
  }

  function toggleTaskRecord(id) {
    const task = getTask(id);
    if (!task) return null;
    task.done = !task.done;
    persist();
    return { ...task };
  }

  function setTaskDone(id, done) {
    const task = getTask(id);
    if (!task) return null;
    task.done = Boolean(done);
    persist();
    return { ...task };
  }

  function deleteTaskRecord(id) {
    const index = data.tasks.findIndex((task) => task.id === Number(id));
    if (index < 0) return false;
    data.tasks.splice(index, 1);
    persist();
    return true;
  }

  function clearCompletedTasks() {
    const before = data.tasks.length;
    data.tasks = data.tasks.filter((task) => !task.done);
    const removed = before - data.tasks.length;
    if (removed) persist();
    return removed;
  }

  function listNotes() {
    return [...data.notes].sort((a, b) => b.id - a.id);
  }

  function addNoteRecord(title, body) {
    title = collapse(title);
    body = String(body ?? "").trim();
    if (!title && !body) throw new Error("A note needs a title or some text.");
    if (!title) {
      // Mirror Store.add_note(): auto-title from the first seven words.
      const firstLine = body.split(/\r?\n/)[0].trim();
      const words = firstLine.split(/\s+/).filter(Boolean);
      title = words.slice(0, 7).join(" ");
      if (words.length > 7 || title.length > 60) title = title.slice(0, 57).trimEnd() + "...";
    }
    const note = {
      id: data.nextNoteId++,
      title: title.slice(0, 160),
      body: body.slice(0, 8000),
      created_at: nowIso(),
    };
    data.notes.push(note);
    persist();
    return note;
  }

  function deleteNoteRecord(id) {
    const index = data.notes.findIndex((note) => note.id === Number(id));
    if (index < 0) return false;
    data.notes.splice(index, 1);
    persist();
    return true;
  }

  function listMessages(limit = MAX_MESSAGES) {
    return data.messages.slice(-Math.max(1, limit));
  }

  function addMessageRecord(role, content, source = "") {
    const message = {
      id: data.nextMessageId++,
      role: role === "assistant" ? "assistant" : "user",
      content: String(content),
      source: String(source || ""),
      created_at: nowIso(),
    };
    data.messages.push(message);
    persist();
    return message;
  }

  function storeStats() {
    const total = data.tasks.length;
    const done = data.tasks.filter((task) => task.done).length;
    return { tasks_total: total, tasks_open: total - done, tasks_done: done, notes_total: data.notes.length };
  }

  // ----------------------------------------------------------- telemetry (sim)
  // A browser cannot read real CPU / memory / disk counters, so the demo walks
  // plausible values instead. The UI and the "system status" skill are real.
  const PAGE_START = Date.now();
  const UPTIME_BASE_SEC = 2 * 3600 + 47 * 60 + 13;
  const RAM_USABLE_GB = 15.7;
  const RAM_INSTALLED_GB = 16.0;
  const DISK_TOTAL_GB = 476.9;
  const DISK_USED_GB = 291.4;
  const DISK_PERCENT = round1((DISK_USED_GB / DISK_TOTAL_GB) * 100);
  const CPU_CORES = (typeof navigator !== "undefined" && navigator.hardwareConcurrency) || 8;

  const sim = {
    cpu: 16.4,
    ram: 46.8,
    processes: 158,
    careActions: 0,
    careLast: "Watching system",
    careLastAt: "",
    cpuAvg: 16.4,
    ramAvg: 46.8,
    samples: 0,
  };

  function telemetrySample() {
    sim.samples += 1;
    // Smooth random walk with the odd short burst so the cards feel alive
    // without the demo looking like it is in permanent distress.
    sim.cpu = clamp(sim.cpu + (Math.random() - 0.5) * 6 + (Math.random() < 0.05 ? 9 : 0), 4, 68);
    sim.ram = clamp(sim.ram + (Math.random() - 0.5) * 1.0, 42, 58);
    sim.processes = Math.round(clamp(sim.processes + (Math.random() - 0.5) * 5, 140, 200));

    // Rolling averages mirror the desktop auto-care engine.
    sim.cpuAvg = sim.samples === 1 ? sim.cpu : sim.cpuAvg * 0.82 + sim.cpu * 0.18;
    sim.ramAvg = sim.samples === 1 ? sim.ram : sim.ramAvg * 0.9 + sim.ram * 0.1;

    // After a minute of demo time, show one routine self-care pass.
    const elapsedSec = (Date.now() - PAGE_START) / 1000;
    if (elapsedSec >= 60 && sim.careActions === 0) {
      sim.careActions = 1;
      sim.careLast = "Routine care · trimmed SMOKE memory";
      const d = new Date();
      sim.careLastAt = `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
    }

    const cpu = round1(sim.cpu);
    const ram = round1(sim.ram);
    const ramUsed = round1((RAM_USABLE_GB * ram) / 100);
    const ramAvailable = round1(RAM_USABLE_GB - ramUsed);
    const health = Math.round(
      Math.max(0, Math.min(100, 100 - (0.35 * cpu + 0.45 * ram + 0.2 * DISK_PERCENT)))
    );
    const healthLabel =
      health >= 80 ? "Optimal" : health >= 60 ? "Stable" : health >= 40 ? "Strained" : "Under pressure";

    const uptimeSec = UPTIME_BASE_SEC + elapsedSec;
    const screenSec = elapsedSec;
    const bootMs = Date.now() - uptimeSec * 1000;
    const screenStartMs = Date.now() - screenSec * 1000;

    return {
      hostname: "smoke-web-demo",
      system: "Web",
      release: "Browser",
      machine: "x86_64",
      cpu_cores: CPU_CORES,
      psutil: true,
      state: "ONLINE",
      timestamp: nowIso(),
      cpu,
      ram,
      ram_used_gb: ramUsed,
      ram_total_gb: RAM_USABLE_GB,
      ram_usable_gb: RAM_USABLE_GB,
      ram_installed_gb: RAM_INSTALLED_GB,
      ram_available_gb: ramAvailable,
      process_count: sim.processes,
      uptime_seconds: Math.floor(uptimeSec),
      uptime_label: formatUptime(uptimeSec),
      boot_time: isoLocal(bootMs),
      screen_seconds: Math.floor(screenSec),
      screen_label: formatUptime(screenSec),
      screen_started: isoLocal(screenStartMs),
      disk: DISK_PERCENT,
      disk_used_gb: DISK_USED_GB,
      disk_total_gb: DISK_TOTAL_GB,
      disk_drives: [
        {
          device: "C:",
          mount: "C:\\",
          total_gb: DISK_TOTAL_GB,
          used_gb: DISK_USED_GB,
          free_gb: round1(DISK_TOTAL_GB - DISK_USED_GB),
          percent: DISK_PERCENT,
        },
      ],
      battery: null,
      health,
      health_label: healthLabel,
      cpu_avg: round1(sim.cpuAvg),
      ram_avg: round1(sim.ramAvg),
      care_actions: sim.careActions,
      care_last: sim.careLast,
      care_last_at: sim.careLastAt,
      care_history: 0,
    };
  }

  function telemetrySummary() {
    const d = telemetrySample();
    const drives = (d.disk_drives || []).map((item) => item.device).join(", ");
    const booted = prettyLocal(d.boot_time);
    const screenSince = prettyLocal(d.screen_started);
    const installed = d.ram_installed_gb || 0;
    const usable = d.ram_total_gb || 0;
    const ramExtra = installed > usable + 0.05 ? `, ${installed.toFixed(1)} GB installed` : "";
    const lines = [
      `CPU: ${d.cpu.toFixed(1)}% across ${d.cpu_cores} logical cores`,
      `Memory (RAM): ${d.ram.toFixed(1)}% — ${d.ram_used_gb} / ${usable} GB usable${ramExtra}`,
      `Disk (storage): ${d.disk.toFixed(1)}% — ${d.disk_used_gb} / ${d.disk_total_gb} GB` +
        (drives ? ` across ${drives}` : ""),
      `Processes: ${d.process_count}`,
      `Uptime (since boot): ${d.uptime_label}` + (booted ? ` — booted ${booted}` : ""),
      `Screen time (this session): ${d.screen_label}` + (screenSince ? ` — since ${screenSince}` : ""),
      `System health: ${d.health}% — ${d.health_label} · Auto-care: ${d.care_last}`,
      `Machine: ${d.hostname} (${d.system} ${d.release})`,
    ];
    return lines.join("\n");
  }

  // --------------------------------------------------------------- assistant
  // Ported from smoke/core/assistant.py so the web demo answers exactly like
  // the desktop built-in skills.
  const HELP_TEXT = [
    "Here is what I can do right now, entirely in this browser:",
    "",
    '• Tasks — "add task Review the proposal", "show tasks", "done 3", "delete task 3", "clear completed"',
    '• Notes — "note Buy batteries for the sensor", "show notes", "delete note 2"',
    '• System — "system status" for the demo\'s CPU, memory, disk and uptime',
    '• Math — "calculate (48 * 12) / 3"',
    '• Time — "what time is it?"',
    "",
    "Everything runs on this device. In this web demo, tasks, notes and chat are kept in your browser's local storage. Just type what you need.",
  ].join("\n");

  const LIST_TASKS_PHRASES = new Set([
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
  ]);

  const LIST_NOTES_PHRASES = new Set([
    "notes",
    "list notes",
    "show notes",
    "my notes",
    "show my notes",
    "all notes",
    "read notes",
  ]);

  const STATUS_PHRASES = new Set([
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
  ]);

  const HELP_PHRASES = new Set([
    "help",
    "commands",
    "what can you do",
    "what can i ask",
    "what can i ask you",
    "what do you do",
    "capabilities",
    "how does this work",
    "what are your skills",
  ]);

  const MODEL_STATUS = {
    connected: false,
    available: false,
    model: "llama3.2",
    models: [],
    detail: "Web demo uses built-in skills only",
  };

  const cleanTitle = (text) => text.trim().replace(/^["']+|["']+$/g, "").trim().slice(0, 300);

  function genericTasksReply() {
    const tasks = listTasks();
    if (!tasks.length) return "Your task list is empty. Add one with: add task Review the proposal.";
    const openCount = tasks.filter((task) => !task.done).length;
    const doneCount = tasks.length - openCount;
    let header = `You have ${openCount} open task${openCount === 1 ? "" : "s"}`;
    if (doneCount) header += ` and ${doneCount} completed`;
    const lines = [header + ":"];
    for (const task of [...tasks].sort((a, b) => Number(Boolean(a.done)) - Number(Boolean(b.done)) || a.id - b.id)) {
      lines.push(`[${task.done ? "x" : " "}] #${task.id} — ${task.title}`);
    }
    return lines.join("\n");
  }

  function formatNotesReply() {
    const notes = listNotes();
    if (!notes.length) return "You don't have any notes yet. Save one with: note Buy batteries for the sensor.";
    const lines = [`You have ${notes.length} saved note${notes.length === 1 ? "" : "s"}:`];
    for (const note of notes) {
      let snippet = note.body.split(/\s+/).filter(Boolean).join(" ");
      if (snippet.length > 90) snippet = snippet.slice(0, 87).trimEnd() + "...";
      let line = `#${note.id} — ${note.title}`;
      if (snippet && snippet.toLowerCase() !== note.title.toLowerCase()) line += `: ${snippet}`;
      lines.push(line);
    }
    return lines.join("\n");
  }

  function greetingReply() {
    const hour = new Date().getHours();
    const part =
      hour >= 5 && hour < 12
        ? "Good morning"
        : hour >= 12 && hour < 18
          ? "Good afternoon"
          : hour >= 18 && hour < 22
            ? "Good evening"
            : "Burning the midnight oil";
    const stats = storeStats();
    const bits = [`${part}! I'm SMOKE, your local assistant.`];
    if (stats.tasks_open) bits.push(`You have ${stats.tasks_open} open task${stats.tasks_open === 1 ? "" : "s"}.`);
    else bits.push("Your task list is clear.");
    if (stats.notes_total) bits.push(`${stats.notes_total} note${stats.notes_total === 1 ? "" : "s"} saved.`);
    bits.push("Type `help` to see what I can do.");
    return bits.join(" ");
  }

  class DivideByZeroError extends Error {}

  function evaluateMath(expression) {
    const src = expression;
    let pos = 0;
    const fail = () => {
      throw new Error("parse");
    };
    const skipWs = () => {
      while (pos < src.length && /\s/.test(src[pos])) pos += 1;
    };
    function parsePrimary() {
      skipWs();
      if (src[pos] === "(") {
        pos += 1;
        const value = parseAdd();
        skipWs();
        if (src[pos] !== ")") fail();
        pos += 1;
        return value;
      }
      const match = /^(?:\d+(?:\.\d*)?|\.\d+)/.exec(src.slice(pos));
      if (!match) fail();
      pos += match[0].length;
      return parseFloat(match[0]);
    }
    function parsePower() {
      const base = parsePrimary();
      skipWs();
      if (src[pos] === "^" || (src[pos] === "*" && src[pos + 1] === "*")) {
        pos += src[pos] === "^" ? 1 : 2;
        const exponent = parseUnary();
        if (Math.abs(exponent) > 100) throw new Error("exponent too large");
        const value = Math.pow(base, exponent);
        if (!Number.isFinite(value)) throw new Error("not finite");
        return value;
      }
      return base;
    }
    function parseUnary() {
      skipWs();
      if (src[pos] === "+") {
        pos += 1;
        return parseUnary();
      }
      if (src[pos] === "-") {
        pos += 1;
        return -parseUnary();
      }
      return parsePower();
    }
    function parseTerm() {
      let value = parseUnary();
      for (;;) {
        skipWs();
        if (src.startsWith("//", pos)) {
          pos += 2;
          const right = parseUnary();
          if (right === 0) throw new DivideByZeroError();
          value = Math.floor(value / right);
        } else if (src[pos] === "*" && src[pos + 1] !== "*") {
          pos += 1;
          value *= parseUnary();
        } else if (src[pos] === "/") {
          pos += 1;
          const right = parseUnary();
          if (right === 0) throw new DivideByZeroError();
          value /= right;
        } else if (src[pos] === "%") {
          pos += 1;
          const right = parseUnary();
          if (right === 0) throw new DivideByZeroError();
          value %= right;
        } else {
          break;
        }
      }
      return value;
    }
    function parseAdd() {
      let value = parseTerm();
      for (;;) {
        skipWs();
        if (src[pos] === "+") {
          pos += 1;
          value += parseTerm();
        } else if (src[pos] === "-") {
          pos += 1;
          value -= parseTerm();
        } else {
          break;
        }
      }
      return value;
    }
    const result = parseAdd();
    skipWs();
    if (pos !== src.length) fail();
    if (!Number.isFinite(result)) throw new Error("not finite");
    return result;
  }

  function formatMathResult(value) {
    if (Number.isInteger(value)) return String(value);
    return String(Number(value.toPrecision(10)));
  }

  function tryMath(bare) {
    let expression = null;
    const cleaned = bare.replace(/\?+$/, "").trim();
    const wordOp = /^(multiply|times|divide|add|subtract)\s+(-?\d+(?:\.\d+)?)\s+(and|by|from|to|plus|with)\s+(-?\d+(?:\.\d+)?)$/.exec(
      cleaned
    );
    const prefix = /^(?:calculate|calc|claculate|calcluate|compute|solve|evaluate|eval|work out|what(?:'?s| is))\s+(.+)$/.exec(
      cleaned
    );
    const arithmetic = (text) => /^[\d\s+\-*/%().^]+$/.test(text) && /\d/.test(text) && /[+\-*/%^]/.test(text);
    if (wordOp) {
      const [, op, a, connector, b] = wordOp;
      if (op === "multiply" || op === "times") expression = `${a}*${b}`;
      else if (op === "divide") expression = `${a}/${b}`;
      else if (op === "add") expression = `${a}+${b}`;
      else expression = connector === "from" ? `${b}-${a}` : `${a}-${b}`;
    } else if (prefix) {
      const candidate = prefix[1].trim().replace(/=+$/, "").trim();
      if (arithmetic(candidate)) expression = candidate;
    } else if (arithmetic(cleaned)) {
      expression = cleaned;
    }
    if (expression === null) return null;
    expression = expression.replace(/\^/g, "**").replace(/,/g, "");
    if (expression.length > 120) return "That expression is a bit too long for me.";
    const shown = expression.replace(/\*\*/g, "^");
    try {
      const result = evaluateMath(expression);
      return `${shown} = ${formatMathResult(result)}`;
    } catch (error) {
      if (error instanceof DivideByZeroError) return "That divides by zero, which is undefined.";
      return "I couldn't evaluate that expression. Try plain arithmetic like: calculate (48 * 12) / 3.";
    }
  }

  function completeTaskReply(taskId, meta) {
    const task = getTask(taskId);
    if (!task) return `I couldn't find a task with #${taskId}.`;
    if (task.done) return `Task #${taskId} is already done: ${task.title}.`;
    const updated = setTaskDone(taskId, true);
    meta.changed = ["tasks"];
    return `Nice — marked #${taskId} done: ${updated.title}.`;
  }

  function deleteTaskReply(taskId, meta) {
    const task = getTask(taskId);
    if (!task) return `I couldn't find a task with #${taskId}.`;
    deleteTaskRecord(taskId);
    meta.changed = ["tasks"];
    return `Deleted task #${taskId}: ${task.title}.`;
  }

  function fallbackReply(original, meta) {
    meta.model_status = MODEL_STATUS;
    const lines = [
      "I can't answer that one on my own yet, but I can handle a lot offline:",
      '• Tasks — "add task …", "show my tasks", "done 1"',
      '• Notes — "note …", "show notes"',
      '• System — "system status"',
      '• Math — "calculate (48 * 12) / 3"',
      "Type `help` for the full list.",
    ];
    if (original.length >= 24 && !original.endsWith("?")) {
      lines.push("If you just want to keep this thought, say: note " + original.slice(0, 80));
    }
    return lines.join("\n");
  }

  function assistantHandle(prompt) {
    const original = String(prompt ?? "").trim();
    const meta = { source: "builtin", changed: [] };
    if (!original) return { reply: "Say something and I'll do my best. Type `help` for ideas.", meta };

    const command = original.replace(/^(?:(?:hey|ok|okay|yo)\s+)?smoke\b[\s,:!\-]*/i, "").trim() || original.trim();
    const lower = command.toLowerCase();
    const bare = lower.replace(/\s+/g, " ").trim().replace(/[?!. ]+$/, "");

    // 1. Help / greetings / small talk
    if (HELP_PHRASES.has(bare) || bare.startsWith("what can you do")) return { reply: HELP_TEXT, meta };
    if (/^(?:hi|hello|hey|yo|hiya|sup|howdy|good\s+(?:morning|afternoon|evening)|what'?s up)$/.test(bare)) {
      return { reply: greetingReply(), meta };
    }
    if (/^(?:thanks|thank you|thx|cheers|nice|awesome|perfect|great|cool|got it)$/.test(bare)) {
      return { reply: "Anytime. What's next?", meta };
    }

    // 2. Time & date
    if (/^(?:what(?:'?s| is) (?:the )?time|what time is it|time|current time|tell me (?:the )?time|got the time)$/.test(bare)) {
      const now = new Date();
      return { reply: `It's ${pad2(now.getHours())}:${pad2(now.getMinutes())} local time.`, meta };
    }
    if (/^(?:what(?:'?s| is) (?:the )?(?:date|today(?:'?s date)?)|what day is it(?: today)?|what(?:'?s| is) today|date|today|tell me (?:the )?date)$/.test(bare)) {
      const now = new Date();
      return {
        reply: `Today is ${DAYS_LONG[now.getDay()]}, ${pad2(now.getDate())} ${MONTHS_LONG[now.getMonth()]} ${now.getFullYear()}.`,
        meta,
      };
    }

    // 3. System telemetry (simulated in the web demo, labelled as such)
    if (
      STATUS_PHRASES.has(bare) ||
      /^(?:how(?:'s| is) (?:the )?system(?: doing)?|show (?:me )?(?:the )?system status)$/.test(bare)
    ) {
      return { reply: "System status right now (simulated for this web demo):\n" + telemetrySummary(), meta };
    }

    // 4. Clear completed tasks
    if (
      new Set([
        "clear completed",
        "clear completed tasks",
        "clear done",
        "clear done tasks",
        "remove completed tasks",
      ]).has(bare)
    ) {
      const removed = clearCompletedTasks();
      meta.changed = ["tasks"];
      if (removed) return { reply: `Cleared ${removed} completed task${removed === 1 ? "" : "s"}.`, meta };
      return { reply: "There were no completed tasks to clear.", meta };
    }

    // 5. Delete task / note (by id)
    let match = /^(?:delete|remove|drop)\s+task\s*#?(\d+)$/.exec(bare);
    if (match) return { reply: deleteTaskReply(Number(match[1]), meta), meta };
    match = /^(?:delete|remove|drop)\s+note\s*#?(\d+)$/.exec(bare);
    if (match) {
      const noteId = Number(match[1]);
      if (deleteNoteRecord(noteId)) {
        meta.changed = ["notes"];
        return { reply: `Deleted note #${noteId}.`, meta };
      }
      return { reply: `I couldn't find a note with #${noteId}.`, meta };
    }

    // 6. Complete task (numeric id)
    match =
      /^(?:done|complete|finish|check off|mark)\s+(?:task\s*)?#?(\d+)(?:\s+(?:as\s+)?(?:done|complete|completed|finished))?$/.exec(
        bare
      ) || /^(?:task\s*)?#?(\d+)\s+(?:as\s+)?(?:done|complete|completed|finished)$/.exec(bare);
    if (match) return { reply: completeTaskReply(Number(match[1]), meta), meta };
    if (new Set(["done", "complete", "finish"]).has(bare)) {
      return { reply: "Which task? Use its number, for example: done 3.", meta };
    }

    // 7. Notes list / add
    if (LIST_NOTES_PHRASES.has(bare)) return { reply: formatNotesReply(), meta };
    if (/^(?:note|add note|new note|save note|take a note|remember)$/.test(bare)) {
      return { reply: "What should the note say? Try: note Buy batteries for the sensor.", meta };
    }
    match =
      /^(?:note|take a note|save (?:a )?note|add note|new note|jot down)[:\s]+([\s\S]+)$/i.exec(command) ||
      /^remember(?:\s+that)?[:\s]+(?!to\b)([\s\S]+)$/i.exec(command);
    if (match) {
      const body = match[1].trim();
      if (body) {
        const note = addNoteRecord("", body);
        meta.changed = ["notes"];
        return {
          reply:
            `Saved note #${note.id}: "${note.title}".\n` +
            `Say "show notes" to read it or "delete note ${note.id}" to remove it.`,
          meta,
        };
      }
      return { reply: "What should the note say? Try: note Buy batteries for the sensor.", meta };
    }

    // 8. Add task
    if (/^(?:add|create|new)\s+(?:a\s+)?task\s*[:\-]?$/.test(bare)) {
      return { reply: "What should the task be? Try: add task Review the proposal.", meta };
    }
    match =
      /^(?:add|create|new)\s+(?:a\s+)?task(?:\s*[:\-]\s*|\s+)([\s\S]+)$/i.exec(command) ||
      /^todo(?:\s*[:\-]\s*|\s+)([\s\S]+)$/i.exec(command);
    if (match === null && !/^add\s+note\b/i.test(lower)) {
      match = /^(?:add|remind me to|remind me|remember to|don'?t forget to|i need to|i have to|i must)\s+([\s\S]+)$/i.exec(
        command
      );
    }
    if (match) {
      const title = cleanTitle(match[1]);
      if (title) {
        const task = addTaskRecord(title);
        meta.changed = ["tasks"];
        return { reply: `Added task #${task.id}: ${task.title}.`, meta };
      }
      return { reply: "What should the task be? Try: add task Review the proposal.", meta };
    }

    // 9. List tasks
    if (
      LIST_TASKS_PHRASES.has(bare) ||
      /^(?:list|show)(?: me)?(?: my)? (?:tasks|to-?dos?)(?: please)?$/.test(bare)
    ) {
      return { reply: genericTasksReply(), meta };
    }

    // 10. Delete task with generic wording ("delete 3")
    match = /^(?:delete|remove|drop)\s+#?(\d+)$/.exec(bare);
    if (match) return { reply: deleteTaskReply(Number(match[1]), meta), meta };

    // 11. Math
    const mathReply = tryMath(bare);
    if (mathReply !== null) return { reply: mathReply, meta };

    // 12. Offline fallback (no local model exists in a browser tab)
    return { reply: fallbackReply(original, meta), meta };
  }

  // ----------------------------------------------------------------- signals
  function makeSignal() {
    const handlers = [];
    return {
      connect(handler) {
        if (typeof handler === "function") handlers.push(handler);
      },
      emit(...args) {
        for (const handler of [...handlers]) {
          try {
            handler(...args);
          } catch (error) {
            console.error("[smoke web bridge] signal handler failed", error);
          }
        }
      },
    };
  }

  const replyReady = makeSignal();
  const telemetryUpdated = makeSignal();
  const modelStatusChanged = makeSignal();
  const dataChanged = makeSignal();

  // ------------------------------------------------------------------ bridge
  const json = (payload) => JSON.stringify(payload);
  const done = (callback, payload) => {
    if (typeof callback === "function") callback(json(payload));
  };

  const bridge = {
    replyReady,
    telemetryUpdated,
    modelStatusChanged,
    dataChanged,

    get_profile(callback) {
      done(callback, {
        name: "Guest",
        initials: "G",
        hostname: "browser demo",
        system: "Web",
        release: "localStorage",
        app_name: "SMOKE",
        tagline: "Personal intelligence, running locally",
        version: APP_VERSION,
        data_dir: "this browser (localStorage)",
      });
    },

    // tasks
    get_tasks(callback) {
      done(callback, { ok: true, tasks: listTasks() });
    },
    add_task(title, callback) {
      try {
        const task = addTaskRecord(title);
        dataChanged.emit("tasks");
        done(callback, { ok: true, task });
      } catch (error) {
        done(callback, { ok: false, error: String(error.message || error) });
      }
    },
    toggle_task(taskId, callback) {
      const task = toggleTaskRecord(taskId);
      if (!task) {
        done(callback, { ok: false, error: `Task #${taskId} was not found.` });
        return;
      }
      dataChanged.emit("tasks");
      done(callback, { ok: true, task });
    },
    delete_task(taskId, callback) {
      if (!deleteTaskRecord(taskId)) {
        done(callback, { ok: false, error: `Task #${taskId} was not found.` });
        return;
      }
      dataChanged.emit("tasks");
      done(callback, { ok: true });
    },
    clear_completed(callback) {
      const removed = clearCompletedTasks();
      if (removed) dataChanged.emit("tasks");
      done(callback, { ok: true, removed });
    },

    // notes
    get_notes(callback) {
      done(callback, { ok: true, notes: listNotes() });
    },
    add_note(title, body, callback) {
      try {
        const note = addNoteRecord(title, body);
        dataChanged.emit("notes");
        done(callback, { ok: true, note });
      } catch (error) {
        done(callback, { ok: false, error: String(error.message || error) });
      }
    },
    delete_note(noteId, callback) {
      if (!deleteNoteRecord(noteId)) {
        done(callback, { ok: false, error: `Note #${noteId} was not found.` });
        return;
      }
      dataChanged.emit("notes");
      done(callback, { ok: true });
    },

    // messages
    get_messages(callback) {
      done(callback, { ok: true, messages: listMessages(MAX_MESSAGES) });
    },
    clear_messages(callback) {
      const removed = data.messages.length;
      data.messages = [];
      persist();
      dataChanged.emit("messages");
      done(callback, { ok: true, removed });
    },
    send_message(text, requestId) {
      const message = String(text ?? "").trim();
      if (!message) return;
      if (message.length > 4000) {
        replyReady.emit(
          requestId,
          "That message is over 4,000 characters. Please shorten it and try again.",
          json({ source: "builtin", changed: [] })
        );
        return;
      }
      try {
        addMessageRecord("user", message);
      } catch (error) {
        replyReady.emit(
          requestId,
          `I couldn't save that message: ${error}`,
          json({ source: "builtin", changed: [] })
        );
        return;
      }
      // Small delay so the typing indicator is visible, like the Python worker thread.
      window.setTimeout(() => {
        let reply;
        let meta;
        try {
          const out = assistantHandle(message);
          reply = out.reply;
          meta = out.meta;
        } catch (error) {
          reply = `Something went wrong while handling that: ${error}`;
          meta = { source: "builtin", changed: [] };
        }
        try {
          addMessageRecord("assistant", reply, String(meta.source || "builtin"));
        } catch (error) {
          /* ignore persistence failure */
        }
        meta.changed = (meta.changed || []).map(String);
        if (meta.model_status) modelStatusChanged.emit(json(meta.model_status));
        replyReady.emit(requestId, reply, json(meta));
      }, 480 + Math.random() * 320);
    },

    // telemetry
    get_telemetry(callback) {
      done(callback, telemetrySample());
    },

    // model status (no Ollama inside a browser tab)
    get_model_status(callback) {
      done(callback, MODEL_STATUS);
    },
    refresh_model_status() {
      modelStatusChanged.emit(json(MODEL_STATUS));
    },
  };

  // Push fresh telemetry on the same 2 s cadence as the desktop bridge.
  window.setInterval(() => {
    try {
      telemetryUpdated.emit(json(telemetrySample()));
    } catch (error) {
      /* ignore */
    }
  }, 2000);

  // ------------------------------------------------- QWebChannel compatibility
  window.QWebChannel = function QWebChannel(transport, callback) {
    callback({ objects: { smoke: bridge } });
  };
  window.qt = window.qt || {};
  window.qt.webChannelTransport = window.qt.webChannelTransport || {};

  // "Reset data" button in the demo bar.
  const resetButton = document.getElementById("demo-reset");
  if (resetButton) {
    resetButton.addEventListener("click", () => {
      try {
        window.localStorage.removeItem(STORAGE_KEY);
      } catch (error) {
        /* ignore */
      }
      window.location.reload();
    });
  }
})();
