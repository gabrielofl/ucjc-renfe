"""RAG service: indexes seed/manuals into Chroma (Ollama embeddings) and serves /search.

Run: uvicorn services.rag.main:app --port 8002
"""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from services.common import config, db
from services.common.web import instrument
from services.models import wait_for_download

from . import store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("rag")
LABEL = f"Manuales en Chroma ({config.EMBED_MODEL})"


def _index():
    # Chunks in seed/embeddings need no model; new or edited ones do, and so does every search.
    wait_for_download(lambda: db.set_status("rag", LABEL, "pending", f"Esperando a que se descargue {config.EMBED_MODEL}"))
    db.set_status("rag", LABEL, "working", "Troceando manuales")
    try:
        store.ensure_index(progress=lambda done, total: db.set_status(
            "rag", LABEL, "working", f"Indexando {done}/{total} fragmentos ({store.STATE['cached']} desde caché)"))
        cached = f" ({store.STATE['cached']} desde caché)" if store.STATE["cached"] else ""
        db.set_status("rag", LABEL, "ready",
                      f"{store.STATE['total']} fragmentos de {len(store.STATE['files'])} documentos{cached}")
    except Exception as exc:
        log.exception("indexing failed")
        store.STATE["state"] = "error"
        db.set_status("rag", LABEL, "error", f"{type(exc).__name__}: ¿Ollama y {config.EMBED_MODEL} disponibles?")


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.wait_and_init()
    threading.Thread(target=_index, daemon=True, name="index").start()
    yield


app = FastAPI(title="rag", lifespan=lifespan)
instrument(app, "rag", lambda: {"index": store.STATE, "embed_model": config.EMBED_MODEL})


class Query(BaseModel):
    query: str = Field(..., max_length=2000)
    k: int = Field(3, ge=1, le=8)
    criterion: str | None = None
    source: str | None = None


@app.post("/search")
def search(q: Query):
    try:
        return {"results": store.search(q.query, q.k, q.criterion, q.source), "index": store.STATE}
    except Exception as exc:
        raise HTTPException(503, f"Búsqueda no disponible: {type(exc).__name__}") from exc


@app.post("/reindex")
def reindex():
    """Re-index after editing seed/manuals without restarting (only changed chunks are embedded)."""
    threading.Thread(target=_index, daemon=True).start()
    return {"status": "started"}
