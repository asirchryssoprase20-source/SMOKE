import os
from pathlib import Path

APP_NAME = "SMOKE"
APP_TAGLINE = "Personal intelligence, running locally"
APP_VERSION = "0.2.0"

_env_data_dir = os.environ.get("SMOKE_DATA_DIR", "").strip()
DATA_DIR = Path(_env_data_dir).expanduser() if _env_data_dir else Path.home() / ".smoke"
DATABASE_PATH = DATA_DIR / "smoke.db"

OLLAMA_URL = os.environ.get("SMOKE_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("SMOKE_OLLAMA_MODEL", "").strip()

WEB_DIR = Path(__file__).resolve().parent / "web"

# Visual identity — Emerald Obsidian design system
COLORS = {
    "obsidian": "#080D0B",      # Deep Obsidian — main background
    "shadow_forest": "#101B16", # Shadow Forest — secondary backgrounds
    "dark_emerald": "#14251C",  # Dark Emerald — cards and panels
    "emerald": "#168653",       # Emerald Green — primary accent
    "electric_mint": "#55D99A", # Electric Mint — active states and highlights
    "pale_sage": "#B5F5CF",     # Pale Sage — important text
    "smoky_grey": "#82958A",    # Smoky Grey — secondary text
    "soft_white": "#E5EEE8",    # Soft White — main readable text
    "amber": "#D9A441",         # restrained amber — warnings
    "rose": "#D9776F",          # muted red — errors
}
