import os
import threading
from http.server import HTTPServer
from endpoints import Handler
from backend import rag


def warm_rag_index():
    if os.getenv("RAG_ENABLED", "1") != "1" or not os.getenv("OLLAMA_URL"):
        return
    try:
        result = rag.ensure_indexed()
        print(f"RAG local: {result.get('status')} · {result.get('chunks', 0)} fragmentos")
    except Exception as error:
        print(f"RAG local no disponible al iniciar: {type(error).__name__}")


threading.Thread(target=warm_rag_index, name="rag-index", daemon=True).start()

HTTPServer(("0.0.0.0", int(os.getenv("PORT", "8080"))), Handler).serve_forever()
