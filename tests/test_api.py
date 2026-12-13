"""HTTP APIs. The agent's tool list needs nothing; the alert decision flow uses the real Postgres
(marked `integration`, skipped when DATABASE_URL is not reachable)."""
import json

import pytest
from fastapi.testclient import TestClient

from services.agent import tools
from services.agent.main import app as agent_app
from services.common import db
from services.gateway.main import app as gateway_app


def test_agent_publishes_exactly_its_allowed_tools():
    listed = TestClient(agent_app).get("/tools").json()
    assert {t["name"] for t in listed} == set(tools.REGISTRY)
    assert all(t["description"] for t in listed)


def test_tool_outside_the_allow_list_is_refused():
    result, summary = tools.call("drop_database", {})
    assert "error" in result and "no está en la lista permitida" in summary


def test_alert_chat_requests_are_validated():
    client = TestClient(gateway_app)
    assert client.post("/api/chat", json={"question": "x" * 2001}).status_code == 422
    assert client.post("/api/alerts/any/action", json={"action": "llamar_al_maquinista"}).status_code == 422


# ----------------------------------------------------------------- integration
TEST_ID = "pytest:alert"


@pytest.fixture
def test_alert(postgres):
    db.execute("""INSERT INTO alerts(id, rule, criterion, level, title, detail, train_ids)
                  VALUES (%s, 'delay', 'CR-RET-01', 'warning', 'Alerta de prueba', 'Creada por pytest', %s)
                  ON CONFLICT (id) DO UPDATE SET status = 'open'""", (TEST_ID, json.dumps(["00000"])))
    yield TEST_ID
    db.execute("DELETE FROM alert_log WHERE alert_id = %s", (TEST_ID,))
    db.execute("DELETE FROM alerts WHERE id = %s", (TEST_ID,))


@pytest.mark.integration
def test_open_alerts_carry_a_recommendation(test_alert):
    rows = TestClient(gateway_app).get("/api/alerts").json()
    mine = next(a for a in rows if a["id"] == test_alert)
    assert mine["recomendacion"]["accion"] == "operador"


@pytest.mark.integration
def test_sending_an_alert_records_it_and_closes_it_for_review(test_alert):
    client = TestClient(gateway_app)
    entry = client.post(f"/api/alerts/{test_alert}/action", json={"action": "centro_mando", "note": "prueba"}).json()
    assert entry["label"] == "Enviada al centro de mando" and entry["recipient"] == "Centro de mando (Adif)"
    assert "simulado" in entry["delivery"]
    assert db.alert(test_alert)["status"] == "escalated"
    log = client.get("/api/alerts/log").json()
    assert (log[0]["alert_id"], log[0]["action"], log[0]["note"]) == (test_alert, "centro_mando", "prueba")


@pytest.mark.integration
def test_unknown_alert_is_404(postgres):
    assert TestClient(gateway_app).post("/api/alerts/nope/action", json={"action": "revisada"}).status_code == 404


# --------------------------------------------------------------- startup screen
class _Tags:
    def __init__(self, names):
        self.names = names

    def json(self):
        return {"models": [{"name": n} for n in self.names]}


def _row(step, state="ready", detail="", progress=None, age_s=1):
    return {"step": step, "label": step, "state": state, "detail": detail, "progress": progress, "age_s": age_s}


@pytest.fixture
def startup_with(monkeypatch):
    """Call /api/startup with given status rows, Ollama models (None = Ollama down) and services that do not answer."""
    import httpx

    from services.gateway import main

    def call(extra_rows=(), models=("qwen2.5:3b", "qwen3-embedding:0.6b"), down=()):
        rows = [_row(s) for s in ("database", "seed", "data")] + list(extra_rows)
        monkeypatch.setattr(db, "query", lambda *a, **k: rows)
        monkeypatch.setattr(main, "_ping", lambda url: not any(f":{p}" in url for p in down))

        def tags(url, timeout):
            if models is None:
                raise httpx.ConnectError("down")
            return _Tags(models)
        monkeypatch.setattr(main.httpx, "get", tags)
        return TestClient(gateway_app).get("/api/startup").json()
    return call


def test_first_start_map_opens_while_models_download(startup_with):
    job = _row("models", "working", "qwen2.5:3b (1 de 2): 0.95 de 1.88 GB", 0.25)
    status = startup_with([job], down=("8002", "8003"))  # rag and agent wait for the download job
    steps = {s["id"]: s for s in status["steps"]}
    assert status["ready"] is True and status["assistant_ready"] is False and status["failed"] == []
    assert steps["models"]["progress"] == 0.25 and "1.88 GB" in steps["models"]["detail"]
    assert steps["services"]["state"] == "working"


def test_assistant_ready_once_models_and_services_are_up(startup_with):
    status = startup_with([_row("models", progress=1.0), _row("rag"), _row("llm")])
    assert status["ready"] and status["assistant_ready"] and status["summary"] == "Todo listo"


def test_a_failed_download_is_shown(startup_with):
    status = startup_with([_row("models", "error", "RuntimeError: no space left on device")], down=("8002", "8003"))
    assert status["assistant_ready"] is False and status["failed"][0]["id"] == "models"


def test_without_the_job_ollama_is_asked_directly(startup_with):
    steps = {s["id"]: s for s in startup_with(models=["qwen2.5:3b"])["steps"]}
    assert steps["models"]["state"] == "error" and "qwen3-embedding:0.6b" in steps["models"]["detail"]


def test_a_stale_download_row_is_ignored(startup_with):
    job = _row("models", "working", "Descargando", 0.4, age_s=3600)  # the job was stopped mid-download
    assert {s["id"]: s for s in startup_with([job])["steps"]}["models"]["state"] == "ready"


def test_without_ollama_the_app_still_opens(startup_with):
    status = startup_with(models=None)
    assert status["ready"] is True and status["assistant_ready"] is True
    assert {s["id"]: s for s in status["steps"]}["models"]["state"] == "skipped"


def test_a_service_down_for_another_reason_is_an_error(startup_with):
    status = startup_with(down=("8001",))  # collector
    assert status["ready"] is False and status["failed"][0]["detail"] == "Sin respuesta: collector"


def test_stale_rag_status_becomes_pending(startup_with):
    steps = {s["id"]: s for s in startup_with([_row("rag")], down=("8002",))["steps"]}
    assert steps["rag"]["state"] == "pending" and steps["data"]["state"] == "ready"


def test_agent_down_keeps_the_map_and_locks_the_assistant(startup_with):
    status = startup_with([_row("models", progress=1.0)], down=("8003",))  # agent, not waiting for models
    assert status["ready"] is True and status["assistant_ready"] is False
    assert status["failed"][0]["detail"] == "Sin respuesta: agent"


def test_the_interface_and_its_favicon_are_served():
    client = TestClient(gateway_app)
    page = client.get("/").text
    assert "<title>Centro de control ferroviario</title>" in page and 'href="favicon.svg"' in page
    icon = client.get("/favicon.ico")
    assert icon.status_code == 200 and icon.headers["content-type"].startswith("image/svg+xml")
