"""Shared fixtures. Unit tests need no network, model or database: `fake_network` swaps the database reads
for a small in-memory network and the RAG HTTP call for canned fragments. Tests marked `integration`
use the real Postgres from DATABASE_URL and are skipped when it is not reachable."""
from __future__ import annotations

import pytest

from services.agent import llm, tools
from services.common import db

TRAINS = [
    {"id": "03183", "operator": "Renfe", "product": "AVE", "origin": "Madrid", "destination": "Sevilla",
     "lat": 39.0, "lon": -3.9, "delay_min": 22, "next_station": "Córdoba", "estimated": False},
    {"id": "05181", "operator": "Renfe", "product": "AVE", "origin": "Valencia", "destination": "Madrid",
     "lat": 39.5, "lon": -1.0, "delay_min": 3, "next_station": "Cuenca", "estimated": False},
    {"id": "06221", "operator": "Ouigo", "product": "Ouigo", "origin": "Madrid", "destination": "Barcelona",
     "lat": 41.0, "lon": -1.5, "delay_min": None, "next_station": None, "estimated": True},
]
ALERTS = [
    {"id": "delay:03183", "rule": "delay", "criterion": "CR-RET-01", "level": "warning", "status": "open",
     "title": "03183 acumula 22 min de retraso", "detail": "Madrid → Sevilla; próxima: Córdoba.",
     "train_ids": ["03183"], "incident_id": None},
    {"id": "data:source-errors", "rule": "data", "criterion": "CR-DAT-01", "level": "info", "status": "open",
     "title": "Fuente de datos degradada", "detail": "trenalia: timeout", "train_ids": [], "incident_id": None},
]
FRAGMENTS = [
    {"source": "01_criterios_retrasos.md", "section": "CR-RET-01: Retraso elevado", "page": None,
     "criterion": "CR-RET-01", "score": 1.0, "match": "criterio", "text": "Un tren con 15 min o más de retraso…"},
    {"source": "rcf_real_decreto_664_2015.pdf", "section": "2.1.5.4. Limitaciones temporales de velocidad",
     "page": 112, "criterion": "", "score": 0.71, "match": "semántica", "text": "Las limitaciones temporales…"},
]


@pytest.fixture
def fake_network(monkeypatch):
    """In-memory network behind the real tool functions. Returns the chat log so tests can inspect it."""
    chat_log = []
    summary = {"trains": 2, "estimated_trains": 1, "delayed_15": 1, "max_delay_min": 22, "avg_delay_min": 12.5,
               "punctuality_pct": 50.0, "active_incidents": 0, "open_alerts": len(ALERTS)}
    monkeypatch.setattr(db, "trains", lambda min_delay=None: [t for t in TRAINS if min_delay is None
                                                              or (t["delay_min"] or 0) >= min_delay])
    monkeypatch.setattr(db, "train", lambda tid: next((t for t in TRAINS if t["id"] == tid), None))
    monkeypatch.setattr(db, "history", lambda tid, minutes=30: [{"delay_min": 10}, {"delay_min": 22}])
    monkeypatch.setattr(db, "alerts", lambda include_closed=False: list(ALERTS))
    monkeypatch.setattr(db, "alert", lambda aid: next((a for a in ALERTS if a["id"] == aid), None))
    monkeypatch.setattr(db, "incidents", lambda: [])
    monkeypatch.setattr(db, "positions_since", lambda minutes=30: [])
    monkeypatch.setattr(db, "network_summary", lambda: summary)
    monkeypatch.setattr(db, "log_chat", lambda *a, **k: chat_log.append(a))
    monkeypatch.setitem(tools.REGISTRY, "search_manuals",
                        lambda query, criterion="", k=3: ({"results": FRAGMENTS[:k]}, f"{k} fragmentos"))
    monkeypatch.setattr(llm, "available", lambda: False)  # rule-based answer unless a test provides a model
    return chat_log


@pytest.fixture
def fake_model(monkeypatch):
    """A model that streams the given text. Usage: fake_model("**Situación**: …")."""
    def install(text: str):
        def chat_stream(messages, offer=None):
            yield "token", text
            yield "done", {"message": {"role": "assistant", "content": text},
                           "prompt_tokens": 100, "completion_tokens": 20, "ms": 5}
        monkeypatch.setattr(llm, "available", lambda: True)
        monkeypatch.setattr(llm, "chat_stream", chat_stream)
    return install


@pytest.fixture(scope="session")
def postgres():
    try:
        db.wait_and_init(retries=1)
    except Exception as exc:  # noqa: BLE001 - any connection failure means "no database here"
        pytest.skip(f"Postgres no disponible: {type(exc).__name__}")
