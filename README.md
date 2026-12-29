# SMOKE

**SMOKE — Personal Intelligence, running locally**

A local-first personal desktop assistant for Windows, macOS and Linux. It runs as a native PySide6 window with a modern glass-style interface (Qt WebEngine + Tailwind CSS v4), backed by Python, SQLite and `psutil`. Everything is stored on your machine — no account, no cloud.

- **Landing page:** <https://smoke-assistant.vercel.app/>
- **Interactive web demo:** <https://smoke-assistant.vercel.app/demo/>
- **Download for Windows (portable, v0.2.0, ~215 MB):** <https://github.com/asirchryssoprase20-source/SMOKE/releases/latest>
- **Portfolio case study:** <https://asir-tech-port.vercel.app/projects/smoke>

The interface uses the **Emerald Obsidian** design system (Deep Obsidian `#080D0B`, Shadow Forest `#101B16`, Dark Emerald `#14251C`, Emerald Green `#168653`, Electric Mint `#55D99A`, Pale Sage `#B5F5CF`, Smoky Grey `#82958A`, Soft White `#E5EEE8`), centralised in `smoke/config.py` (`COLORS`) and the Tailwind `@theme` tokens in `smoke/web/input.css`. The brand mark (`smoke/web/icon.svg` and the inline sidebar logo) is an orbital emerald orb carrying an S monogram.

## Try SMOKE

- **Landing page** — screenshots captured from the real portable desktop build, feature overview and download links at <https://smoke-assistant.vercel.app/>.
- **Interactive web demo** — a browser-only version of the interface at <https://smoke-assistant.vercel.app/demo/>. Tasks, notes, chat, focus timer, Focus Lock and built-in assistant skills are ported to JavaScript; data stays in your browser's `localStorage` (backed by a `QWebChannel` shim instead of Python) and telemetry is simulated. It needs a screen about 1000 px wide or more.
- **Windows portable build** — download `SMOKE-v0.2.0-Windows-Portable.zip` from the [latest release](https://github.com/asirchryssoprase20-source/SMOKE/releases/latest). On the other PC, right-click the ZIP → **Extract All** (don't run from inside the ZIP), keep `SMOKE.exe` and `_internal\` together in the extracted `SMOKE-Portable` folder, then double-click `SMOKE.exe`. It bundles Python and the app source and needs no installer. On first launch it also puts a **SMOKE** shortcut on the Desktop automatically.

The site source lives in [`site/`](site/). To preview it locally, serve that folder with any static server, for example:

```powershell
python -m http.server 4173 -d site
# open http://localhost:4173/ or http://localhost:4173/demo/
```

The web demo is a lightweight preview; the portable desktop build is the real local-first application with SQLite storage and live system telemetry.

## What works

- **Overview dashboard** — greeting, live CPU / RAM / storage / screen-time telemetry with automatic self-care, quick task entry, task preview and a 25 / 15 / 5 minute focus timer.
- **Tasks** — add, complete, delete, filter (All / Open / Done) and clear completed tasks. Stored in SQLite.
- **Notes** — quick-capture notes with optional title (auto-titled from the body), delete. Stored in SQLite.
- **Assistant** — built-in skills that work offline and actually control the app:
  - tasks: "add task Review the proposal", "show tasks", "done 3", "delete task 3", "clear completed"
  - notes: "note Buy batteries for the sensor", "show notes", "delete note 2"
  - system: "system status" (real CPU load, RAM used/usable/installed, storage across fixed drives, processes, system uptime, session screen time, health and auto-care)
  - math: "calculate (48 * 12) / 3"
  - time/date: "what time is it", "what's the date"
  - greeting / help: "hey", "help"
- **Focus Lock** — starting or resuming a focus session turns Focus Lock on. The sidebar, header and Focus Timer view show a clear lock state, and navigation is restricted to Overview, Tasks, Notes, Assistant and Focus Timer. The countdown is the same single timer and keeps running accurately while you move between those views. Pausing keeps the lock, Reset restarts the block without releasing it, and changing the session length is disabled until the session ends or is unlocked. Finishing the countdown releases the lock automatically. While Focus Lock is active, the title-bar **minimize** and **maximize/restore** buttons do nothing, and closing the window with the **X** button, **Alt+F4** or the taskbar Close command is refused with a short explanation; the title-bar buttons and closing work normally again as soon as the lock is released (recovery or session end). While a session is active it is also saved to `focus_lock.json` in the data folder: if SMOKE is closed, ended from Task Manager or the PC restarts, the next launch restores the lock and the remaining time (if the countdown already finished while SMOKE was closed, the lock is released cleanly). A small watchdog process relaunches SMOKE once if it is killed mid-session, and the desktop window is kept always-on-top and asks Windows to return focus to SMOKE when another app takes it. While the lock is active, low-level Windows input hooks (installed only for the duration of the lock and removed when it is released) also swallow the Windows keys and Win combinations (Start, Win+D, Win+Tab, Win+E/R/L, virtual desktops), Alt+Tab / Alt+Shift+Tab / Ctrl+Alt+Tab, Alt+Esc, Ctrl+Esc, Alt+F4, Alt+Space, hardware sleep/browser/launch keys, and mouse clicks outside SMOKE's own windows (taskbar, desktop, other apps). **Task Manager remains deliberately usable**: Ctrl+Shift+Esc still opens it, clicks inside it work, SMOKE drops its always-on-top state and does not steal focus while a Task Manager window is open, and ending SMOKE from it is still possible (the lock returns on the next launch or watchdog relaunch). Honest limits: Ctrl+Alt+Del and the secure desktop cannot be blocked by a normal user-mode app, precision-touchpad/touch gestures handled directly by Windows and hardware power buttons are outside SMOKE's control, elevated or secure windows cannot be overridden, Task Manager can end SMOKE by design, and the browser web demo has none of this input blocking. The hooks never record or inspect typed text and do not monitor other applications.
- **Recovery (Mathematical Escape)** — while Focus Lock is active, open the Assistant and send `500 - 357` in the message bar (spaces around the minus are optional; `500 - 357 = 143` and `143` are also accepted). SMOKE's UI shows no recovery button, expression or prompt, so the lock stays discreet. Any other input is handled as a normal assistant message and leaves Focus Lock active. This README is the recovery reference. Recovery works only in the Assistant bar while the lock is active; with the lock off, `500 - 357` is simply answered as math.
- **Obsidian Heart Protocol** — the recovery input plays a short full-window animation (about 7 seconds): dark obsidian backdrop, pulsing emerald heart, drifting green particles, expanding energy rings and the words `SMOKE`, `143`, `FOCUS LOCK RELEASED` and `OBSIDIAN HEART PROTOCOL`. The countdown freezes at the moment of recovery, the lock is released, the app returns to the Dashboard and the paused session is preserved so it can be resumed later. The animation honours reduced-motion settings and cleans up its timers and particle canvas when it ends.
- **Desktop shortcut** — the packaged Windows portable build creates `SMOKE.lnk` on the Desktop on first launch, pointing at `SMOKE.exe` with the SMOKE icon, so the app can be opened from the Desktop afterwards. It runs silently in the background, never blocks startup, and does nothing when running from source. If the portable folder is moved later, delete the old shortcut and run `SMOKE.exe` once to recreate it. Set `SMOKE_NO_DESKTOP_SHORTCUT=1` to skip it, or `SMOKE_DESKTOP_DIR=<folder>` to place it in a specific folder.
- **Optional local model** — if a local model server is detected on `127.0.0.1:11434`, open-ended questions are sent to it with your open tasks and notes as context. Without one, SMOKE simply uses its built-in skills.
- **Chat history** — saved in SQLite and restored on launch; "Refresh" reloads the chat history and scrolls to the latest message, and "Clear chat" empties it.
- **Text mode** — the same tasks, notes, telemetry and assistant commands in the terminal (`python -m smoke --text`).

Not included (honestly): voice input/output, cloud sync, or temperature sensors (Windows does not expose one through `psutil`, so SMOKE doesn't invent a number).

## Screenshots

| Overview | Tasks |
| --- | --- |
| ![SMOKE Overview view](docs/screenshots/overview.png) | ![SMOKE Tasks view](docs/screenshots/tasks.png) |
| **Assistant** | **Notes** |
| ![SMOKE Assistant view](docs/screenshots/assistant.png) | ![SMOKE Notes view](docs/screenshots/notes.png) |

### Honest telemetry

- **CPU** comes from real `psutil.cpu_times()` deltas; tiny sampling windows are ignored instead of producing bogus spikes.
- **Memory (RAM)** separates usable RAM from physically installed RAM (e.g. 8 GB installed, 5.9 GB usable after hardware reservations) so it is never confused with SSD capacity.
- **Storage** sums every fixed drive/partition (for example `C:` + `D:` on a 512 GB-class laptop) and lists the per-drive breakdown in the tooltip.
- **Screen time** tracks the current logon session; the tooltip and "system status" also show true system uptime since boot with the boot timestamp.
- **Auto-care algorithm** keeps rolling CPU/RAM averages, scores system health from real CPU/RAM/storage load, trims SMOKE's own working set on a schedule and during sustained memory/CPU pressure, and periodically runs lightweight SQLite self-care (`PRAGMA optimize`). It never kills other apps or deletes user files.

## Requirements

- Python 3.11+ (tested on Python 3.14 on Windows 11)
- PySide6 (includes Qt WebEngine and Qt WebChannel)
- `psutil` for live system telemetry
- Optional: Node.js 20+ — only needed if you want to rebuild the CSS after editing `smoke/web/input.css`

## Setup

```powershell
git clone https://github.com/asirchryssoprase20-source/SMOKE.git
cd SMOKE

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Optional: only for UI/CSS development
npm install
```

`smoke/web/app.css` is generated from `smoke/web/input.css` by the Tailwind CSS v4 CLI and is kept in the project, so the app runs without Node.js.

## Run

```powershell
# Desktop window
.\.venv\Scripts\python.exe -m smoke

# Text mode
.\.venv\Scripts\python.exe -m smoke --text

# Version
.\.venv\Scripts\python.exe -m smoke --version
```

If you use the activated virtual environment, plain `python -m smoke` works too.

## Build the Windows portable ZIP

```powershell
pip install pyinstaller
python -m PyInstaller --noconfirm --clean --windowed --onedir --name SMOKE `
  --icon smoke/web/icon.ico --add-data "smoke/web;smoke/web" --paths . `
  --distpath build\dist --workpath build\work --specpath build smoke\__main__.py
```

The output is `build\dist\SMOKE\` (`SMOKE.exe` + `_internal\`). Copy that folder to `SMOKE-Portable\`, add the `source\` reference copy and `README.txt`, then zip the folder as `SMOKE-v0.2.0-Windows-Portable.zip`.

## Text mode commands

| Command | What it does |
| --- | --- |
| `help` | Show all commands |
| `tasks` | List tasks |
| `add <task>` | Add a task |
| `done <id>` / `undo <id>` | Complete / reopen a task |
| `del <id>` | Delete a task |
| `clear` | Remove completed tasks |
| `notes` | List notes |
| `note <text>` | Save a quick note |
| `delnote <id>` | Delete a note |
| `status` | Print live system telemetry |
| `chat <message>` | Ask the assistant (built-in skills) |
| `clear chat` | Delete saved chat history |
| `exit` | Quit |

## Data and configuration

Everything lives in `~/.smoke/` (on Windows: `C:\Users\<you>\.smoke\`):

- `smoke.db` — SQLite database with `tasks`, `notes` and `messages` tables
- `focus_lock.json` — the active Focus Lock session (running or paused), written while a lock is active and removed as soon as it is released
- `vault/` and `logs/` — left over from earlier experiments; SMOKE does not depend on them

Environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `SMOKE_DATA_DIR` | `~/.smoke` | Override the data directory (useful for tests) |
| `SMOKE_USER_NAME` | OS username | Override the name shown in the greeting |
| `SMOKE_NO_DESKTOP_SHORTCUT` | unset | Set to `1` to stop the portable build creating a Desktop shortcut |
| `SMOKE_DESKTOP_DIR` | Windows Desktop | Override where the portable build creates `SMOKE.lnk` |
| `SMOKE_NO_WATCHDOG` | unset | Set to `1` to skip the Focus Lock watchdog process (used by regular tests) |
| `SMOKE_NO_FOCUS_GUARD` | unset | Set to `1` to skip always-on-top / focus reclaim and the Focus Lock input hooks while locked (used by UI automation) |

## UI development

The interface is plain HTML/CSS/JS in `smoke/web/`, with Python exposed to JavaScript through `QWebChannel` (see `smoke/ui/bridge.py`).

```powershell
npm run build:css    # one-off production build
npm run watch:css    # rebuild on save while editing input.css
```

Files:

- `smoke/web/index.html` — layout, icon sprite, views
- `smoke/web/input.css` — Tailwind v4 source, Emerald Obsidian theme tokens, custom glass/orb components
- `smoke/web/app.css` — built stylesheet loaded by the app (generated)
- `smoke/web/app.js` — state, rendering, bridge calls, focus timer, Focus Lock and recovery flow, Obsidian Heart animation, telemetry updates
- `smoke/core/shortcut.py` — creates the Desktop shortcut from the packaged Windows build on first launch
- `smoke/core/focus_lock.py` — saves the active Focus Lock session to `focus_lock.json` and runs the watchdog that relaunches SMOKE if it is killed mid-session
- `smoke/core/shortcut_guard.py` — Focus Lock input guard: Windows low-level keyboard/mouse hooks that block OS shortcuts and outside clicks while keeping Task Manager usable (plus Task Manager window detection)
- `smoke/ui/window.py` — desktop window shell; while Focus Lock is active it refuses close, freezes minimize/maximize/restore, stays topmost, reclaims the foreground, steps aside for Task Manager and owns the input guard
- `smoke/web/icon.svg` — app icon / brand mark (orbital emerald orb with S monogram)
- `smoke/web/icon.ico` — multi-size Windows icon exported from the same brand mark (used for the window/taskbar icon and desktop shortcut)

### Landing page and web demo

`site/` is the static source of the landing page and browser demo, published at <https://smoke-assistant.vercel.app/> (the canonical/OG tags use that URL). It is plain HTML, CSS and JavaScript with no build step and no external requests. `site/demo/index.html` reuses the app's UI markup and `app.js`; `site/demo/web-bridge.js` replaces the Python/QWebChannel bridge with a `localStorage`-backed shim so the same interface runs in a browser. When `smoke/ui/bridge.py` or `smoke/web/app.js` changes, keep `site/demo/web-bridge.js` and the copied UI files in sync.

## Project structure

```text
SMOKE/
├── pyproject.toml
├── requirements.txt
├── package.json
├── README.md
├── docs/
│   └── screenshots/         # captures used in this README
├── site/                    # landing page + browser demo (static, Vercel)
└── smoke/
    ├── __init__.py
    ├── __main__.py          # CLI entry point (--text, --version, hidden --watchdog)
    ├── app.py               # desktop launcher + text REPL
    ├── config.py            # paths, app info, palette, env settings
    ├── core/
    │   ├── assistant.py     # built-in skills, math, optional local model client
    │   ├── focus_lock.py    # Focus Lock persistence + watchdog relaunch
    │   ├── shortcut.py      # Desktop shortcut for the packaged Windows build
    │   ├── shortcut_guard.py # Focus Lock keyboard/mouse input guard (Task Manager allowed)
    │   └── telemetry.py     # psutil-based system sampling
    ├── database/
    │   └── store.py         # SQLite store for tasks, notes, messages
    ├── ui/
    │   ├── bridge.py        # Qt <-> JS bridge (QWebChannel)
    │   └── window.py        # QMainWindow + QWebEngineView shell
    └── web/
        ├── index.html
        ├── input.css
        ├── app.css          # built via Tailwind CLI
        ├── app.js
        ├── icon.svg
        └── icon.ico
```

## Verification notes

- `smoke/core/assistant.py` and the store work headlessly; text mode is a quick way to check them.
- The desktop UI is tested end-to-end with Qt WebEngine via the Chrome DevTools Protocol: adding/completing/deleting tasks, notes with auto-titles, assistant replies, chat persistence across reload, focus timer start/pause/reset, Focus Lock activation and section restriction, timer accuracy across permitted views, wrong recovery input rejection, `500 - 357` Assistant-bar recovery and Obsidian Heart playback, lock release with restored navigation, refused window close (X / Alt+F4) and frozen minimize/maximize/restore buttons while locked (including the deferred Windows fallback), restored title-bar buttons and close after recovery, telemetry pushes and view fit at common window sizes.
- Focus Lock hardening is also tested against the desktop build: a paused or running session killed and relaunched (or reloaded) restores the lock and remaining time, a finished saved countdown releases cleanly at startup, the locked window stays topmost and returns to the foreground after another app takes focus, a killed main process is relaunched by the watchdog with the lock restored, and releasing the lock clears `focus_lock.json`, drops topmost and stops the watchdog.
- The Focus Lock input guard is verified with real injected keyboard/mouse input: while locked, Alt+Tab / Alt+Shift+Tab / Ctrl+Alt+Tab, Alt+Esc, Alt+F4, Ctrl+Esc, the Windows key, Win+R, Win+E and clicks on another window are blocked while clicks inside SMOKE still work; Ctrl+Shift+Esc opens the real Task Manager, a Task Manager window gets clicks and keeps focus while SMOKE drops topmost, and closing it returns SMOKE to the foreground; the guard is re-armed when a saved lock is restored after a relaunch; after recovery the hooks are gone (outside click and Win+R work again).
- Focus Lock and the Obsidian Heart animation live in the web UI (`smoke/web/`); the Python bridge mirrors the lock flag and persists the session (`smoke/core/focus_lock.py`), and the desktop window enforces close/minimize/maximize refusal, always-on-top and focus reclaim while Focus Lock is active. The database and telemetry code are unchanged.
- The portable build is generated with PyInstaller (one-folder, windowed). On first launch the packaged `SMOKE.exe` creates `SMOKE.lnk` on the Desktop; tests run with `SMOKE_DESKTOP_DIR` pointed at a temporary folder so the real Desktop is untouched, and verify both the shortcut properties and the full desktop/layout UI suites against the frozen executable.
