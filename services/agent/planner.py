"""Planner: decides which read-only tools answer a question, before the model is called.

Keyword routing instead of letting a 3B model choose: it is transparent (the plan is shown as a step),
testable, and reliable on CPU. The model can still ask for one more tool when the plan found no data tool.
"""

from __future__ import annotations

import re

from services.common import db
from services.common.text import fold

from .citations import CRITERION

_TRAIN = re.compile(r"\b(\d{4,5})\b")
# Criteria worth grounding on when a tool returned that kind of data.
_TOPIC_CRITERIA = {"delayed_trains": "CR-RET-01", "active_incidents": "CR-INC-01"}

Step = tuple[str, dict, str]  # (tool name, arguments, why it was chosen)


def plan(question: str) -> list[Step]:
    """Keyword routing: transparent, testable, and makes small models reliable. Returns (tool, args, why)."""
    q = fold(question)
    steps = []
    known = [t["id"] for t in db.trains()]
    for number in dict.fromkeys(_TRAIN.findall(question)):
        match = next((tid for tid in known if number in tid), None)
        if match:
            steps.append(("train_details", {"train_id": match}, f"menciona el tren {match}"))
    regulatory = any(w in q for w in ("reglamento", "rcf", "norma", "que dice", "senal", "maquinista", "articulo",
                                      "ley ", "real decreto", "aesf", "procedimiento", "obligacion"))
    live = not regulatory or any(w in q for w in ("ahora", "actual", "hoy", "en este momento"))
    if not live:
        crit = CRITERION.search(question)
        return steps + [("search_manuals", {"query": question, "criterion": crit.group(0).upper() if crit else ""},
                         "pregunta normativa: solo manuales")]
    if any(w in q for w in ("retras", "demora", "puntual", "tarde")):
        m = re.search(r"(\d+)\s*min", q)
        steps.append(("delayed_trains", {"min_delay": int(m.group(1)) if m else 15}, "pregunta por retrasos"))
    if any(w in q for w in ("incidencia", "averia", "obra", "aviso", "cercanias", "rodalies")):
        steps.append(("active_incidents", {}, "pregunta por incidencias"))
    if any(w in q for w in ("alerta", "riesgo", "anomal", "prevenir", "priori", "proximidad", "atencion")):
        steps.append(("open_alerts", {}, "pregunta por alertas"))
    if any(w in q for w in ("riesgo", "priori", "proximidad", "cerca", "velocidad", "peligro", "cruce")):
        focus = "proximidad" if any(w in q for w in ("proximidad", "cerca", "cruce")) else "todo"
        steps.append(("risk_analysis", {"focus": focus}, "análisis de riesgo (mismo código que el notebook)"))
    if any(w in q for w in ("estado", "resumen", "como esta", "como va", "general")) or not steps:
        steps.append(("network_summary", {}, "pregunta general por la red"))
        if not any(n == "open_alerts" for n, _, _ in steps):
            steps.append(("open_alerts", {}, "el estado de la red incluye sus alertas"))
    crit = CRITERION.search(question)
    if crit:
        steps.append(("search_manuals", {"query": question, "criterion": crit.group(0).upper()}, "criterio citado"))
    elif any(n == "open_alerts" for n, _, _ in steps):
        top = [a for a in db.alerts() if a["status"] == "open"][:2]
        query = ". ".join(f"{a['title']}. {a['detail']}" for a in top) or question
        steps.append(("search_manuals", {"query": query, "criterion": top[0]["criterion"] if top else ""},
                      "criterios de las alertas abiertas"))
    else:
        steps.append(("search_manuals", {"query": question, "criterion": ""}, "fundamentar con manuales"))
    return steps


def criteria_to_ground(results: list) -> list[str]:
    """Criteria behind the alerts/topics the tools returned that were not retrieved yet (at most 2)."""
    hinted = []
    for name, _, res in results:
        hinted += [a["criterion"] for a in res.get("alerts", [])] if isinstance(res, dict) else []
        if name in _TOPIC_CRITERIA:
            hinted.append(_TOPIC_CRITERIA[name])
    asked = {a.get("criterion") for n, a, _ in results if n == "search_manuals"}
    return [c for c in dict.fromkeys(hinted) if c not in asked][:2]
