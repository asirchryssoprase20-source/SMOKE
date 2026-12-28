# SMOKE

**SMOKE — Personal Intelligence, running locally**

A local-first personal desktop assistant for Windows, macOS and Linux. It runs as a native PySide6 window with a modern glass-style interface (Qt WebEngine + Tailwind CSS v4), backed by Python, SQLite and `psutil`. Everything is stored on your machine — no account, no cloud.

- **Download for Windows (portable, v0.2.0, ~215 MB):** <https://github.com/asirchryssoprase20-source/SMOKE/releases/latest>
- **Portfolio case study:** <https://asir-tech-port.vercel.app/projects/smoke>
- **Landing page and interactive web demo (local preview):** [`site/`](site/) — static files, not yet deployed. See [Try SMOKE](#try-smoke).

The interface uses the **Emerald Obsidian** design system (Deep Obsidian `#080D0B`, Shadow Forest `#101B16`, Dark Emerald `#14251C`, Emerald Green `#168653`, Electric Mint `#55D99A`, Pale Sage `#B5F5CF`, Smoky Grey `#82958A`, Soft White `#E5EEE8`), centralised in `smoke/config.py` (`COLORS`) and the Tailwind `@theme` tokens in `smoke/web/input.css`. The brand mark (`smoke/web/icon.svg` and the inline sidebar logo) is an orbital emerald orb carrying an S monogram.

## Try SMOKE

- **Windows portable build** — download `SMOKE-v0.2.0-Windows-Portable.zip` from the [latest release](https://github.com/asirchryssoprase20-source/SMOKE/releases/latest), unzip it and run `SMOKE.exe`. It bundles Python and the app source, and needs no installer.
- **Landing page and interactive web demo (local preview)** — the static site lives in [`site/`](site/). It includes screenshots captured from the real portable desktop build and a browser-only version of the interface. In the demo, tasks, notes, chat, focus timer and built-in assistant skills are ported to JavaScript; data stays in your browser's `localStorage` (backed by a `QWebChannel` shim instead of Python) and telemetry is simulated. It needs a screen about 1000 px wide or more.

To preview the site locally, serve the `site/` folder with any static server, for example:

```powershell
python -m http.server 4173 -d site
# open http://localhost:4173/ or http://localhost:4173/demo/
```

The web demo is a lightweight preview; the portable desktop build is the real local-first application with SQLite storage and live system telemetry. The site is not deployed online yet.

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
- `vault/` and `logs/` — left over from earlier experiments; SMOKE does not depend on them

Environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `SMOKE_DATA_DIR` | `~/.smoke` | Override the data directory (useful for tests) |
| `SMOKE_USER_NAME` | OS username | Override the name shown in the greeting |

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
- `smoke/web/app.js` — state, rendering, bridge calls, focus timer, telemetry updates
- `smoke/web/icon.svg` — app icon / brand mark (orbital emerald orb with S monogram)
- `smoke/web/icon.ico` — multi-size Windows icon exported from the same brand mark (used for the window/taskbar icon and desktop shortcut)

### Landing page and web demo

`site/` is the static source of the landing page and browser demo. It is plain HTML, CSS and JavaScript with no build step and no external requests. (The canonical/OG tags still use the intended `https://smoke-assistant.vercel.app/` URL for when it is deployed; update them if the final domain differs.) `site/demo/index.html` reuses the app's UI markup and `app.js`; `site/demo/web-bridge.js` replaces the Python/QWebChannel bridge with a `localStorage`-backed shim so the same interface runs in a browser. When `smoke/ui/bridge.py` or `smoke/web/app.js` changes, keep `site/demo/web-bridge.js` and the copied UI files in sync.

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
    ├── __main__.py          # CLI entry point (--text, --version)
    ├── app.py               # desktop launcher + text REPL
    ├── config.py            # paths, app info, palette, env settings
    ├── core/
    │   ├── assistant.py     # built-in skills, math, optional local model client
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
- The desktop UI is tested end-to-end with Qt WebEngine via the Chrome DevTools Protocol: adding/completing/deleting tasks, notes with auto-titles, assistant replies, chat persistence across reload, focus timer start/pause/reset, telemetry pushes and view fit at the default 1320×860 window.
