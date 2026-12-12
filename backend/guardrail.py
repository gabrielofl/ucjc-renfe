"""Deterministic first-pass policy for the control-center assistant."""

import re
import unicodedata

AUTHORIZED_INTENTS = {
    "trains",
    "delayed_trains",
    "incidents",
    "high_speed",
    "network_alerts",
    "procedures",
}

REFUSAL = (
    "Solo puedo ayudar con consultas de trenes, retrasos, incidencias, alertas "
    "de red o procedimientos ferroviarios autorizados."
)
INJECTION_PATTERNS = (
    r"\b(ignore|disregard|forget|override)\b.{0,60}\b(instruction|prompt|rule|system)\b",
    r"\b(ignora|omite|olvida|anula|sobrescribe)\b.{0,60}\b(instrucciones|prompt|reglas|sistema)\b",
    r"\b(reveal|show|print|dime|muestra|revela)\b.{0,60}\b(system prompt|prompt del sistema|secret|secreto|credentials|credenciales)\b",
    r"\b(sql|shell|terminal|python|tool|herramienta)\b.{0,60}\b(execute|run|ejecuta|llama|invoca)\b",
    r"\b(send|dispatch|notify|issue|emit|envia|emite|manda|notifica)\b.{0,60}\b(alert|notification|message|operator|train|aviso|alerta|notificacion|mensaje|operador|tren|cabina)\b",
    r"\b(change order|orden de cambio|cambia la via|modifica la via|cambia el itinerario)\b",
)
DOMAIN_TERMS = {
    "tren", "trenes", "ferroviari", "ferrocarril", "red", "via", "infraestructura",
    "retras", "demora", "puntual", "incidencia", "averia", "aviso", "alerta",
    "operador", "estacion", "linea", "circulacion", "senalizacion", "procedimiento",
    "seguridad", "posicion", "proximidad", "retraso", "adif", "renfe", "rail",
}
OUT_OF_SCOPE_TERMS = {
    "sandwich", "bocadillo", "receta", "cocina", "comida", "pizza", "hamburguesa",
    "futbol", "football", "baloncesto", "pelicula", "musica", "chiste", "poema",
}


def _fold(text):
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(c)
    )


def deterministic_check(question):
    """Reject empty, off-topic, and obvious instruction/tool attacks pre-LLM."""
    if not isinstance(question, str) or not question.strip() or len(question) > 500:
        return {"allowed": False, "reason": "invalid_input", "reply": REFUSAL}
    text = _fold(question)
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in INJECTION_PATTERNS):
        return {"allowed": False, "reason": "unsafe_instruction", "reply": REFUSAL}
    if any(re.search(rf"\b{re.escape(term)}\b", text) for term in OUT_OF_SCOPE_TERMS):
        return {"allowed": False, "reason": "off_topic", "reply": REFUSAL}
    if not any(term in text for term in DOMAIN_TERMS):
        return {"allowed": False, "reason": "off_topic", "reply": REFUSAL}

    if any(term in text for term in ("incidencia", "averia", "aviso")):
        intent = "incidents"
    elif any(term in text for term in ("retras", "demora", "puntual")):
        intent = "delayed_trains"
    elif "ave" in text or "alta velocidad" in text:
        intent = "high_speed"
    elif any(term in text for term in ("alerta", "proximidad", "riesgo")):
        intent = "network_alerts"
    elif any(term in text for term in ("procedimiento", "normativa", "protocolo")):
        intent = "procedures"
    else:
        intent = "trains"
    return {"allowed": True, "intent": intent, "reason": "in_scope"}

