"""One-shot job: download the Ollama models the stack needs, reporting progress for the loading screen.

    python -m services.models.pull

docker compose runs it once, after Ollama starts; rag and agent wait for it (services.models.wait_for_download).
Progress goes to the `models` row of service_status, which the gateway shows at /api/startup.
On later starts the models are already in the `ollama` volume and the job ends in a second.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path

import httpx

from services.common import config, db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("models")

STEP, LABEL = "models", "Modelos de Ollama"
MODELS = [config.CHAT_MODEL, config.EMBED_MODEL]
GB = 1024**3


def installed() -> set[str]:
    tags = httpx.get(f"{config.OLLAMA_URL}/api/tags", timeout=10).json().get("models", [])
    return {m["name"] for m in tags} | {m["name"].removesuffix(":latest") for m in tags}


def wait_for_ollama(seconds: int = 120) -> None:
    for _ in range(seconds):
        try:
            installed()
            return
        except httpx.HTTPError:
            time.sleep(1)
    raise RuntimeError(f"Ollama no responde en {config.OLLAMA_URL}")


def repair_partial_downloads(blobs: Path) -> int:
    """Let Ollama resume a download that was cut off by a hard stop.

    Ollama keeps an unfinished layer as `<blob>-partial` plus one small JSON file per chunk
    (`<blob>-partial-0`, `-1`, ...) with its offset, size and bytes done. If Ollama stops while writing one
    of those, it is left empty and every later pull fails with "EOF". Rewriting it with 0 bytes done means
    only that chunk downloads again; the rest of the layer is kept. Returns how many files were rewritten.
    """
    repaired = 0
    for data in blobs.glob("sha256-*-partial") if blobs.is_dir() else []:
        chunks, broken = {}, []
        for f in data.parent.glob(data.name + "-*"):
            try:
                chunks[int(f.name.rsplit("-", 1)[1])] = json.loads(f.read_text())
            except (ValueError, OSError):
                broken.append(f)
        if not broken or not chunks:
            continue
        size, total = max(c["Size"] for c in chunks.values()), data.stat().st_size
        for f in broken:
            n = int(f.name.rsplit("-", 1)[1])
            f.write_text(json.dumps({"N": n, "Offset": n * size, "Size": min(size, total - n * size), "Completed": 0}))
            repaired += 1
    if repaired:
        log.warning("rewrote %d damaged chunk files of an interrupted download", repaired)
    return repaired


def pull(model: str, report) -> None:
    """Stream Ollama's /api/pull: one JSON line per update, with bytes per layer (digest)."""
    layers: dict[str, tuple[int, int]] = {}
    with httpx.stream("POST", f"{config.OLLAMA_URL}/api/pull", json={"model": model, "stream": True},
                      timeout=httpx.Timeout(30, read=None)) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            event = json.loads(line)
            if "error" in event:
                raise RuntimeError(event["error"])
            if event.get("total"):
                layers[event["digest"]] = (event.get("completed", 0), event["total"])
                report(sum(c for c, _ in layers.values()), sum(t for _, t in layers.values()))


def explain(exc: Exception, progress: str) -> str:
    """A readable reason for the loading screen; the full traceback stays in `make logs`."""
    if isinstance(exc, httpx.TransportError):
        return "Se cortó la conexión con Ollama durante la descarga" + (f" ({progress})" if progress else "")
    return f"{type(exc).__name__}: {exc}"[:300]


def main() -> int:
    db.wait_and_init()
    progress = ""  # last progress line, to say how far the download got if it fails
    try:
        db.set_status(STEP, LABEL, "working", "Esperando a Ollama", 0.0)
        wait_for_ollama()
        try:
            repair_partial_downloads(Path(os.environ.get("OLLAMA_BLOBS", "/ollama/models/blobs")))
        except OSError:  # without the repair the pull may still work; if not, its error is shown
            log.exception("could not check the interrupted download")
        missing = [m for m in MODELS if m not in installed()]
        for i, model in enumerate(missing):
            log.info("pulling %s", model)
            last = 0.0

            def report(done: int, total: int, i=i, model=model) -> None:
                nonlocal last, progress
                progress = f"{done / GB:.2f} de {total / GB:.2f} GB de {model}"
                if time.monotonic() - last < 1 and done < total:  # one database write per second is enough
                    return
                last = time.monotonic()
                share = (i + done / total) / len(missing)
                db.set_status(STEP, LABEL, "working",
                              f"{model} ({i + 1} de {len(missing)}): {done / GB:.2f} de {total / GB:.2f} GB",
                              share)

            db.set_status(STEP, LABEL, "working", f"{model} ({i + 1} de {len(missing)}): empezando", i / len(missing))
            pull(model, report)
        db.set_status(STEP, LABEL, "ready", " y ".join(MODELS), 1.0)
        log.info("models ready: %s", ", ".join(MODELS))
        return 0
    except Exception as exc:  # the loading screen shows why and asks for `make re`, which resumes the download
        log.exception("model download failed")
        db.set_status(STEP, LABEL, "error", explain(exc, progress))
        return 1


if __name__ == "__main__":
    sys.exit(main())
