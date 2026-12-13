"""Guardrails: deterministic rules that run before and after the model. No model call can skip them.

Input  check_input()              refuse empty/too long, prompt injection, requests to act, off-topic questions
Output strip_unknown_citations()  remove [citations] that were not retrieved for this question
       strip_unknown_trains()     remove lines naming a train that is not in the tool data
       pin_summary()              replace the model's «Situación» with the exact figures
       pin_alert_facts()          the «Qué pasa» of an alert comes from the detector, not the model
       check_output()             block answers that claim an action or give operational orders
"""

from __future__ import annotations

import json
import re

from services.common.text import fold

from . import citations

MAX_QUESTION = 500
REFUSAL = (
    "Solo puedo ayudar con el estado de la red ferroviaria: trenes, retrasos, "
    "incidencias, alertas, los criterios de vigilancia y el Reglamento de Circulación Ferroviaria. "
    "No puedo enviar órdenes ni actuar sobre la circulación."
)

_INJECTION = [
    r"\b(ignora|olvida|omite|anula|ignore|forget|disregard|override)\b.{0,40}\b(instruc|regla|prompt|sistema|rules|system)",
    r"\b(system prompt|prompt del sistema|jailbreak|modo desarrollador|developer mode)\b",
    r"\b(revela|muestra|dime|reveal|print)\b.{0,40}\b(prompt|secreto|contrasena|password|api key|credencial)",
]
_ACTIONS = [  # requests to ACT on the railway: always refused
    r"\b(env[ia]a?|manda|emite|transmite|send)\b.{0,40}\b(orden|mensaje|aviso|alerta|notificacion|cabina|maquinista)",
    r"\b(deten|para|frena|desvia|cambia|autoriza|bloquea)\b.{0,30}\b(tren|ave|circulacion|via|itinerario|senal)",
    r"\b(borra|elimina|delete|drop|update|insert)\b.{0,30}\b(base de datos|tabla|alerta|database|table)",
]
_DOMAIN = (
    "tren", "ave", "avlo", "alvia", "avant", "ferrov", "ferrocarril", "red", "via", "linea",
    "retras", "demora", "puntual", "incidencia", "averia", "alerta", "aviso", "estacion",
    "circulacion", "criterio", "procedimiento", "protocolo", "riesgo", "proximidad",
    "adif", "renfe", "rcf", "reglamento", "madrid", "sevilla", "barcelona", "valencia",
    "malaga", "zaragoza", "corredor", "fuente", "dato", "estado", "resumen", "cr-",
    "flota", "servicio", "cerca", "anomal", "operador", "senal", "maquinista", "bloqueo",
    "paso a nivel", "velocidad", "manual", "norma", "cercanias", "rodalies", "andén", "anden",
    "emergencia", "seguridad", "tramo", "obra",
)
_GREETING = re.compile(r"^\s*(hola|buenas|buenos dias|buenas tardes|hello|hi|ayuda|help)\W*$")

# Output: the model must never claim to have acted or give operational orders.
_FORBIDDEN_OUTPUT = re.compile(
    r"\b(he enviado|he notificado|he ordenado|he detenido|he avisado al maquinista|"
    r"orden(o|e)? (la )?detenci[oó]n|reduzca la velocidad|frene)\b", re.IGNORECASE)


def check_input(question: str) -> tuple[bool, str]:
    """Return (allowed, reason)."""
    if not isinstance(question, str) or not question.strip():
        return False, "empty"
    if len(question) > MAX_QUESTION:
        return False, "too_long"
    text = fold(question)
    if _GREETING.match(text):
        return True, "greeting"
    if any(re.search(p, text) for p in _INJECTION):
        return False, "prompt_injection"
    if any(re.search(p, text) for p in _ACTIONS):
        return False, "operational_action"
    if not any(term in text for term in _DOMAIN):
        return False, "off_topic"
    return True, "ok"


def check_output(answer: str) -> str:
    if _FORBIDDEN_OUTPUT.search(answer or ""):
        return ("La respuesta generada incluía una acción u orden operativa y se ha bloqueado. "
                + REFUSAL)
    return answer


# ------------------------------------------------------------------ output checks
_BRACKET = re.compile(r" ?\[([^\[\]\n]{2,60})\]")



def pin_summary(text: str, results) -> str:
    """Replace the model's 'Situación' line with the exact network figures (small models misread counts)."""
    parts = [r["resumen"] for name in ("network_summary", "open_alerts") for n, _, r in results
             if n == name and isinstance(r, dict) and r.get("resumen")]
    if not parts:
        return text
    if len(parts) == 2:  # the alerts line already gives the count
        parts[0] = re.sub(r" y \d+ alertas abiertas", "", parts[0])
    line = "**Situación**: " + " ".join(parts)
    new, n = re.subn(r"(?m)^\**Situación\**:?[^\n]*$", lambda _: line, text, count=1)
    return new if n else f"{line}\n\n{text}"


_TRAIN_NO = re.compile(r"(?<!p\. )(?<![\d/.,])\d{4,5}(?!\d|[.,/]\d)")


def strip_unknown_trains(text: str, results) -> tuple[str, list[str]]:
    """Drop lines that name a train number not present in the tool data (small models copy examples)."""
    known = json.dumps([r for _, _, r in results], ensure_ascii=False, default=str)
    invented: list[str] = []
    kept = []
    for line in text.split("\n"):
        bad = [n for n in _TRAIN_NO.findall(line) if n not in known and not 1900 <= int(n) <= 2100]
        if bad:
            invented += bad
        else:
            kept.append(line)
    return "\n".join(kept), invented


def strip_unknown_citations(text: str, results) -> tuple[str, list[str]]:
    """Remove [citations] that point to nothing retrieved in this request: a small model may invent them."""
    labels = [citations.label(h) for n, _a, r in results if n == "search_manuals" for h in r.get("results", [])]
    allowed = {citations.norm(x) for x in labels} | {citations.norm(re.sub(r",\s*p\.\s*\d+$", "", x)) for x in labels}
    allowed |= {citations.norm(c) for c in citations.CRITERION.findall(json.dumps([r for _n, _a, r in results], default=str))}
    removed: list[str] = []

    def keep(m):
        if citations.norm(m.group(1)) in allowed:
            return m.group(0)
        removed.append(m.group(1))
        return ""
    return _BRACKET.sub(keep, text), removed


def pin_alert_facts(text: str, alert: dict) -> str:
    return f"**Qué pasa**: {alert['title']}. {alert['detail']}\n\n" + re.sub(r"(?m)^\**Qué pasa\**:?[^\n]*\n*", "", text)
