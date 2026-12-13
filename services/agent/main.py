"""Agent service: streams each step of the agent pipeline as NDJSON.

Run: uvicorn services.agent.main:app --port 8003
"""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from services.common import config, db
from services.common.web import instrument
from services.models import wait_for_download

from . import llm, pipeline, tools

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
LABEL = f"Modelo de chat ({config.CHAT_MODEL})"


def _warm():
    """Wait for the model download (first start), then load the model so the first question is not slow."""
    def waiting():
        db.set_status("llm", LABEL, "pending", f"Esperando a que se descargue {config.CHAT_MODEL}")

    while wait_for_download(waiting) == "error":  # `make re` runs the download again; this keeps waiting for it
        db.set_status("llm", LABEL, "pending", "La descarga falló: esperando a que se reintente con make re")
        time.sleep(5)
    db.set_status("llm", LABEL, "working", "Comprobando Ollama")
    if not llm.available():
        db.set_status("llm", LABEL, "skipped", "Ollama o el modelo no disponibles: respuestas por reglas")
        return
    db.set_status("llm", LABEL, "working", "Cargando el modelo en memoria")
    try:
        for _ in llm.chat_stream([{"role": "user", "content": "ok"}]):
            pass
        db.set_status("llm", LABEL, "ready", "Modelo cargado")
    except Exception as exc:
        db.set_status("llm", LABEL, "error", f"{type(exc).__name__}")


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.wait_and_init()
    threading.Thread(target=_warm, daemon=True).start()
    yield


app = FastAPI(title="agent", lifespan=lifespan)
instrument(app, "agent", lambda: {"llm": {**llm.USAGE, "model": config.CHAT_MODEL, "available": llm.available()}})


def _ndjson(events):
    for event in events:
        yield json.dumps(event, ensure_ascii=False, default=str) + "\n"


class Question(BaseModel):
    # Hard cap for the API. Over 500 characters the input guardrail answers with a readable refusal instead.
    question: str = Field(..., max_length=2000)


@app.post("/chat")
def chat(body: Question):
    return StreamingResponse(_ndjson(pipeline.run(body.question)), media_type="application/x-ndjson")


@app.get("/tools")
def available_tools():
    """The allow-list of read-only tools the planner and the model can call."""
    return [{"name": t["function"]["name"], "description": t["function"]["description"],
             "params": list(t["function"]["parameters"]["properties"])} for t in tools.SCHEMAS]


@app.post("/explain/{alert_id}")
def explain(alert_id: str):
    return StreamingResponse(_ndjson(pipeline.explain_alert(alert_id)), media_type="application/x-ndjson")
