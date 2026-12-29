(() => {
  "use strict";

  const VIEW_META = {
    overview: { title: "Overview", subtitle: "Your local command center." },
    tasks: { title: "Tasks", subtitle: "Capture, finish and clear what matters." },
    assistant: { title: "Assistant", subtitle: "Tasks, notes, system status, math — all on this machine." },
    notes: { title: "Notes", subtitle: "Small thoughts, safely kept on this machine." },
    focus: { title: "Focus Timer", subtitle: "Focus Lock, one session at a time." },
  };

  const FOCUS_CIRCUMFERENCE = 2 * Math.PI * 72;

  // Focus Lock only ever limits in-app navigation to this allowlist.
  // It never touches the OS, keyboard shortcuts, Task Manager or other apps.
  const FOCUS_LOCK_ALLOWED_VIEWS = Object.freeze(["overview", "tasks", "notes", "assistant", "focus"]);

  // Discreet Focus Lock recovery: typing the challenge expression (or its
  // answer) in the Assistant message bar releases the lock. Nothing in the UI
  // advertises a recovery button or prompt.
  const ESCAPE_EXPRESSION = /^(?:(?:calc(?:ulate)?|solve|evaluate|eval|work\s+out)\s+)?500\s*-\s*357\s*(?:=\s*(?:143|\?))?\s*\??$/i;
  const ESCAPE_ANSWER = /^143$/;

  function isEscapeMessage(rawText) {
    const normalized = String(rawText ?? "").replace(/[\u2010-\u2015\u2212]/g, "-").trim();
    return ESCAPE_EXPRESSION.test(normalized) || ESCAPE_ANSWER.test(normalized);
  }

  // Obsidian Heart Protocol timeline (ms). Kept short so it is a moment, not a trap.
  const OBSIDIAN_HEART_DURATION = 7200;
  const OBSIDIAN_HEART_FADE = 850;

  const state = {
    bridge: null,
    ready: false,
    profile: { name: "Friend", initials: "U", hostname: "this machine", version: "0.2.0" },
    tasks: [],
    notes: [],
    messages: [],
    telemetry: {},
    model: { connected: false, available: false, model: "local", detail: "Starting up…" },
    view: "overview",
    filter: "all",
    chatBusy: false,
    assistantRefreshing: false,
    requestSeq: 0,
    focus: { minutes: 25, remaining: 25 * 60, running: false, endsAt: 0, timerId: null },
    focusLock: { active: false, unlocking: false },
  };

  const $ = (id) => document.getElementById(id);

  const esc = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[char]));

  const parse = (raw, fallback = {}) => {
    try {
      const value = JSON.parse(raw);
      return value ?? fallback;
    } catch (error) {
      return fallback;
    }
  };

  const icon = (name, cls = "size-4") => `<svg class="${cls}"><use href="#i-${name}"/></svg>`;

  function call(method, ...args) {
    return new Promise((resolve, reject) => {
      if (!state.bridge || typeof state.bridge[method] !== "function") {
        reject(new Error(`Bridge method ${method} is unavailable`));
        return;
      }
      try {
        state.bridge[method](...args, (result) => resolve(result));
      } catch (error) {
        reject(error);
      }
    });
  }

  // --------------------------------------------------------------- utilities
  function parseDate(value) {
    if (!value) return null;
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function timeAgo(value) {
    const date = parseDate(value);
    if (!date) return "";
    const seconds = Math.max(0, (Date.now() - date.getTime()) / 1000);
    if (seconds < 45) return "just now";
    if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))}m ago`;
    if (seconds < 86400) return `${Math.round(seconds / 3600)}h ago`;
    if (seconds < 86400 * 7) return `${Math.round(seconds / 86400)}d ago`;
    return date.toLocaleDateString([], { day: "numeric", month: "short" });
  }

  function formatMessageTime(value) {
    const date = parseDate(value) || new Date();
    const now = new Date();
    const sameDay = date.toDateString() === now.toDateString();
    const time = date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
    if (sameDay) return time;
    return `${date.toLocaleDateString([], { day: "numeric", month: "short" })} · ${time}`;
  }

  function toast(message, type = "ok") {
    const container = $("toast-container");
    if (!container) return;
    // Avoid stacking identical notices (e.g. repeatedly probing a locked section).
    if ([...container.children].some((child) => child.dataset.message === message)) return;
    while (container.children.length >= 3) {
      container.firstElementChild.remove();
    }
    const el = document.createElement("div");
    el.className = "toast" + (type === "error" ? " is-error" : "");
    el.dataset.message = message;
    el.innerHTML = `<span class="toast-dot"></span><span>${esc(message)}</span>`;
    container.appendChild(el);
    window.setTimeout(() => {
      el.classList.add("is-leaving");
      window.setTimeout(() => el.remove(), 240);
    }, 2600);
  }

  // ----------------------------------------------------------- clock / profile
  function updateClock() {
    const now = new Date();
    $("header-time").textContent = now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
    $("header-date").textContent = now.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
  }

  function greetingForNow() {
    const hour = new Date().getHours();
    if (hour >= 5 && hour < 12) return "Good morning";
    if (hour >= 12 && hour < 18) return "Good afternoon";
    if (hour >= 18 && hour < 22) return "Good evening";
    return "Still up";
  }

  function updateGreeting() {
    const name = state.profile.name || "there";
    $("hero-greeting").textContent = `${greetingForNow()}, ${name}.`;
    const weekday = new Date().toLocaleDateString([], { weekday: "long" });
    $("greeting-eyebrow").textContent = `Command center · ${weekday}`;
  }

  function applyProfile(profile) {
    state.profile = Object.assign({}, state.profile, profile || {});
    const initials = state.profile.initials || "U";
    $("header-avatar").textContent = initials;
    $("header-avatar").title = `${state.profile.name || "Local"} · ${state.profile.hostname || "this machine"}`;
    $("sidebar-version").textContent = `v${state.profile.version || "0.2.0"}`;
    updateGreeting();
  }

  // -------------------------------------------------------------- navigation
  function setView(view, options = {}) {
    if (state.focusLock.active && (!VIEW_META[view] || !FOCUS_LOCK_ALLOWED_VIEWS.includes(view))) {
      const label = VIEW_META[view] ? VIEW_META[view].title : "That section";
      toast(`Focus Lock is active — ${label} is unavailable until you unlock.`, "error");
      pulseLockIndicators();
      return false;
    }
    if (!VIEW_META[view]) view = "overview";
    state.view = view;
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.view === view);
    });
    document.querySelectorAll(".view").forEach((section) => {
      section.classList.toggle("is-active", section.id === `view-${view}`);
    });
    $("page-title").textContent = VIEW_META[view].title;
    $("page-subtitle").textContent = VIEW_META[view].subtitle;

    if (view === "assistant") {
      scrollChatToBottom();
      if (options.focusInput !== false) window.setTimeout(() => $("chat-input").focus(), 80);
    } else if (view === "tasks" && options.focusInput) {
      window.setTimeout(() => $("tasks-input").focus(), 80);
    } else if (view === "notes" && options.focusInput) {
      window.setTimeout(() => $("note-title-input").focus(), 80);
    }
    return true;
  }

  // ------------------------------------------------------------------- tasks
  function renderTaskRow(task, compact) {
    const done = Boolean(task.done);
    const id = Number(task.id);
    const title = `<span class="task-title ${done ? "is-done" : ""}">${esc(task.title)}</span>`;
    const check = `
      <button type="button" class="task-check ${done ? "is-done" : ""}" data-action="toggle-task" data-id="${id}"
        aria-label="${done ? "Mark task open" : "Mark task done"}" title="${done ? "Mark open" : "Mark done"}">
        ${icon("check", "size-3")}
      </button>`;
    const meta = compact
      ? ""
      : `<span class="task-id">#${id}${task.created_at ? ` · ${esc(timeAgo(task.created_at))}` : ""}</span>`;
    const remove = `
      <button type="button" class="icon-btn task-del" data-action="delete-task" data-id="${id}"
        aria-label="Delete task ${id}" title="Delete task">${icon("trash", "size-4")}</button>`;
    return `<div class="task-row ${done ? "is-done" : ""}" data-task-id="${id}">${check}${title}${meta}${remove}</div>`;
  }

  function renderTasks() {
    const tasks = state.tasks;
    const total = tasks.length;
    const done = tasks.filter((task) => task.done).length;
    const open = total - done;

    const badge = $("nav-task-badge");
    badge.textContent = String(open);
    badge.style.visibility = open ? "visible" : "hidden";

    $("tasks-summary").textContent = total
      ? `${open} open · ${done} completed · ${total} total`
      : "No tasks yet — add your first one above.";
    $("filter-count-all").textContent = String(total);
    $("filter-count-open").textContent = String(open);
    $("filter-count-done").textContent = String(done);

    // Overview preview
    const overviewList = $("overview-task-list");
    const openTasks = tasks.filter((task) => !task.done);
    $("overview-task-summary").textContent = total
      ? `${open} open · ${done} completed`
      : "No tasks yet — add one above.";
    if (openTasks.length) {
      overviewList.innerHTML = openTasks.slice(0, 3).map((task) => renderTaskRow(task, true)).join("");
    } else if (done > 0) {
      overviewList.innerHTML = `
        <div class="empty-state compact">
          <div class="orb size-8 opacity-80"></div>
          <p class="mt-2.5 text-[12px] text-smoke">All caught up — nothing open right now.</p>
        </div>`;
    } else {
      overviewList.innerHTML = `
        <div class="empty-state compact">
          <div class="orb size-8 opacity-80"></div>
          <p class="mt-2.5 text-[12px] text-smoke">Nothing on your list yet — add a task above.</p>
        </div>`;
    }

    // Task board
    const board = $("tasks-list");
    let filtered = tasks;
    if (state.filter === "open") filtered = tasks.filter((task) => !task.done);
    if (state.filter === "done") filtered = tasks.filter((task) => task.done);

    if (filtered.length) {
      board.innerHTML = filtered.map((task) => renderTaskRow(task, false)).join("");
    } else if (total === 0) {
      board.innerHTML = `
        <div class="empty-state">
          <div class="orb orb-halo size-10"></div>
          <h3 class="mt-4 font-display text-[18px] font-semibold text-sage">Your task list is clear</h3>
          <p class="mt-1.5 max-w-[320px] text-[12.5px] leading-relaxed text-smoke">Add your first task above — or ask the assistant to add one for you.</p>
        </div>`;
    } else if (state.filter === "open") {
      board.innerHTML = `
        <div class="empty-state">
          <div class="orb size-10 opacity-80"></div>
          <h3 class="mt-4 font-display text-[18px] font-semibold text-sage">All done. Enjoy the quiet.</h3>
          <p class="mt-1.5 text-[12.5px] text-smoke">Switch to “Done” to review what you finished.</p>
        </div>`;
    } else if (state.filter === "done") {
      board.innerHTML = `
        <div class="empty-state">
          <div class="orb size-10 opacity-80"></div>
          <h3 class="mt-4 font-display text-[18px] font-semibold text-sage">Nothing completed yet</h3>
          <p class="mt-1.5 text-[12.5px] text-smoke">Tick a task when it's done and it will show up here.</p>
        </div>`;
    } else {
      board.innerHTML = `<div class="empty-state"><p class="text-[12.5px] text-smoke">No tasks in this view.</p></div>`;
    }

    document.querySelectorAll(".filter-tab").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.filter === state.filter);
    });
  }

  async function refreshTasks() {
    try {
      const res = parse(await call("get_tasks"), { ok: false, tasks: [] });
      if (!res.ok) {
        toast(res.error || "Could not load tasks.", "error");
        return;
      }
      state.tasks = Array.isArray(res.tasks) ? res.tasks : [];
      renderTasks();
    } catch (error) {
      toast("Could not load tasks.", "error");
    }
  }

  async function addTaskFromInput(input) {
    const title = input.value.trim();
    if (!title) {
      input.focus();
      return;
    }
    input.disabled = true;
    try {
      const res = parse(await call("add_task", title), { ok: false });
      if (!res.ok) {
        toast(res.error || "Could not add that task.", "error");
        return;
      }
      input.value = "";
      toast(`Task #${res.task.id} added.`);
      await refreshTasks();
    } catch (error) {
      toast("Could not add that task.", "error");
    } finally {
      input.disabled = false;
      input.focus();
    }
  }

  async function handleTaskAction(action, id) {
    if (action === "toggle-task") {
      const res = parse(await call("toggle_task", id), { ok: false });
      if (!res.ok) {
        toast(res.error || "Could not update that task.", "error");
        return;
      }
      if (res.task && res.task.done) toast(`Task #${id} completed.`);
      await refreshTasks();
    } else if (action === "delete-task") {
      const res = parse(await call("delete_task", id), { ok: false });
      if (!res.ok) {
        toast(res.error || "Could not delete that task.", "error");
        return;
      }
      toast(`Task #${id} deleted.`);
      await refreshTasks();
    }
  }

  async function clearCompletedTasks() {
    if (!state.tasks.some((task) => task.done)) {
      toast("No completed tasks to clear.");
      return;
    }
    const res = parse(await call("clear_completed"), { ok: false });
    if (!res.ok) {
      toast(res.error || "Could not clear completed tasks.", "error");
      return;
    }
    toast(`Cleared ${res.removed} completed task${res.removed === 1 ? "" : "s"}.`);
    await refreshTasks();
  }

  // ------------------------------------------------------------------- notes
  function renderNotes() {
    const notes = state.notes;
    const badge = $("nav-note-badge");
    badge.textContent = String(notes.length);
    badge.style.visibility = notes.length ? "visible" : "hidden";
    $("notes-count").textContent = String(notes.length);

    const list = $("notes-list");
    if (!notes.length) {
      list.innerHTML = `
        <div class="empty-state col-span-full">
          <div class="orb orb-halo size-10"></div>
          <h3 class="mt-4 font-display text-[18px] font-semibold text-sage">No saved notes yet</h3>
          <p class="mt-1.5 max-w-[320px] text-[12.5px] leading-relaxed text-smoke">Jot something down on the left and it will appear here. Notes are stored locally in SQLite.</p>
        </div>`;
      return;
    }

    list.innerHTML = notes.map((note) => `
      <article class="note-card" data-note-id="${Number(note.id)}">
        <div class="flex items-start justify-between gap-3">
          <h3 class="break-words font-display text-[15px] font-semibold leading-snug text-sage">${esc(note.title)}</h3>
          <button type="button" class="icon-btn task-del" data-action="delete-note" data-id="${Number(note.id)}"
            aria-label="Delete note ${Number(note.id)}" title="Delete note">${icon("trash", "size-4")}</button>
        </div>
        ${note.body ? `<p class="note-body">${esc(note.body)}</p>` : ""}
        <div class="mt-auto flex items-center gap-1.5 pt-1 text-[10.5px] text-dim">
          ${icon("clock", "size-3")} #${Number(note.id)} · ${esc(timeAgo(note.created_at) || "just now")}
        </div>
      </article>`).join("");
  }

  async function refreshNotes() {
    try {
      const res = parse(await call("get_notes"), { ok: false, notes: [] });
      if (!res.ok) {
        toast(res.error || "Could not load notes.", "error");
        return;
      }
      state.notes = Array.isArray(res.notes) ? res.notes : [];
      renderNotes();
    } catch (error) {
      toast("Could not load notes.", "error");
    }
  }

  async function addNoteFromForm() {
    const titleInput = $("note-title-input");
    const bodyInput = $("note-body-input");
    const title = titleInput.value.trim();
    const body = bodyInput.value.trim();
    if (!title && !body) {
      toast("Write a title or some text first.", "error");
      bodyInput.focus();
      return;
    }
    const button = document.querySelector("#notes-form button[type=submit]");
    if (button) button.disabled = true;
    try {
      const res = parse(await call("add_note", title, body), { ok: false });
      if (!res.ok) {
        toast(res.error || "Could not save that note.", "error");
        return;
      }
      titleInput.value = "";
      bodyInput.value = "";
      toast("Note saved.");
      await refreshNotes();
    } catch (error) {
      toast("Could not save that note.", "error");
    } finally {
      if (button) button.disabled = false;
      titleInput.focus();
    }
  }

  async function deleteNote(id) {
    const res = parse(await call("delete_note", id), { ok: false });
    if (!res.ok) {
      toast(res.error || "Could not delete that note.", "error");
      return;
    }
    toast(`Note #${id} deleted.`);
    await refreshNotes();
  }

  // -------------------------------------------------------------------- chat
  function inlineFormat(raw) {
    let text = esc(raw);
    text = text.replace(/`([^`]+)`/g, "<code>$1</code>");
    text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    return text;
  }

  function formatAssistantBody(text) {
    const lines = String(text ?? "").replace(/\r\n/g, "\n").split("\n");
    const html = [];
    let paragraph = [];
    let list = [];

    const flushParagraph = () => {
      if (paragraph.length) {
        html.push(`<p>${paragraph.map(inlineFormat).join("<br>")}</p>`);
        paragraph = [];
      }
    };
    const flushList = () => {
      if (list.length) {
        html.push(`<ul>${list.map((item) => `<li>${inlineFormat(item)}</li>`).join("")}</ul>`);
        list = [];
      }
    };

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        flushParagraph();
        flushList();
      } else if (/^[-•*]\s+/.test(trimmed)) {
        flushParagraph();
        list.push(trimmed.replace(/^[-•*]\s+/, ""));
      } else {
        flushList();
        paragraph.push(line);
      }
    }
    flushParagraph();
    flushList();
    return html.join("");
  }

  function sourceLabel(source) {
    if (source === "ollama") return "Local model";
    if (source === "builtin") return "Built-in skill";
    return source || "Built-in skill";
  }

  function messageRowHtml(message) {
    const isUser = message.role === "user";
    const avatar = isUser
      ? `<div class="msg-avatar is-user">${esc(state.profile.initials || "U")}</div>`
      : `<div class="msg-avatar is-ai"></div>`;
    const body = isUser
      ? esc(message.content).replace(/\n/g, "<br>")
      : formatAssistantBody(message.content);
    const meta = isUser
      ? `You · ${esc(formatMessageTime(message.created_at))}`
      : `${esc(sourceLabel(message.source))} · ${esc(formatMessageTime(message.created_at))}`;
    return `
      <div class="msg-row ${isUser ? "is-user msg-user" : "msg-ai"}">
        ${avatar}
        <div class="msg-wrap">
          <div class="msg-bubble msg-body">${body}</div>
          <div class="msg-meta">${meta}</div>
        </div>
      </div>`;
  }

  function typingRowHtml() {
    return `
      <div class="msg-row msg-ai" id="chat-typing">
        <div class="msg-avatar is-ai"></div>
        <div class="msg-wrap">
          <div class="msg-bubble msg-body">
            <span class="typing"><span></span><span></span><span></span></span>
          </div>
        </div>
      </div>`;
  }

  function chatEmptyHtml() {
    return `
      <div class="flex h-full min-h-[280px] flex-col items-center justify-center px-4 text-center">
        <div class="orb orb-halo size-14"></div>
        <h3 class="mt-6 font-display text-[23px] font-semibold tracking-[-0.02em] text-sage">How can I help?</h3>
        <p class="mt-2 max-w-[410px] text-[13px] leading-relaxed text-smoke">Ask me to manage tasks, save notes, check your system or do quick math — everything runs right here on your machine.</p>
        <div class="mt-4 flex flex-wrap items-center justify-center gap-2 text-[11px] text-dim">
          <span class="chip">Tasks</span><span class="chip">Notes</span><span class="chip">System</span><span class="chip">Math</span>
        </div>
      </div>`;
  }

  function renderChat() {
    const box = $("chat-messages");
    if (!state.messages.length && !state.chatBusy) {
      box.innerHTML = chatEmptyHtml();
    } else {
      box.innerHTML = state.messages.map(messageRowHtml).join("") + (state.chatBusy ? typingRowHtml() : "");
    }
    scrollChatToBottom();
  }

  function scrollChatToBottom() {
    const box = $("chat-messages");
    if (!box) return;
    box.scrollTop = box.scrollHeight;
    window.requestAnimationFrame(() => {
      box.scrollTop = box.scrollHeight;
    });
  }

  function updateChatControls() {
    const input = $("chat-input");
    const send = $("chat-send-btn");
    input.placeholder = state.chatBusy ? "SMOKE is thinking…" : "Message SMOKE…";
    send.disabled = state.chatBusy;
    send.classList.toggle("opacity-60", state.chatBusy);
  }

  async function refreshMessages() {
    try {
      const res = parse(await call("get_messages"), { ok: false, messages: [] });
      if (!res.ok) return;
      state.messages = Array.isArray(res.messages) ? res.messages : [];
      renderChat();
    } catch (error) {
      // Leave whatever is on screen; the next interaction will surface errors.
    }
  }

  async function clearChat() {
    if (state.chatBusy) {
      toast("Hold on — SMOKE is still replying.");
      return;
    }
    if (!state.messages.length) {
      toast("Chat is already empty.");
      return;
    }
    const res = parse(await call("clear_messages"), { ok: false });
    if (!res.ok) {
      toast(res.error || "Could not clear chat history.", "error");
      return;
    }
    state.messages = [];
    renderChat();
    toast("Chat history cleared.");
  }

  async function refreshChat() {
    if (state.assistantRefreshing) return;
    if (state.chatBusy) {
      toast("Hold on — SMOKE is still replying.");
      return;
    }
    const button = $("chat-refresh-btn");
    const spinIcon = $("chat-refresh-icon");
    state.assistantRefreshing = true;
    if (button) button.disabled = true;
    if (spinIcon) spinIcon.classList.add("refresh-spin");
    try {
      const res = parse(await call("get_messages"), { ok: false, messages: [] });
      if (!res.ok) {
        toast(res.error || "Could not refresh the chat.", "error");
        return;
      }
      state.messages = Array.isArray(res.messages) ? res.messages : [];
      renderChat();
      updateChatControls();
      if (state.view === "assistant") $("chat-input").focus();
      toast("Chat refreshed.");
    } catch (error) {
      toast("Could not refresh the chat.", "error");
    } finally {
      state.assistantRefreshing = false;
      if (button) button.disabled = false;
      if (spinIcon) spinIcon.classList.remove("refresh-spin");
    }
  }

  function autoResizeChatInput() {
    const input = $("chat-input");
    input.style.height = "auto";
    const next = Math.min(Math.max(input.scrollHeight, 48), 144);
    input.style.height = `${next}px`;
  }

  async function sendChat(rawText) {
    const message = String(rawText ?? "").trim();
    if (!message || state.chatBusy || state.focusLock.unlocking) return;
    const input = $("chat-input");
    // While Focus Lock is active the Assistant bar doubles as the discreet
    // recovery input. When unlocked, the same text is answered as normal math.
    if (state.focusLock.active && isEscapeMessage(message)) {
      input.value = "";
      autoResizeChatInput();
      beginObsidianRelease();
      return;
    }
    input.value = "";
    autoResizeChatInput();

    state.chatBusy = true;
    updateChatControls();
    state.messages.push({
      id: `temp-${Date.now()}`,
      role: "user",
      content: message,
      source: "",
      created_at: new Date().toISOString(),
    });
    renderChat();

    const requestId = `req-${++state.requestSeq}`;
    try {
      state.bridge.send_message(message, requestId);
    } catch (error) {
      state.chatBusy = false;
      updateChatControls();
      toast("Could not send that message.", "error");
      renderChat();
    }
  }

  function onReplyReady(requestId, reply, metaJson) {
    const meta = parse(metaJson, {});
    state.chatBusy = false;
    state.messages.push({
      id: `reply-${Date.now()}`,
      role: "assistant",
      content: reply,
      source: meta.source || "builtin",
      created_at: new Date().toISOString(),
    });
    updateChatControls();
    renderChat();
    if (meta.model_status) applyModelStatus(meta.model_status);
    if (Array.isArray(meta.changed)) {
      if (meta.changed.includes("tasks")) refreshTasks();
      if (meta.changed.includes("notes")) refreshNotes();
    }
    if (state.view === "assistant") window.setTimeout(() => $("chat-input").focus(), 40);
  }

  // ------------------------------------------------------------ model status
  function applyModelStatus(info) {
    if (!info) return;
    state.model = Object.assign({}, state.model, info);
    const available = Boolean(info.available);
    const modelName = info.model || "local";

    const badge = $("chat-model-badge");
    const detail = $("chat-model-detail");
    const sidebarLabel = $("sidebar-model-label");
    const sidebarDetail = $("sidebar-model-detail");
    const dot = $("sidebar-model-dot");

    if (available) {
      badge.textContent = `Local model · ${modelName}`;
      badge.className = "chip chip-mint";
      detail.textContent = "Local model ready — open-ended chat is available.";
      sidebarLabel.textContent = modelName;
      sidebarDetail.textContent = "Running locally";
      dot.className = "mt-1.5 size-2 shrink-0 rounded-full bg-mint shadow-[0_0_10px_rgba(85,217,154,0.8)]";
    } else {
      badge.textContent = "Built-in skills";
      badge.className = "chip chip-ice";
      detail.textContent = "Tasks, notes, system status, math and more — all local.";
      sidebarLabel.textContent = "Built-in skills";
      sidebarDetail.textContent = "Ready offline";
      dot.className = "mt-1.5 size-2 shrink-0 rounded-full bg-mint/80 shadow-[0_0_10px_rgba(85,217,154,0.5)]";
    }
  }

  // --------------------------------------------------------------- telemetry
  function percentHtml(value) {
    return `${Math.round(Number(value) || 0)}<span class="ml-0.5 text-[17px] font-medium text-smoke">%</span>`;
  }

  function shortTime(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleString([], { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  }

  function applyTelemetry(data) {
    if (!data) return;
    state.telemetry = data;
    const cpu = Number(data.cpu || 0);
    const ram = Number(data.ram || 0);
    const disk = Number(data.disk || 0);

    $("tel-cpu").innerHTML = percentHtml(cpu);
    $("tel-cpu-sub").textContent = data.cpu_cores ? `${data.cpu_cores} logical cores` : "Processor";
    $("tel-cpu-state").textContent = cpu >= 85 ? "Working hard" : cpu >= 55 ? "Busy" : cpu >= 20 ? "Steady" : "Idle";
    $("tel-cpu-bar").style.width = `${Math.max(0, Math.min(100, cpu))}%`;
    $("tel-cpu").title = `Live CPU load: ${cpu.toFixed(1)}%`;

    $("tel-ram").innerHTML = percentHtml(ram);
    const usableRam = Number(data.ram_total_gb || 0);
    const installedRam = Number(data.ram_installed_gb || 0);
    let ramSub = "Memory in use";
    if (usableRam) {
      ramSub = `${data.ram_used_gb} / ${usableRam} GB`;
      if (installedRam > usableRam + 0.05) ramSub += ` · ${installedRam} GB installed`;
    }
    $("tel-ram-sub").textContent = ramSub;
    $("tel-ram-sub").title = installedRam
      ? `${installedRam} GB RAM installed, ${usableRam} GB usable (rest reserved by hardware)`
      : "";
    $("tel-ram-state").textContent = ram >= 85 ? "Under pressure" : ram >= 60 ? "Comfortable" : "Plenty free";
    $("tel-ram-bar").style.width = `${Math.max(0, Math.min(100, ram))}%`;
    $("tel-ram").title = `Live RAM in use: ${data.ram_used_gb} / ${usableRam} GB usable`;

    const screenSince = shortTime(data.screen_started);
    const booted = shortTime(data.boot_time);
    const uptimeTip = `Screen time this session: ${data.screen_label || "—"}${screenSince ? ` (since ${screenSince})` : ""}` +
      `\nPC uptime since boot: ${data.uptime_label || "—"}${booted ? ` (booted ${booted})` : ""}`;
    $("tel-uptime").textContent = data.screen_label || data.uptime_label || "—";
    $("tel-uptime").title = uptimeTip;
    $("tel-uptime-card").title = uptimeTip;
    $("tel-host").textContent = data.hostname || "This machine";
    $("tel-host").title = `${data.system || ""} ${data.release || ""}`.trim();
    $("tel-proc-state").textContent = data.process_count ? `${data.process_count} processes` : "— processes";
    $("tel-proc-state").title = `PC uptime since boot: ${data.uptime_label || "—"}${booted ? ` · booted ${booted}` : ""}`;
    $("tel-disk-bar").style.width = `${Math.max(0, Math.min(100, disk))}%`;
    $("tel-disk-label").textContent = data.disk_total_gb ? `Storage ${Math.round(disk)}%` : "Storage —";
    const driveTip = (data.disk_drives || [])
      .map((drive) => `${drive.device} ${drive.used_gb} / ${drive.total_gb} GB (${Math.round(drive.percent)}%)`)
      .join("\n");
    $("tel-disk-label").title = data.disk_total_gb
      ? `${data.disk_used_gb} / ${data.disk_total_gb} GB used across fixed drives${driveTip ? `\n${driveTip}` : ""}`
      : "";

    const careStatus = $("tel-care-status");
    const careHealth = $("tel-care-health");
    if (careStatus) {
      const when = data.care_last_at ? ` · ${data.care_last_at}` : "";
      careStatus.textContent = `Auto-care: ${data.care_last || "Watching system"}${when}`;
      careStatus.title = `SMOKE trims its own memory on a schedule and during memory/CPU pressure. It never closes other apps or touches your files. Care actions so far: ${data.care_actions || 0}.`;
    }
    if (careHealth) {
      const hasHealth = data.health !== undefined && data.health !== null;
      careHealth.textContent = hasHealth ? `System health ${data.health}% · ${data.health_label || ""}` : "System health —";
      careHealth.title = data.cpu_avg !== undefined && data.cpu_avg !== null
        ? `Rolling averages — CPU ${data.cpu_avg}%, RAM ${data.ram_avg}%`
        : "";
    }

    if (data.error) {
      $("tel-cpu-state").textContent = "Unavailable";
      $("tel-ram-state").textContent = "Unavailable";
      if (careStatus) careStatus.textContent = "Auto-care: telemetry unavailable";
    }
  }

  // -------------------------------------------------------------- focus timer
  function formatFocusClock(secondsValue) {
    const remaining = Math.max(0, Math.ceil(secondsValue));
    const minutes = Math.floor(remaining / 60);
    const seconds = remaining % 60;
    return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
  }

  function focusStateLabel(focus) {
    if (focus.running) return "Focusing";
    if (focus.remaining <= 0.05) return "Complete";
    if (focus.remaining < focus.minutes * 60) return "Paused";
    return "Ready";
  }

  function focusToggleLabel(focus) {
    if (focus.running) return "Pause";
    if (focus.remaining <= 0.05) return "Start again";
    if (focus.remaining < focus.minutes * 60) return "Resume";
    return "Start focus";
  }

  function updateFocusUI() {
    const focus = state.focus;
    const locked = state.focusLock.active;
    const unlocking = state.focusLock.unlocking;
    const total = focus.minutes * 60;
    const clock = formatFocusClock(focus.remaining);
    const ratio = total > 0 ? Math.max(0, Math.min(1, focus.remaining / total)) : 0;
    const dashOffset = String(FOCUS_CIRCUMFERENCE * (1 - ratio));
    const ringOpacity = focus.remaining <= 0.05 ? "0.35" : "1";
    const label = focusStateLabel(focus);
    const toggleHtml = `${icon(focus.running ? "pause" : "play", "size-4")}<span>${focusToggleLabel(focus)}</span>`;
    const toggleState = `${focus.running ? "pause" : "play"}|${focusToggleLabel(focus)}`;

    // Overview card
    const timeEl = $("focus-time");
    if (timeEl) timeEl.textContent = clock;
    const ring = $("focus-ring");
    if (ring) {
      ring.style.strokeDashoffset = dashOffset;
      ring.style.opacity = ringOpacity;
    }
    const stateEl = $("focus-state");
    if (stateEl) stateEl.textContent = label;

    // Dedicated Focus Timer section (same session, same ticker — not a second timer)
    const viewTime = $("focus-view-time");
    if (viewTime) viewTime.textContent = clock;
    const viewRing = $("focus-view-ring");
    if (viewRing) {
      viewRing.style.strokeDashoffset = dashOffset;
      viewRing.style.opacity = ringOpacity;
    }
    const viewState = $("focus-view-state");
    if (viewState) viewState.textContent = label;

    const subtitle = focus.running
      ? "Focus Lock is on — stay with it."
      : focus.remaining <= 0.05
        ? "Session complete. Take a breath."
        : locked
          ? "Paused — Focus Lock stays active until you finish or unlock."
          : "Deep work, one block at a time.";
    const subtitleEl = $("focus-subtitle");
    if (subtitleEl) subtitleEl.textContent = subtitle;
    const viewSubtitle = $("focus-view-subtitle");
    if (viewSubtitle) viewSubtitle.textContent = subtitle;

    // Only rewrite the buttons when the label actually changes (a running
    // session used to recreate both SVGs four times a second for nothing).
    ["focus-toggle", "focus-view-toggle"].forEach((id) => {
      const btn = $(id);
      if (!btn || btn.dataset.toggleState === toggleState) return;
      btn.dataset.toggleState = toggleState;
      btn.innerHTML = toggleHtml;
    });

    // Focus Lock indicators
    document.body.classList.toggle("is-focus-locked", locked);
    syncHostFocusLock(locked);
    const sidebarCard = $("sidebar-focus-lock");
    if (sidebarCard) sidebarCard.hidden = !locked;
    const focusNavLock = $("nav-focus-indicator");
    if (focusNavLock) focusNavLock.hidden = !locked;
    const sidebarTime = $("sidebar-focus-time");
    if (sidebarTime) {
      sidebarTime.textContent = focus.running ? `${clock} remaining` : locked ? `Paused · ${clock}` : clock;
    }
    const headerChip = $("header-focus-lock");
    if (headerChip) headerChip.hidden = !locked;
    const headerTime = $("header-focus-time");
    if (headerTime) headerTime.textContent = clock;
    const viewLock = $("focus-view-lock");
    if (viewLock) viewLock.hidden = !locked;

    const lockBadge = $("focus-lock-badge");
    if (lockBadge) {
      lockBadge.textContent = unlocking ? "Unlocking" : locked ? "Active" : "Standby";
      lockBadge.className = `chip ${locked ? "chip-mint" : "chip-ice"}`;
    }
    const lockSubtitle = $("focus-lock-subtitle");
    if (lockSubtitle) {
      lockSubtitle.textContent = unlocking
        ? "Obsidian Heart Protocol is releasing the lock…"
        : locked
          ? "Active — navigation is limited to the five workspace sections."
          : "Inactive — normal navigation.";
    }
    document.querySelectorAll(".focus-mode").forEach((btn) => {
      btn.classList.toggle("is-active", Number(btn.dataset.minutes) === focus.minutes);
      btn.disabled = locked;
      btn.title = locked ? "Finish or unlock this session before changing its length" : "";
    });

    document.querySelectorAll(".nav-btn").forEach((btn) => {
      const allowed = FOCUS_LOCK_ALLOWED_VIEWS.includes(btn.dataset.view);
      btn.classList.toggle("is-locked", locked && !allowed);
      if (locked && !allowed) btn.setAttribute("aria-disabled", "true");
      else btn.removeAttribute("aria-disabled");
    });
  }

  function activateFocusLock() {
    if (state.focusLock.active) return;
    state.focusLock.active = true;
    state.focusLock.unlocking = false;
    if (!FOCUS_LOCK_ALLOWED_VIEWS.includes(state.view)) setView("focus");
    persistFocusState();
    toast("Focus Lock active — stay inside the workspace until the session ends.");
  }

  function releaseFocusLock() {
    if (!state.focusLock.active && !state.focusLock.unlocking) return false;
    state.focusLock.active = false;
    state.focusLock.unlocking = false;
    persistFocusState();
    updateFocusUI();
    return true;
  }

  function pulseLockIndicators() {
    ["header-focus-lock", "sidebar-focus-lock"].forEach((id) => {
      const el = $(id);
      if (!el || el.hidden) return;
      el.classList.remove("is-denied");
      void el.offsetWidth;
      el.classList.add("is-denied");
      window.setTimeout(() => el.classList.remove("is-denied"), 420);
    });
  }

  // Snapshot of the focus session for the host: saved to disk while Focus
  // Lock is active so a crash, restart or forced close cannot drop the lock.
  function focusSnapshot() {
    const focus = state.focus;
    return {
      active: state.focusLock.active === true,
      running: focus.running === true,
      remaining: Number.isFinite(focus.remaining) ? Math.max(0, focus.remaining) : 0,
      endsAt: focus.running ? Number(focus.endsAt) || 0 : 0,
      minutes: Number(focus.minutes) || 25,
      savedAt: Date.now(),
    };
  }

  function persistFocusState() {
    const bridge = state.bridge;
    if (!bridge || typeof bridge.save_focus_state !== "function") return;
    try {
      bridge.save_focus_state(JSON.stringify(focusSnapshot()));
    } catch (error) {
      // Persistence is best-effort; the in-memory lock stays in force.
    }
  }

  // Let the Qt host know whether the window is focused-locked. Any lock
  // transition also refreshes the saved session so the host can restore it.
  let hostLockState = null;

  function syncHostFocusLock(locked) {
    if (hostLockState === locked) return;
    const bridge = state.bridge;
    if (!bridge) {
      hostLockState = null;
      return;
    }
    persistFocusState();
    if (typeof bridge.set_focus_lock_locked !== "function") {
      hostLockState = null;
      return;
    }
    try {
      bridge.set_focus_lock_locked(locked);
      hostLockState = locked;
    } catch (error) {
      hostLockState = null;
    }
  }

  let closeBlockNoticeAt = 0;

  function notifyCloseBlocked() {
    if (!state.focusLock.active) return;
    pulseLockIndicators();
    const now = Date.now();
    if (now - closeBlockNoticeAt < 700) return;
    closeBlockNoticeAt = now;
    toast("Focus Lock is active — finish the session or unlock before closing.", "error");
  }

  let windowActionNoticeAt = 0;

  function notifyWindowActionBlocked() {
    if (!state.focusLock.active) return;
    pulseLockIndicators();
    const now = Date.now();
    if (now - windowActionNoticeAt < 700) return;
    windowActionNoticeAt = now;
    toast("Focus Lock is active — minimize and maximize are locked until you unlock.", "error");
  }

  function stopFocusTicker() {
    if (state.focus.timerId) {
      window.clearInterval(state.focus.timerId);
      state.focus.timerId = null;
    }
  }

  function pauseRunningFocus() {
    const focus = state.focus;
    if (!focus.running) return;
    focus.remaining = Math.max(0, (focus.endsAt - Date.now()) / 1000);
    focus.running = false;
    focus.endsAt = 0;
    stopFocusTicker();
    persistFocusState();
  }

  // The ticker still wakes every 250 ms so sessions end on time, but the DOM is
  // only redrawn when the visible second changes. This keeps a running session
  // near-idle on CPU (the old ring transition + pulse animation pegged a core).
  let lastTickedSecond = -1;

  function tickFocus() {
    const focus = state.focus;
    if (!focus.running) return;
    const remainingMs = focus.endsAt - Date.now();
    focus.remaining = Math.max(0, remainingMs / 1000);
    if (remainingMs <= 0) {
      focus.running = false;
      focus.remaining = 0;
      focus.endsAt = 0;
      stopFocusTicker();
      if (state.focusLock.active || state.focusLock.unlocking) {
        releaseFocusLock();
        toast("Focus session complete. Focus Lock released. Nice work.");
      } else {
        updateFocusUI();
        toast("Focus session complete. Nice work.");
      }
      return;
    }
    const second = Math.ceil(focus.remaining);
    if (second === lastTickedSecond) return;
    lastTickedSecond = second;
    updateFocusUI();
  }

  function startFocusTicker() {
    stopFocusTicker();
    lastTickedSecond = -1;
    state.focus.timerId = window.setInterval(tickFocus, 250);
  }

  function toggleFocus() {
    const focus = state.focus;
    if (state.focusLock.unlocking) return;
    if (focus.running) {
      pauseRunningFocus();
      // Pausing keeps Focus Lock active: the session is still in progress.
      updateFocusUI();
      return;
    }
    if (focus.remaining <= 0.05) focus.remaining = focus.minutes * 60;
    focus.running = true;
    focus.endsAt = Date.now() + focus.remaining * 1000;
    startFocusTicker();
    if (!state.focusLock.active) activateFocusLock();
    updateFocusUI();
    // Resuming a paused locked session must update the saved end time too.
    persistFocusState();
  }

  function resetFocus() {
    if (state.focusLock.unlocking) return;
    stopFocusTicker();
    const focus = state.focus;
    focus.running = false;
    focus.endsAt = 0;
    focus.remaining = focus.minutes * 60;
    persistFocusState();
    updateFocusUI();
    // Resetting never bypasses Focus Lock; it only restarts the block.
    if (state.focusLock.active) toast("Timer reset — Focus Lock stays active.");
  }

  function setFocusMinutes(minutes) {
    if (state.focusLock.active || state.focusLock.unlocking) {
      toast("Finish or unlock the current focus session before changing its length.", "error");
      return;
    }
    stopFocusTicker();
    const focus = state.focus;
    focus.minutes = minutes;
    focus.running = false;
    focus.endsAt = 0;
    focus.remaining = minutes * 60;
    updateFocusUI();
  }

  function startFocusFromHero() {
    if (state.focus.running) {
      toast("Focus timer is already running.");
    } else {
      toggleFocus();
    }
    const target = $("focus-toggle");
    if (target && typeof target.scrollIntoView === "function") {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  // Restore a Focus Lock session saved by the host (restart / watchdog
  // relaunch / page reload). A running countdown resumes from its saved end
  // time; a paused session stays locked until it is finished or recovered.
  function restoreFocusSession(saved) {
    const focus = state.focus;
    if (!saved || saved.active !== true) {
      updateFocusUI();
      return false;
    }
    const minutes = Number(saved.minutes);
    if (Number.isFinite(minutes) && minutes > 0) {
      focus.minutes = Math.min(600, Math.max(1, minutes));
    }
    if (saved.running === true) {
      const endsAt = Number(saved.endsAt) || 0;
      const remainingMs = Math.min(endsAt - Date.now(), focus.minutes * 60 * 1000);
      if (remainingMs > 0) {
        focus.remaining = remainingMs / 1000;
        focus.running = true;
        focus.endsAt = endsAt;
        state.focusLock.active = true;
        state.focusLock.unlocking = false;
        if (!FOCUS_LOCK_ALLOWED_VIEWS.includes(state.view)) setView("overview");
        startFocusTicker();
        updateFocusUI();
        toast("Focus Lock resumed — session still in progress.");
        return true;
      }
      // The countdown finished while SMOKE was closed: release cleanly.
      focus.remaining = 0;
      focus.running = false;
      focus.endsAt = 0;
      state.focusLock.active = false;
      state.focusLock.unlocking = false;
      updateFocusUI();
      persistFocusState();
      toast("Focus session complete. Focus Lock released. Nice work.");
      return false;
    }
    const remaining = Number(saved.remaining);
    focus.running = false;
    focus.endsAt = 0;
    focus.remaining = Number.isFinite(remaining)
      ? Math.max(0, Math.min(remaining, focus.minutes * 60))
      : focus.minutes * 60;
    state.focusLock.active = true;
    state.focusLock.unlocking = false;
    if (!FOCUS_LOCK_ALLOWED_VIEWS.includes(state.view)) setView("overview");
    updateFocusUI();
    toast("Focus Lock resumed — session is still active.");
    return true;
  }

  // --------------------------------------------------- Focus Lock recovery
  function beginObsidianRelease() {
    if (!state.focusLock.active || state.focusLock.unlocking) return;
    state.focusLock.unlocking = true;
    // Freeze the timer at the moment of recovery; the session stays preserved.
    pauseRunningFocus();
    updateFocusUI();
    playObsidianHeart(() => {
      releaseFocusLock();
      setView("overview");
      toast("Focus Lock released. Welcome back.");
    });
  }

  // ------------------------------------------------------- obsidian heart
  let obsidianHeartRun = null;

  function playObsidianHeart(onComplete) {
    const overlay = $("obsidian-heart");
    if (!overlay) {
      if (typeof onComplete === "function") onComplete();
      return;
    }
    if (obsidianHeartRun) obsidianHeartRun.stop(false);
    overlay.hidden = false;
    overlay.classList.remove("is-leaving", "is-active");
    void overlay.offsetWidth;

    const timers = [];
    let particles = null;
    const run = {
      stop(complete) {
        timers.forEach((id) => window.clearTimeout(id));
        timers.length = 0;
        if (particles) {
          particles();
          particles = null;
        }
        overlay.classList.remove("is-active", "is-leaving");
        overlay.hidden = true;
        if (obsidianHeartRun === run) obsidianHeartRun = null;
        if (complete && typeof onComplete === "function") onComplete();
      },
    };
    obsidianHeartRun = run;

    window.requestAnimationFrame(() => {
      if (obsidianHeartRun === run) overlay.classList.add("is-active");
    });

    const reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!reduceMotion) particles = startHeartParticles($("obsidian-heart-particles"));

    timers.push(window.setTimeout(() => {
      if (obsidianHeartRun === run) overlay.classList.add("is-leaving");
    }, OBSIDIAN_HEART_DURATION - OBSIDIAN_HEART_FADE));
    timers.push(window.setTimeout(() => {
      if (obsidianHeartRun !== run) return;
      run.stop(false);
      if (typeof onComplete === "function") onComplete();
    }, OBSIDIAN_HEART_DURATION));
  }

  function startHeartParticles(canvas) {
    if (!canvas || typeof canvas.getContext !== "function") return null;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;

    let width = window.innerWidth;
    let height = window.innerHeight;
    let rafId = 0;
    let lastDraw = 0;
    // Small, soft and capped: 20 drifting motes (10 on small screens) drawn at
    // CSS resolution and ~24 fps. Plenty for atmosphere, negligible CPU.
    const count = width < 720 ? 10 : 20;
    const palette = ["85, 217, 154", "181, 245, 207", "22, 134, 83"];

    const makeParticle = (seedAnywhere) => ({
      x: Math.random() * width,
      y: seedAnywhere ? Math.random() * height : height + Math.random() * 40,
      radius: 0.9 + Math.random() * 2.2,
      speed: 0.14 + Math.random() * 0.38,
      drift: 0.15 + Math.random() * 0.45,
      phase: Math.random() * Math.PI * 2,
      twinkle: 0.9 + Math.random() * 1.8,
      alpha: 0.24 + Math.random() * 0.55,
      color: palette[Math.floor(Math.random() * palette.length)],
    });
    const particles = Array.from({ length: count }, () => makeParticle(true));

    const resize = () => {
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.max(1, Math.round(width));
      canvas.height = Math.max(1, Math.round(height));
      ctx.setTransform(1, 0, 0, 1, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);

    const frame = (now) => {
      rafId = window.requestAnimationFrame(frame);
      if (now - lastDraw < 41) return; // cap near 24 fps to stay light on CPU
      const delta = lastDraw ? Math.min(0.08, (now - lastDraw) / 1000) : 0.041;
      lastDraw = now;
      ctx.clearRect(0, 0, width, height);
      for (let i = 0; i < particles.length; i += 1) {
        const p = particles[i];
        p.y -= p.speed * 60 * delta;
        p.x += Math.sin((now / 1000) * p.drift + p.phase) * 0.18;
        if (p.y < -12) particles[i] = makeParticle(false);
        const shimmer = 0.65 + 0.35 * Math.sin((now / 1000) * p.twinkle + p.phase);
        const fade = Math.max(0, Math.min(1, p.y / height));
        const alpha = p.alpha * shimmer * (0.35 + 0.65 * (1 - fade));
        ctx.beginPath();
        ctx.fillStyle = `rgba(${p.color}, ${alpha.toFixed(3)})`;
        ctx.arc(p.x, p.y, p.radius, 0, Math.PI * 2);
        ctx.fill();
        if (p.radius > 2.3) {
          ctx.beginPath();
          ctx.fillStyle = `rgba(${p.color}, ${(p.alpha * 0.12).toFixed(3)})`;
          ctx.arc(p.x, p.y, p.radius * 3.2, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    };
    rafId = window.requestAnimationFrame(frame);

    return () => {
      window.cancelAnimationFrame(rafId);
      window.removeEventListener("resize", resize);
      ctx.clearRect(0, 0, width, height);
    };
  }

  // -------------------------------------------------------------- event wiring
  function bindEvents() {
    // Soft cursor-responsive emerald lighting on telemetry cards.
    document.querySelectorAll(".glass-hover").forEach((card) => {
      card.addEventListener("pointermove", (event) => {
        const rect = card.getBoundingClientRect();
        card.style.setProperty("--mx", `${event.clientX - rect.left}px`);
        card.style.setProperty("--my", `${event.clientY - rect.top}px`);
      });
    });

    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => setView(btn.dataset.view));
    });
    $("sidebar-ask-btn").addEventListener("click", () => setView("assistant", { focusInput: true }));

    $("hero-new-task").addEventListener("click", () => setView("tasks", { focusInput: true }));
    $("hero-ask").addEventListener("click", () => setView("assistant", { focusInput: true }));
    $("hero-focus").addEventListener("click", startFocusFromHero);
    $("overview-view-all").addEventListener("click", () => setView("tasks"));

    $("overview-task-form").addEventListener("submit", (event) => {
      event.preventDefault();
      addTaskFromInput($("overview-task-input"));
    });
    $("tasks-form").addEventListener("submit", (event) => {
      event.preventDefault();
      addTaskFromInput($("tasks-input"));
    });

    $("overview-task-list").addEventListener("click", (event) => {
      const button = event.target.closest("[data-action]");
      if (button) handleTaskAction(button.dataset.action, Number(button.dataset.id));
    });
    $("tasks-list").addEventListener("click", (event) => {
      const button = event.target.closest("[data-action]");
      if (button) handleTaskAction(button.dataset.action, Number(button.dataset.id));
    });

    document.querySelectorAll(".filter-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filter = btn.dataset.filter || "all";
        renderTasks();
      });
    });
    $("clear-completed-btn").addEventListener("click", clearCompletedTasks);

    $("notes-form").addEventListener("submit", (event) => {
      event.preventDefault();
      addNoteFromForm();
    });
    $("notes-list").addEventListener("click", (event) => {
      const button = event.target.closest("[data-action='delete-note']");
      if (button) deleteNote(Number(button.dataset.id));
    });

    $("chat-form").addEventListener("submit", (event) => {
      event.preventDefault();
      sendChat($("chat-input").value);
    });
    const chatInput = $("chat-input");
    chatInput.addEventListener("input", autoResizeChatInput);
    chatInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        sendChat(chatInput.value);
      }
    });
    document.querySelectorAll("[data-suggestion]").forEach((btn) => {
      btn.addEventListener("click", () => sendChat(btn.dataset.suggestion));
    });
    $("chat-clear-btn").addEventListener("click", clearChat);
    $("chat-refresh-btn").addEventListener("click", refreshChat);

    $("focus-toggle").addEventListener("click", toggleFocus);
    $("focus-reset").addEventListener("click", resetFocus);
    $("focus-view-toggle").addEventListener("click", toggleFocus);
    $("focus-view-reset").addEventListener("click", resetFocus);
    document.querySelectorAll(".focus-mode").forEach((btn) => {
      btn.addEventListener("click", () => setFocusMinutes(Number(btn.dataset.minutes) || 25));
    });

  }

  // ---------------------------------------------------------------- bootstrap
  function markBridgeUnavailable() {
    $("sidebar-model-label").textContent = "Qt bridge offline";
    $("sidebar-model-detail").textContent = "Launch with python -m smoke";
    $("chat-model-badge").textContent = "No bridge";
    $("chat-model-badge").className = "chip chip-amber";
    $("chat-model-detail").textContent = "This interface needs to be opened inside the SMOKE desktop app.";
    $("chat-messages").innerHTML = `
      <div class="flex h-full min-h-[280px] flex-col items-center justify-center px-4 text-center">
        <div class="orb orb-halo size-14"></div>
        <h3 class="mt-6 font-display text-[22px] font-semibold text-sage">Waiting for the SMOKE backend</h3>
        <p class="mt-2 max-w-[420px] text-[13px] leading-relaxed text-smoke">Open this window with <code class="rounded bg-emerald/25 px-1.5 py-0.5 font-mono text-[12px] text-sage">python -m smoke</code> so the interface can talk to local tasks, notes and telemetry.</p>
      </div>`;
    window.__smokeError = "no-bridge";
  }

  async function bootstrap() {
    try {
      const [profileRaw, tasksRaw, notesRaw, messagesRaw, modelRaw, telemetryRaw, focusRaw] = await Promise.all([
        call("get_profile"),
        call("get_tasks"),
        call("get_notes"),
        call("get_messages"),
        call("get_model_status"),
        call("get_telemetry"),
        call("get_focus_state").catch(() => "{}"),
      ]);
      applyProfile(parse(profileRaw, {}));

      const tasksRes = parse(tasksRaw, { ok: false, tasks: [] });
      const notesRes = parse(notesRaw, { ok: false, notes: [] });
      const messagesRes = parse(messagesRaw, { ok: false, messages: [] });
      state.tasks = Array.isArray(tasksRes.tasks) ? tasksRes.tasks : [];
      state.notes = Array.isArray(notesRes.notes) ? notesRes.notes : [];
      state.messages = Array.isArray(messagesRes.messages) ? messagesRes.messages : [];

      applyModelStatus(parse(modelRaw, {}));
      applyTelemetry(parse(telemetryRaw, {}));

      renderTasks();
      renderNotes();
      renderChat();
      updateChatControls();
      restoreFocusSession(parse(focusRaw, {}));
      state.ready = true;
      window.__smokeReady = true;
    } catch (error) {
      window.__smokeError = String(error);
      toast("Could not connect to the local backend.", "error");
      // Keep the host window consistent with the UI on a failed bootstrap.
      syncHostFocusLock(state.focusLock.active);
    }
  }

  function initBridge() {
    if (typeof qt === "undefined" || !qt.webChannelTransport || typeof QWebChannel === "undefined") {
      markBridgeUnavailable();
      return;
    }
    new QWebChannel(qt.webChannelTransport, (channel) => {
      const bridge = channel.objects.smoke;
      if (!bridge) {
        markBridgeUnavailable();
        return;
      }
      state.bridge = bridge;
      // The host may already be holding the lock from a saved session; the
      // bootstrap restore reconciles it and starts the watchdog when needed.
      bridge.replyReady.connect(onReplyReady);
      bridge.telemetryUpdated.connect((raw) => applyTelemetry(parse(raw, {})));
      bridge.modelStatusChanged.connect((raw) => applyModelStatus(parse(raw, {})));
      bridge.dataChanged.connect((domain) => {
        if (domain === "tasks") refreshTasks();
        else if (domain === "notes") refreshNotes();
        else if (domain === "messages") refreshMessages();
      });
      bootstrap();
    });
  }

  function init() {
    bindEvents();
    updateClock();
    window.setInterval(updateClock, 1000);
    window.setInterval(updateGreeting, 60000);
    updateGreeting();
    updateFocusUI();
    applyModelStatus(state.model);
    renderTasks();
    renderNotes();
    renderChat();
    updateChatControls();
    initBridge();

    // Small read-only handle for debugging / automated UI checks.
    window.__smoke = {
      get state() { return state; },
      call,
      refreshTasks,
      refreshNotes,
      refreshMessages,
      refreshChat,
      setView,
      isEscapeMessage,
      notifyCloseBlocked,
      notifyWindowActionBlocked,
      focusSnapshot,
      persistFocusState,
      restoreFocusSession,
    };
  }

  init();
})();
