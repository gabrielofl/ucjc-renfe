"""Chroma vector store with Ollama embeddings (qwen3-embedding, multilingual).

Indexing is incremental and resumable: chunk ids are content hashes, so only new or
changed chunks are embedded, and stale ones are removed. Vectors are also saved to
seed/embeddings/<collection>.npz (float16, ~1.5 MB): a fresh clone loads them in seconds
instead of re-embedding every manual on CPU.
"""

from __future__ import annotations

import functools
import logging
import re
import threading
import time

import httpx

from services.common import config

from .chunking import chunk_file

log = logging.getLogger("rag")
COLLECTION = "rail_manuals_" + config.EMBED_MODEL.replace(":", "_").replace(".", "_").replace("/", "_")
QUERY_INSTRUCTION = ("Instruct: Dada una pregunta de un operador ferroviario, recupera los fragmentos de "
                     "reglamentos, manuales y criterios que la responden\nQuery: ")
STATE = {"state": "pending", "done": 0, "total": 0, "files": [], "embed_ms": 0}
_lock = threading.Lock()
_collection = None


def embed(texts: list[str]) -> list[list[float]]:
    resp = httpx.post(f"{config.OLLAMA_URL}/api/embed", timeout=config.LLM_TIMEOUT,
                      json={"model": config.EMBED_MODEL, "input": texts, "keep_alive": "30m",
                            "options": {"num_thread": config.OLLAMA_THREADS}})
    resp.raise_for_status()
    return resp.json()["embeddings"]


def collection():
    global _collection
    if _collection is None:
        import chromadb

        client = chromadb.PersistentClient(path=str(config.DATA_DIR / "chroma"))
        _collection = client.get_or_create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})
    return _collection


def manual_files():
    folder = config.SEED_DIR / "manuals"
    return sorted(p for p in folder.glob("*") if p.suffix.lower() in (".md", ".txt", ".pdf"))


SNAPSHOT = config.SEED_DIR / "embeddings" / f"{COLLECTION}.npz"


def load_snapshot() -> dict:
    """chunk id -> vector from the bundled cache (empty if missing or unreadable)."""
    if not SNAPSHOT.exists():
        return {}
    import numpy as np

    try:
        with np.load(SNAPSHOT) as z:
            return dict(zip(z["ids"].tolist(), z["vectors"].astype("float32"), strict=True))
    except (OSError, ValueError, KeyError) as exc:
        log.warning("Ignoring embedding cache %s: %s", SNAPSHOT.name, exc)
        return {}


def save_snapshot() -> int:
    import numpy as np

    data = collection().get(include=["embeddings"])
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    tmp = SNAPSHOT.with_suffix(".tmp.npz")
    np.savez_compressed(tmp, ids=np.array(data["ids"]), vectors=np.asarray(data["embeddings"], dtype=np.float16))
    tmp.replace(SNAPSHOT)
    log.info("Embedding cache saved: %d vectors -> %s (%d KB)", len(data["ids"]), SNAPSHOT, SNAPSHOT.stat().st_size // 1024)
    return len(data["ids"])


def _add(col, part: list[dict], vectors) -> None:
    col.add(ids=[c["id"] for c in part], embeddings=[list(map(float, v)) for v in vectors],
            documents=[c["text"] for c in part],
            metadatas=[{k: c[k] for k in ("source", "title", "section", "page", "criterion", "chunk")} for c in part])


def ensure_index(progress=None, batch: int = 16) -> dict:
    """Embed only chunks missing from Chroma; drop chunks whose source text changed."""
    with _lock:
        col = collection()
        chunks = [c for p in manual_files() for c in chunk_file(p)]
        wanted = {c["id"] for c in chunks}
        existing = set(col.get(include=[])["ids"])
        stale = list(existing - wanted)
        if stale:
            col.delete(ids=stale)
        todo = [c for c in chunks if c["id"] not in existing]
        STATE.update(state="indexing" if todo else "ready", total=len(chunks), done=len(chunks) - len(todo),
                     files=[p.name for p in manual_files()], cached=0)
        # 1) vectors already in the bundled cache: no model call needed
        cache = load_snapshot() if todo else {}
        hits = [c for c in todo if c["id"] in cache]
        for i in range(0, len(hits), 256):
            part = hits[i:i + 256]
            _add(col, part, [cache[c["id"]] for c in part])
            STATE["done"] += len(part)
            STATE["cached"] += len(part)
            if progress:
                progress(STATE["done"], STATE["total"])
        todo = [c for c in todo if c["id"] not in cache]
        # Markdown criteria first: small and most useful while the big PDF is still indexing.
        todo.sort(key=lambda c: not c["source"].endswith(".md"))
        for i in range(0, len(todo), batch):
            part = todo[i:i + batch]
            started = time.perf_counter()
            vectors = embed([c["text"] for c in part])
            STATE["embed_ms"] += int((time.perf_counter() - started) * 1000)
            _add(col, part, vectors)
            STATE["done"] += len(part)
            if progress:
                progress(STATE["done"], STATE["total"])
        STATE["state"] = "ready"
        if todo or stale or not SNAPSHOT.exists():  # keep the cache in step with the manuals
            try:
                save_snapshot()
            except OSError as exc:  # e.g. read-only seed/ inside the container: the index itself is fine
                log.warning("Embedding cache not saved: %s", exc)
        log.info("Index ready: %d chunks (%d from cache, %d embedded, %d removed)",
                 len(chunks), STATE["cached"], len(todo), len(stale))
        return {"chunks": len(chunks), "cached": STATE["cached"], "embedded": len(todo), "removed": len(stale)}


_META = re.compile(r"^\W*(?:qu[eé]\s+(?:dice|indica|establece)\s+(?:el|la)\s+(?:rcf|reglamento|norma(?:tiva)?|manual)"
                   r"\s+(?:sobre|de|acerca de)\s+|expl[ií]ca(?:me)?\s+)", re.I)
_STOP = set("de la el los las del en y a que por para con sobre un una se al o es qué cómo cuál rcf".split())


def clean_query(query: str) -> str:
    """Drop conversational framing ("¿Qué dice el RCF sobre…") that only adds noise to the embedding."""
    return _META.sub("", query.strip()).strip(" ¿?") or query


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-záéíóúñü]{4,}", text.lower()) if w not in _STOP}


@functools.lru_cache(maxsize=256)
def _query_vector(query: str) -> tuple[float, ...]:
    return tuple(embed([QUERY_INSTRUCTION + query])[0])


def search(query: str, k: int = 3, criterion: str | None = None, source: str | None = None) -> list[dict]:
    """Exact criterion section first (it produced the alert), then semantic neighbours re-ranked with a small
    bonus for words shared with the section title, at most one fragment per section."""
    col = collection()
    if not col.count():
        return []
    hits: list[dict] = []
    if criterion:
        exact = col.get(where={"criterion": criterion}, limit=1, include=["documents", "metadatas"])
        hits += [{"text": d, **m, "score": 1.0, "match": "criterio"}
                 for d, m in zip(exact["documents"], exact["metadatas"], strict=True)]
    if len(hits) >= k:  # the criterion itself is all that was asked for: no embedding needed
        return hits[:k]
    started = time.perf_counter()
    q = clean_query(query)
    res = col.query(query_embeddings=[list(_query_vector(q))], n_results=min(4 * k + len(hits), col.count()),
                    where={"source": source} if source else None)
    qwords, candidates = _words(q), []
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0], strict=True):
        overlap = len(qwords & _words(meta["section"])) / max(1, len(qwords))
        candidates.append({"text": doc, **meta, "score": round(1 - dist + 0.08 * overlap, 3), "match": "semántica"})
    sections = {h["section"] for h in hits}
    for c in sorted(candidates, key=lambda c: -c["score"]):
        if c["section"] not in sections:
            sections.add(c["section"])
            hits.append(c)
    log.info("search %.0f ms: %s", (time.perf_counter() - started) * 1000, q[:60])
    return hits[:k]
