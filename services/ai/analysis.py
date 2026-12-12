import json, os, urllib.request


def analyze(payload):
    compact = {
        "route_id": payload["route_id"],
        "source": payload.get("source", "real"),
        "observed_at": payload.get("observed_at"),
        "trains": payload.get("trains", [])[:10],
    }
    for key in ("route_name", "separation_km", "attention"):
        if key in payload:
            compact[key] = payload[key]
    if payload.get("stations"):
        compact["scheduled_station_variants"] = [
            [s["name"] for s in v]
            for v in payload["stations"].get("station_variants", [])[:4]
        ]
    citations = []
    if os.getenv("RAG_ENABLED", "1") == "1" and os.getenv("OLLAMA_URL"):
        try:
            from backend import rag

            query = f"Análisis ferroviario {payload['route_id']}: {json.dumps(compact,ensure_ascii=False)}"
            citations = rag.search(query, limit=2)
            compact["manual_evidence"] = [
                {"source": d["source"], "page": d.get("page"), "text": d["text"][:900]}
                for d in citations
            ]
        except Exception as e:
            citations = [{"source": "RAG no disponible", "detail": str(e)[:160]}]
    prompt = (
        "Evalúa este caso ferroviario acotado. Devuelve JSON con attention (low|medium|high), summary (máx. 240 caracteres) y unknowns (lista). No inventes velocidad, vía compartida ni instrucciones operativas.\n"
        + json.dumps(compact, ensure_ascii=False)
    )
    url = os.getenv("OLLAMA_URL", "").rstrip("/")
    model = os.getenv("OLLAMA_CHAT_MODEL", "")
    if url and model:
        req = urllib.request.Request(
            url + "/api/generate",
            data=json.dumps(
                {"model": model, "prompt": prompt, "stream": False, "format": "json"}
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                return {
                    "analysis": json.loads(json.load(r).get("response", "{}")),
                    "model": model,
                    "input": compact,
                    "citations": citations,
                }
        except Exception as e:
            return {
                "analysis": {
                    "attention": "medium",
                    "summary": "Inferencia no disponible; revisar señales deterministas.",
                    "unknowns": ["modelo no disponible"],
                },
                "model": "deterministic-fallback",
                "detail": str(e)[:160],
                "input": compact,
                "citations": citations,
            }
    trains = compact["trains"]
    return {
        "analysis": {
            "attention": "medium" if trains else "low",
            "summary": f"{len(trains)} tren(es) en el ámbito solicitado; verificación humana requerida.",
            "unknowns": ["La fuente no confirma vía compartida ni velocidad"],
        },
        "model": "deterministic-fallback",
        "input": compact,
        "citations": citations,
    }
