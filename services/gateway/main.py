"""Gateway: the only service the browser talks to. Serves the UI, read APIs from Postgres,
and proxies chat streams to the agent service. Aggregates readiness and metrics of all services.

Run: uvicorn services.gateway.main:app --port 8000
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from services.common import actions, config, db
from services.common.web import instrument
from services.models import STALE_SECONDS

SERVICES = {"collector": config.COLLECTOR_URL, "rag": config.RAG_URL, "agent": config.AGENT_URL}
ORDER = ["database", "seed", "data", "rag", "llm"]
OWNER = {"data": "collector", "rag": "rag", "llm": "agent"}  # which service writes each status row
BLOCKING = {"database", "seed", "data"}  # the UI opens once these are ready; RAG/LLM may still be warming up


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.wait_and_init()
    yield


app = FastAPI(title="Centro de control ferroviario: gateway", lifespan=lifespan)
instrument(app, "gateway")


def _ping(url: str) -> bool:
    try:
        return httpx.get(f"{url}/health", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


# ----------------------------------------------------------------- status


def _models_step(row: dict | None) -> dict:
    """Model download. With docker compose the `models` job reports progress in its status row;
    without it (python scripts/dev.py) we only check which models Ollama already has."""
    step = {"id": "models", "label": "Modelos de Ollama", "progress": None}
    if row and (row["state"] != "working" or row["age_s"] < STALE_SECONDS):
        return {**step, **{k: row[k] for k in ("label", "state", "detail", "progress")}}
    try:
        names = {m["name"] for m in httpx.get(f"{config.OLLAMA_URL}/api/tags", timeout=2).json().get("models", [])}
    except (httpx.HTTPError, ValueError):
        return {**step, "state": "skipped", "detail": "Ollama no disponible: el asistente responde con reglas"}
    missing = [m for m in (config.CHAT_MODEL, config.EMBED_MODEL) if m not in names and f"{m}:latest" not in names]
    if missing:
        return {**step, "state": "error", "detail": f"Faltan modelos: ollama pull {' '.join(missing)}"}
    return {**step, "state": "ready", "detail": f"{config.CHAT_MODEL} y {config.EMBED_MODEL}", "progress": 1.0}


@app.get("/api/startup")
def startup():
    """What the loading screen shows. `ready`: the map can open. `assistant_ready`: the chat can be used."""
    rows = {r["step"]: r for r in db.query(
        "SELECT step, label, state, detail, progress, extract(epoch FROM now() - updated_at) AS age_s FROM service_status")}
    models = _models_step(rows.get("models"))
    steps = [models] + [{"id": k, "progress": None, **{x: rows[k][x] for x in ("label", "state", "detail")}}
                        for k in ORDER if k in rows]
    down = [name for name, url in SERVICES.items() if not _ping(url)]
    for step in steps:  # a status row is only as fresh as its service: one that does not answer is not "ready"
        if OWNER.get(step["id"]) in down:
            step.update(state="pending", detail="El servicio todavía no responde")
    # During the first download rag and agent may still be starting: that is progress, not a failure.
    downloading = models["state"] == "working"
    waiting = [n for n in down if n in ("rag", "agent") and downloading]
    broken = [n for n in down if n not in waiting]
    steps.append({"id": "services", "label": "Microservicios", "progress": None,
                  "state": "error" if broken else "working" if waiting else "ready",
                  "detail": f"Sin respuesta: {', '.join(broken)}" if broken else
                            f"{' y '.join(waiting)} esperan a los modelos" if waiting else "collector, rag, agent y gateway"})
    # The map and the alerts need the data (collector); the assistant also needs rag and agent.
    ready = BLOCKING <= set(rows) and "collector" not in down and \
        all(s["state"] in ("ready", "skipped") for s in steps if s["id"] in BLOCKING)
    assistant_ready = ready and models["state"] in ("ready", "skipped") and not {"rag", "agent"} & set(down)
    failed = [s for s in steps if s["state"] == "error"]
    summary = ("Hay un servicio que necesita atención" if failed else
               "Todo listo" if assistant_ready else
               "Datos listos. Preparando el asistente…" if ready else "Preparando los servicios del centro…")
    return {"ready": ready, "assistant_ready": assistant_ready, "failed": failed, "steps": steps, "summary": summary}


# ------------------------------------------------------------------- data
@app.get("/api/state")
def state():
    return {"trains": db.trains(), "summary": db.network_summary()}


@app.get("/api/tracks")
def tracks():
    """The whole high-speed network (~170 polylines): small enough to send at once and cache in the browser."""
    rows = db.query("SELECT coords FROM tracks")
    return {"lines": [[[p[1], p[0]] for p in r["coords"]] for r in rows], "attribution": "IGR-RT CNIG/IGN CC BY 4.0"}


@app.get("/api/stations")
def stations():
    return db.query("SELECT DISTINCT ON (name) name, code, lat, lon FROM stations ORDER BY name, code")


@app.get("/api/incidents")
def incidents():
    return db.incidents()


@app.get("/api/alerts")
def alerts():
    return [{**a, "recomendacion": actions.recommend(a)} for a in db.alerts()]


@app.get("/api/alerts/log")
def alert_log():
    return actions.log()


class Decision(BaseModel):
    action: str = Field(..., pattern="^(centro_mando|operador|revisada)$")
    note: str = Field("", max_length=500)


@app.post("/api/alerts/{alert_id}/action")
def alert_action(alert_id: str, body: Decision):
    """Human-in-the-loop: only a person clicking a button reaches this. The agent has no write access."""
    alert = db.alert(alert_id)
    if not alert:
        raise HTTPException(404, "Alerta no encontrada")
    return actions.record(alert, body.action, body.note)


# ------------------------------------------------------------------- chat
def _proxy(path: str, payload: dict | None = None):
    def stream():
        try:
            with httpx.stream("POST", f"{config.AGENT_URL}{path}", json=payload, timeout=config.LLM_TIMEOUT * 3) as r:
                r.raise_for_status()
                yield from r.iter_bytes()
        except httpx.HTTPError as exc:
            yield (json.dumps({"type": "answer", "text": f"El servicio agent no responde ({type(exc).__name__}).",
                               "mode": "error", "citations": [], "refused": True}, ensure_ascii=False) + "\n").encode()
    return StreamingResponse(stream(), media_type="application/x-ndjson")


class Question(BaseModel):
    # Hard cap for the API. Over 500 characters the input guardrail answers with a readable refusal instead.
    question: str = Field(..., max_length=2000)


@app.get("/api/tools")
def available_tools():
    try:
        return httpx.get(f"{config.AGENT_URL}/tools", timeout=5).json()
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Servicio de agente no disponible") from exc


@app.post("/api/chat")
def chat(body: Question):
    return _proxy("/chat", body.model_dump())


@app.post("/api/alerts/{alert_id}/explain")
def explain(alert_id: str):
    return _proxy(f"/explain/{alert_id}")


# ------------------------------------------------------------- monitoring
@app.get("/api/metrics")
def metrics():
    services = {"gateway": app.state.metrics.snapshot() | {"service": "gateway"}}
    for name, url in SERVICES.items():
        try:
            services[name] = httpx.get(f"{url}/metrics", timeout=3).json()
        except httpx.HTTPError:
            services[name] = {"service": name, "down": True}
    chat_stats = db.query("""SELECT count(*) AS total, count(*) FILTER (WHERE refused) AS refused,
                               count(*) FILTER (WHERE mode='llm') AS llm_answers,
                               coalesce(round(avg(latency_ms)),0)::int AS avg_latency_ms,
                               coalesce(sum(prompt_tokens),0)::int AS prompt_tokens,
                               coalesce(sum(completion_tokens),0)::int AS completion_tokens FROM chat_log""")[0]
    runs = db.query("SELECT ts, source, ok, records, latency_ms, error FROM source_runs ORDER BY id DESC LIMIT 40")
    return {"services": services, "chat": chat_stats, "data": db.network_summary(),
            "source_runs": runs,
            "source_ok_pct": round(100 * sum(r["ok"] for r in runs) / len(runs), 1) if runs else None}


app.mount("/ui", StaticFiles(directory=config.ROOT / "frontend", html=True), name="ui")


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/ui/")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():  # browsers ask for it on every page, the API ones included
    return RedirectResponse("/ui/favicon.svg")
