"""Static, allowlisted analysis tools and a small agent orchestrator."""

import json, math, re
from datetime import datetime
from pathlib import Path
from . import db, network_data, rag, guardrail

MODEL_CALLS = 0


def nearby_alerts():
    """Informational proximity candidates for the current Renfe AVE fleet only."""
    from ai.ave_analysis import analyze_ave
    from .trenespro import ave_map

    trains = ave_map().get("trains", [])
    pairs = analyze_ave(trains)["nearby_pairs"]
    return [
        {
            "id": f"ave-near-{pair['trains'][0]}-{pair['trains'][1]}",
            "type": "proximity_candidate",
            "level": "info",
            "km": pair["separation_km"],
            "trains": pair["trains"],
            "closing_speed_kmh": pair["closing_speed_kmh"],
            "message": "Posiciones AVE cercanas; no confirma vía compartida ni riesgo.",
        }
        for pair in pairs if pair["separation_km"] <= 5
    ]


MAX_CONTEXT_RECORDS = 5
MAX_CONTEXT_ALERTS = 2
MAX_CONTEXT_DOCS = 2
MAX_CONTEXT_CHUNK_CHARS = 800


def doc_search(question, limit=MAX_CONTEXT_DOCS):
    try:
        return rag.search(question, limit=limit)[:MAX_CONTEXT_DOCS]
    except Exception:
        pass
    root = Path(__file__).parent / "knowledge"
    docs = []
    for p in [
        Path(__file__).parent / "procedures.md",
        *root.glob("*.txt"),
        *root.glob("*.md"),
    ]:
        if p.exists():
            docs.append((p.name, p.read_text(errors="ignore")))
    for p in root.glob("*.pdf"):
        try:
            from pypdf import PdfReader

            docs.append(
                (p.name, "\n".join(x.extract_text() or "" for x in PdfReader(p).pages))
            )
        except Exception:
            continue
    terms = set(re.findall(r"\w+", question.lower()))
    ranked = []
    for name, text in docs:
        chunks = [x.strip() for x in re.split(r"\n\s*\n", text) if x.strip()]
        for chunk in chunks:
            score = len(terms & set(re.findall(r"\w+", chunk.lower())))
            if score:
                ranked.append((score, name, chunk[:1600]))
    return [
        {"source": n, "text": t[:MAX_CONTEXT_CHUNK_CHARS]}
        for _, n, t in sorted(ranked, reverse=True)[:MAX_CONTEXT_DOCS]
    ]


def _compact_train(train):
    fields = (
        "id", "source", "captured", "delay", "product", "origin",
        "destination", "next_stop", "status", "lat", "lon",
    )
    compact = {key: train.get(key) for key in fields if train.get(key) is not None}
    track = train.get("nearest_track")
    if track:
        compact["nearest_track"] = {
            key: track.get(key)
            for key in ("segment", "distance_km", "gauge_mm", "electrified", "tracks")
            if track.get(key) is not None
        }
    return compact


def _retrieval_query(question, intent, trains, proximity):
    """Use the current selected records to retrieve only situation-relevant manual passages."""
    facts = []
    for record in trains[:MAX_CONTEXT_RECORDS]:
        if intent == "incidents":
            facts.append(
                f"incidencia {record.get('title', '')}: {record.get('detail', '')[:220]}"
            )
        else:
            facts.append(
                "tren "
                + " · ".join(
                    str(record.get(key, ""))
                    for key in ("id", "product", "origin", "destination", "delay", "status")
                    if record.get(key) not in (None, "")
                )
            )
    for alert in proximity[:MAX_CONTEXT_ALERTS]:
        facts.append(
            f"proximidad {alert.get('level')} · {alert.get('km')} km · "
            + ", ".join(t.get("id", "") for t in alert.get("trains", [])[:2])
        )
    return (question[:500] + "\nDatos de esta consulta:\n" + "\n".join(facts))[:1800]


def _denied(status):
    return {
        "answer": guardrail.REFUSAL,
        "status": status,
        "model": "sin acceso a datos",
        "tools": [],
        "sources": [],
        "citations": [],
        "alerts": [],
        "findings": [],
        "requires_hitl": False,
    }


def validate_request(question):
    """Two gates; no data query or RAG retrieval runs before both pass."""
    global MODEL_CALLS
    gate = guardrail.deterministic_check(question)
    if not gate["allowed"]:
        return None, _denied(gate["reason"])
    try:
        MODEL_CALLS += 1
        validation = rag.validate_request(
            question, gate["intent"], guardrail.AUTHORIZED_INTENTS
        )
    except Exception:
        return None, {
            **_denied("validator_unavailable"),
            "answer": "No puedo validar esta solicitud ahora. No consulté datos. Inténtalo más tarde.",
            "model": "validador no disponible; acceso denegado",
        }
    if not validation["allowed"] or validation["intent"] != gate["intent"]:
        return None, _denied("ai_scope_rejected")
    return validation["intent"], None


def orchestrate(question, intent):
    global MODEL_CALLS
    from ai.ave_analysis import analyze_ave, prepare_incidents, select_focus

    sources = doc_search(question) if intent == "procedures" else doc_search(question)[:MAX_CONTEXT_DOCS]
    if intent == "procedures":
        context = {
            "scope": "Procedimientos ferroviarios; los documentos son referencias, no instrucciones operativas.",
            "documentos": sources,
        }
        try:
            MODEL_CALLS += 1
            response = json.loads(rag.generate(json.dumps(context, ensure_ascii=False)))
            answer = str(response.get("resumen", "Consulta los documentos citados."))
        except Exception:
            answer = "No hay inferencia disponible; consulta los documentos locales citados."
        citations = [{"source": doc["source"], "url": ""} for doc in sources]
        return {
            "answer": answer, "status": "analyzed", "requires_hitl": False,
            "findings": [], "sources": [doc["source"] for doc in sources],
            "citations": citations, "alerts": [], "query": intent,
            "model": f"Ollama local · {rag.CHAT_MODEL}", "tools": ["local_document_search"],
        }

    from .trenespro import ave_map

    feed = ave_map()
    trains = feed.get("trains", [])
    incident_rows = db.ave_incident_candidates()
    incidents = prepare_incidents(incident_rows)
    history = db.ave_position_history([train["id"] for train in trains], minutes=45)
    deterministic = analyze_ave(trains, incidents)
    if intent == "delayed_trains":
        trains = [train for train in trains if (train.get("delay") or 0) >= 15]
    focus = {
        "delayed_trains": "fleet",
        "incidents": "incidents",
        "network_alerts": "proximity",
        "high_speed": "fleet",
        "trains": "all",
    }.get(intent, "all")

    def notebook_tool(requested_focus):
        report = select_focus(deterministic, requested_focus)
        if "nearby_pairs" in report:
            report["nearby_pairs"] = report["nearby_pairs"][:15]
        if "incident_candidates" in report:
            report["incident_candidates"] = report["incident_candidates"][:30]
        return report

    prompt_context = {
        "question": question[:500],
        "intent": intent,
        "source_scope": "Posiciones: Renfe AVE/AVE TGV vía trenes.pro; incidencias: solo registros cuya fuente se identifica explícitamente como ADIF, vía Trenalia.",
        "current_ave_trains": trains[:50],
        "recent_position_samples": len(history),
        "speed_coverage": deterministic["speed_coverage"],
        "incident_candidates": len(incidents),
        "references": [
            {"source": doc["source"], "page": doc.get("page"), "text": doc["text"][:MAX_CONTEXT_CHUNK_CHARS]}
            for doc in sources[:MAX_CONTEXT_DOCS]
        ],
    }
    citations = [
        {"source": "Renfe Data · posiciones AVE/AVE TGV vía trenes.pro", "url": "https://trenes.pro/"},
        {"source": "Trenalia · incidencias identificadas como ADIF", "url": "https://trenalia.org/api?lang=es"},
        *[{"source": doc["source"], "url": ""} for doc in sources],
    ]
    try:
        MODEL_CALLS += 2
        generated = rag.generate_with_ave_notebook(
            json.dumps(prompt_context, ensure_ascii=False), notebook_tool
        )
        result_json = json.loads(generated["content"])
        summary = result_json.get("resumen")
        reasons = result_json.get("motivos", [])
        missing = result_json.get("datos_ausentes", [])
        if not isinstance(summary, str) or not isinstance(reasons, list) or not isinstance(missing, list):
            raise ValueError("El análisis devolvió un formato inválido")
        text = "Análisis determinista AVE (notebook) · explicación del modelo\n" + summary[:1200]
        if reasons:
            text += "\n\nEvidencia: " + "; ".join(str(reason)[:200] for reason in reasons[:5])
        if missing:
            text += "\n\nDatos no disponibles: " + "; ".join(str(item)[:200] for item in missing[:5])
        ai_status = f"Ollama local · {rag.CHAT_MODEL} · tool {generated['focus']}"
        tool_evidence = generated["tool_result"]
        tool_name = "run_ave_analysis"
    except Exception:
        tool_evidence = notebook_tool(focus)
        text = (
            "Análisis determinista AVE (notebook)\n"
            f"{deterministic['train_count']} trenes AVE visibles; {deterministic['speed_coverage']} con velocidad estimable; "
            f"{len(deterministic['nearby_pairs'])} pares a 10 km o menos; {len(incidents)} avisos identificados como ADIF. "
            "El modelo no respondió; las coincidencias espaciales no demuestran causalidad ni riesgo."
        )
        ai_status = "Herramienta determinista; inferencia local no disponible"
        tool_name = "run_ave_analysis"

    return {
        "answer": text,
        "status": "analyzed",
        "requires_hitl": False,
        "findings": [],
        "sources": [citation["source"] for citation in citations],
        "citations": citations,
        "alerts": [],
        "analysis": tool_evidence,
        "query": intent,
        "model": ai_status,
        "tools": [tool_name, "renfe_ave_live_feed", "adif_trenalia_incidents", "deterministic_gps_speed"],
    }
