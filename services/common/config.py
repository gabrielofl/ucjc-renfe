"""Configuration shared by all services. Values come from environment variables or .env."""

from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_dotenv()


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


DATABASE_URL = env("DATABASE_URL")  # no default: credentials live in .env (see .env.example), never in code
LOCAL_TZ = ZoneInfo(env("LOCAL_TZ", "Europe/Madrid"))
SEED_DIR = Path(env("SEED_DIR", str(ROOT / "seed")))
DATA_DIR = Path(env("DATA_DIR", str(ROOT / "var")))

# Service URLs (docker compose overrides them with service names).
RAG_URL = env("RAG_URL", "http://127.0.0.1:8002")
AGENT_URL = env("AGENT_URL", "http://127.0.0.1:8003")
COLLECTOR_URL = env("COLLECTOR_URL", "http://127.0.0.1:8001")

# Data
DATA_MODE = env("DATA_MODE", "auto")  # live | offline | auto (live, offline fallback)
POLL_SECONDS = int(env("POLL_SECONDS", "30"))
# Renfe open data (data.renfe.com, CC BY 4.0): live feeds (GTFS Realtime) and timetables (GTFS)
RENFE_GTFS_RT_URL = env("RENFE_GTFS_RT_URL", "https://gtfsrt.renfe.com")
RENFE_GTFS_URL = env("RENFE_GTFS_URL", "https://ssl.renfe.com/gtransit/Fichero_AV_LD/google_transit.zip")
TRENALIA_URL = env("TRENALIA_URL", "https://trenalia.org/api/v1")
# Renfe products shown on the map, as named in the timetable (route_short_name); add ALVIA for Alvia
HS_PRODUCTS = {x.strip().upper() for x in env("HS_PRODUCTS", "AVE,AVANT,AVLO,AVE TGV").split(",") if x.strip()}
# Operators without public GPS, placed by timetable via Trenalia (CC BY 4.0). Empty to disable.
ESTIMATED_GROUPS = env("ESTIMATED_GROUPS", "ouigo,iryo")
INCIDENT_STATION_KM = float(env("INCIDENT_STATION_KM", "5"))  # keep incidents this close to a HS station

# Ollama: chat + embeddings
OLLAMA_URL = env("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
CHAT_MODEL = env("OLLAMA_CHAT_MODEL", "qwen2.5:3b")
EMBED_MODEL = env("OLLAMA_EMBED_MODEL", "qwen3-embedding:0.6b")
LLM_TIMEOUT = float(env("LLM_TIMEOUT", "180"))


def default_threads(cores: int) -> int:
    """One fewer than the cores: llama.cpp waits for all its threads at every token, so with one thread per
    core, a single busy core (a browser tab, a video call) slows generation 10 to 30 times. Measured on
    4 cores: 8.1 tokens/s idle; with one core busy, 0.24 using 4 threads and 8.2 using 3."""
    return max(1, cores - 1)


_cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 2)
OLLAMA_THREADS = int(env("OLLAMA_THREADS") or 0) or default_threads(_cores)  # sent as num_thread to Ollama

DATA_DIR.mkdir(parents=True, exist_ok=True)
