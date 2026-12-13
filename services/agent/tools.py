"""Read-only tools. The allowlist is itself a guardrail: nothing here writes, sends or controls.

Each tool returns (result, summary) — the summary is shown as a step in the UI.
"""

from __future__ import annotations

import inspect

import httpx

from services.analysis import risk
from services.common import config, db
from services.common.text import count

_FIELDS = ("id", "operator", "product", "origin", "destination", "next_station", "delay_min")


def _t(row: dict) -> dict:
    out = {k: row.get(k) for k in _FIELDS}
    if row.get("estimated"):  # timetable placement: say so wherever the model sees the train
        out["posicion"] = f"estimada por horario (±{round((row.get('precision_m') or 0) / 1000, 1)} km), sin retraso publicado"
    return out


def network_summary():
    s = db.network_summary()
    trains = count(s["trains"], "tren", "trenes")
    incidents = count(s["active_incidents"], "incidencia activa", "incidencias activas")
    alerts = count(s["open_alerts"], "alerta abierta", "alertas abiertas")
    estimated = count(s["estimated_trains"], "tren", "trenes")
    est = (f" Además hay {estimated} Ouigo/Iryo con posición solo estimada por horario, sin dato de retraso."
           if s["estimated_trains"] else "")
    data = {
        "resumen": (f"{trains} Renfe de alta velocidad con dato real; {s['delayed_15']} con 15 min o más de retraso "
                    f"(máximo {s['max_delay_min']} min); {incidents} y {alerts}.{est}"),
        "trenes_renfe_con_dato_real": s["trains"],
        "trenes_con_retraso_15_min_o_mas": s["delayed_15"],
        "retraso_medio_min": s["avg_delay_min"],
        "retraso_maximo_min": s["max_delay_min"],
        "puntualidad_pct": s["punctuality_pct"],
        "incidencias_activas": s["active_incidents"],
        "alertas_abiertas": s["open_alerts"],
        "trenes_ouigo_iryo_estimados": s["estimated_trains"],
        "nota_estimados": "Ouigo/Iryo no publican posición ni retraso: su posición se estima por horario, "
                          "no se sabe si van con retraso y no generan alertas.",
    }
    return data, (f"{count(s['trains'], 'tren Renfe observado', 'trenes Renfe observados')} y "
                  f"{count(s['estimated_trains'], 'estimado', 'estimados')} por horario, "
                  f"retraso medio {s['avg_delay_min']} min, {s['delayed_15']} con ≥15 min, "
               f"{count(s['active_incidents'], 'incidencia')}, {count(s['open_alerts'], 'alerta abierta', 'alertas abiertas')}")


def delayed_trains(min_delay: int = 15):
    min_delay = max(0, min(int(min_delay), 300))
    rows = db.trains(min_delay)
    fired: dict[str, list[str]] = {}
    for a in db.alerts():
        for tid in a["train_ids"]:
            fired.setdefault(tid, []).append(a["criterion"])
    top = [{**_t(r), "alertas": fired.get(r["id"], [])} for r in rows[:5]]
    return ({"total": f"{count(len(rows), 'tren', 'trenes')} con retraso de {min_delay} min o más", "mas_retrasados": top},
            f"{count(len(rows), 'tren', 'trenes')} con ≥{min_delay} min")


def train_details(train_id: str):
    tid = str(train_id).strip()
    row = db.train(tid) or next((r for r in db.trains() if tid and tid in r["id"]), None)
    if not row:
        return {"error": f"Tren '{tid}' no está en la última captura"}, f"tren {tid} no encontrado"
    delays = [h["delay_min"] for h in db.history(row["id"], 30)][-8:]
    alerts = [{k: a[k] for k in ("criterion", "level", "title")} for a in db.alerts() if row["id"] in a["train_ids"]]
    return ({"train": _t(row), "delay_history": delays, "alerts": alerts},
            f"{row['id']}: {row['delay_min']} min, {count(len(alerts), 'alerta')}")


def active_incidents():
    rows = db.incidents()
    impact = [r for r in rows if (r["severity"] or 0) >= 1]
    items = [{k: r[k] for k in ("title", "detail", "line", "severity")} | {"detail": (r["detail"] or "")[:240]}
             for r in impact[:6]]
    return {"count": len(rows), "with_service_impact": len(impact), "incidents": items}, \
        f"{count(len(rows), 'incidencia')} ({len(impact)} con afección)"


LEVEL_ES = {"critical": "crítica", "warning": "aviso", "info": "informativa"}


def open_alerts(level: str = ""):
    """Open alerts in priority order (critical, warning, info; newest first), with a fixed summary line."""
    rows = [a for a in db.alerts() if a["status"] == "open" and (not level or a["level"] == level)]
    counts = {}
    for a in rows:
        counts[LEVEL_ES[a["level"]]] = counts.get(LEVEL_ES[a["level"]], 0) + 1
    order = "; ".join(f"{i}. {a['title']} [{a['criterion']}]" for i, a in enumerate(rows[:3], 1))
    resumen = (f"{count(len(rows), 'alerta abierta', 'alertas abiertas')} (" + ", ".join(f"{n} {k}" for k, n in counts.items()) +
               f"). Orden de atención: {order}." if rows else "No hay alertas abiertas.")
    return ({"resumen": resumen, "alertas_por_prioridad": [
                {"prioridad": i, "nivel": LEVEL_ES[a["level"]], "criterio": a["criterion"], "titulo": a["title"],
                 "detalle": a["detail"], "trenes": a["train_ids"]} for i, a in enumerate(rows[:8], 1)]},
            f"{count(len(rows), 'alerta abierta', 'alertas abiertas')}")


def risk_analysis(focus: str = "todo", train_ids: list[str] | None = None):
    """Same deterministic analysis as notebooks/analisis_riesgos_ave.ipynb (services/analysis/risk.py)."""
    report = risk.analyze(db.trains(), db.incidents(), risk.derive_speeds(db.positions_since(30)))
    out = risk.select_focus(report, focus, train_ids or ())
    pairs = len(out.get("parejas_cercanas", []))
    return out, (f"{count(report['trenes_observados'], 'tren analizado', 'trenes analizados')}, {report['cobertura_velocidad']}, "
                 f"{pairs} parejas a ≤{risk.PAIR_KM} km; foco: {out['foco']}")


def search_manuals(query: str, criterion: str = "", k: int = 3):
    resp = httpx.post(f"{config.RAG_URL}/search", timeout=60,
                      json={"query": query, "k": k, "criterion": criterion or None})
    resp.raise_for_status()
    hits = resp.json()["results"]
    result = {"results": [{"source": h["source"], "section": h["section"], "page": h.get("page") or None,
                           "criterion": h.get("criterion", ""), "score": h["score"], "match": h.get("match"),
                           "text": h["text"][:750]} for h in hits]}
    return result, f"{len(hits)} fragmentos" + (f" (criterio {criterion})" if criterion else "")


REGISTRY = {f.__name__: f for f in (network_summary, delayed_trains, train_details, active_incidents,
                                    open_alerts, risk_analysis, search_manuals)}


def _schema(name, description, props=None, required=()):
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": props or {}, "required": list(required)}}}


SCHEMAS = [
    _schema("network_summary", "Estado actual de la red: trenes, retraso medio, incidencias, alertas."),
    _schema("delayed_trains", "Trenes con retraso >= min_delay minutos.", {"min_delay": {"type": "integer"}}),
    _schema("train_details", "Detalle de un tren y sus alertas.", {"train_id": {"type": "string"}}, ["train_id"]),
    _schema("active_incidents", "Incidencias activas publicadas."),
    _schema("open_alerts", "Alertas abiertas detectadas por el sistema."),
    _schema("risk_analysis", "Análisis determinista de riesgo: velocidad GPS, trenes cercanos entre sí, incidencias cerca "
            "de trenes. focus: flota | proximidad | incidencias | retrasos | todo.",
            {"focus": {"type": "string"}, "train_ids": {"type": "array", "items": {"type": "string"}}}),
    _schema("search_manuals", "Busca en el Reglamento de Circulación Ferroviaria y en los criterios de vigilancia.",
            {"query": {"type": "string"}, "criterion": {"type": "string"}}, ["query"]),
]


def call(name: str, args: dict | None):
    fn = REGISTRY.get(name)
    if fn is None:
        return {"error": f"Herramienta no permitida: {name}"}, "rechazada: no está en la lista permitida"
    accepted = inspect.signature(fn).parameters
    args = {k: v for k, v in (args or {}).items() if k in accepted and v not in (None, "")}  # small models add junk args
    try:
        return fn(**args)
    except TypeError as exc:
        return {"error": f"Argumentos inválidos: {exc}"}, "argumentos inválidos"
    except httpx.HTTPError as exc:
        return {"error": f"Servicio no disponible: {type(exc).__name__}"}, "servicio RAG no disponible"
