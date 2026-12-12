import os
import threading
import json
from urllib.request import urlopen
from http.server import ThreadingHTTPServer
from .db import init
from .endpoints import Handler
from .startup_sync import run_initial_sync
from . import rag
from . import startup_status


def warm_rag_index():
    if not os.getenv("OLLAMA_URL"):
        for key in ("ollama", "models", "rag"):
            startup_status.update(key, "skipped", "Ollama no está configurado")
        return
    try:
        startup_status.update("ollama", "working", "Comprobando Ollama")
        with urlopen(os.getenv("OLLAMA_URL").rstrip("/") + "/api/tags", timeout=10) as response:
            available = {item.get("name", "").split(":", 1)[0] for item in json.load(response).get("models", [])}
        startup_status.update("ollama", "ready", "Servidor de modelos responde")
        expected = {rag.CHAT_MODEL.split(":", 1)[0], rag.EMBED_MODEL.split(":", 1)[0]}
        if not expected.issubset(available):
            startup_status.update("models", "error", "Falta descargar uno o más modelos Qwen")
            startup_status.update("rag", "error", "No se puede indexar sin el modelo de embeddings")
            return
        startup_status.update("models", "ready", "Chat y embeddings están disponibles")
        startup_status.update("rag", "working", "Indexando los manuales ferroviarios")
        result = rag.ensure_indexed()
        print(f"RAG local: {result.get('status')} · {result.get('chunks', 0)} fragmentos")
        startup_status.update("rag", "ready", f"{result.get('chunks', 0)} fragmentos indexados")
    except Exception as error:
        print(f"RAG local no disponible al iniciar: {type(error).__name__}")
        steps = {step["id"]: step for step in startup_status.snapshot()["steps"]}
        if steps["ollama"]["state"] != "ready":
            startup_status.update("ollama", "error", "Ollama no responde")
        if steps["models"]["state"] != "ready":
            startup_status.update("models", "error", "No se pudieron comprobar los modelos")
        startup_status.update("rag", "error", f"No se pudo preparar el índice ({type(error).__name__})")


if __name__ == "__main__":
    port = int(os.getenv("RAIL_BACKEND_PORT", "8001"))
    init()
    startup_status.update("database", "ready", "PostgreSQL responde")
    startup_status.update("backend", "ready", "API disponible")
    sampler_stop = threading.Event()
    from .trenespro import sample_ave_positions

    threading.Thread(
        target=sample_ave_positions,
        args=(sampler_stop,),
        name="renfe-ave-position-sampler",
        daemon=True,
    ).start()
    host = os.getenv("RAIL_BACKEND_HOST", "127.0.0.1")
    print(f"Centro ferroviario en http://{host}:{port}")
    threading.Thread(target=warm_rag_index, name="rag-index", daemon=True).start()
    if os.getenv("RAIL_INITIAL_SYNC", "1") != "0":
        def sync_sources():
            startup_status.update("data", "working", "Consultando las fuentes públicas")
            try:
                reports = run_initial_sync()
                ok = sum(not report.get("error") for report in reports)
                startup_status.update("data", "ready", f"Captura terminada · {ok}/{len(reports)} fuentes disponibles")
            except Exception as error:
                startup_status.update("data", "error", f"Falló la captura inicial ({type(error).__name__})")

        threading.Thread(target=sync_sources, name="initial-source-sync", daemon=True).start()
    else:
        startup_status.update("data", "skipped", "Captura inicial desactivada")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
