"""Small in-memory readiness report used by the startup screen."""

from __future__ import annotations

import json
import os
from threading import RLock
from pathlib import Path

_LOCK = RLock()
_STEPS = {
    "database": {"label": "Base de datos", "state": "pending", "detail": "Esperando PostgreSQL"},
    "ollama": {"label": "Servidor de modelos", "state": "pending", "detail": "Esperando Ollama"},
    "models": {"label": "Modelos Qwen", "state": "pending", "detail": "Esperando los modelos de chat y embeddings"},
    "rag": {"label": "Manuales ferroviarios", "state": "pending", "detail": "Esperando el índice de conocimiento"},
    "backend": {"label": "API del centro", "state": "pending", "detail": "Esperando la API"},
    "data": {"label": "Fuentes de datos", "state": "pending", "detail": "Esperando la captura inicial"},
    "frontend": {"label": "Interfaz web", "state": "ready", "detail": "La página está cargada"},
}

_STATUS_PATH = os.getenv("RAIL_STARTUP_STATUS", "")
if _STATUS_PATH:
    try:
        saved = json.loads(Path(_STATUS_PATH).read_text())
        for step in saved.get("steps", []):
            key = step.get("id")
            if key in _STEPS:
                _STEPS[key] = {**_STEPS[key], **step}
    except (OSError, ValueError):
        pass


def update(key: str, state: str, detail: str = "") -> None:
    with _LOCK:
        if key in _STEPS:
            _STEPS[key] = {**_STEPS[key], "state": state, "detail": detail}
    if _STATUS_PATH:
        path = Path(_STATUS_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(snapshot(), ensure_ascii=False))
        temporary.replace(path)


def snapshot() -> dict:
    with _LOCK:
        steps = [{"id": key, **value} for key, value in _STEPS.items()]
    ready = all(step["state"] in ("ready", "skipped") for step in steps)
    failed = [step for step in steps if step["state"] == "error"]
    return {
        "ready": ready,
        "failed": failed,
        "summary": (
            "Todos los servicios están en línea"
            if ready
            else "Hay un servicio que necesita atención" if failed
            else "Preparando los servicios del centro…"
        ),
        "steps": steps,
    }
