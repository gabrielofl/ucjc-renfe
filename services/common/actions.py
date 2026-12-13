"""What an operator can do with an alert, and which action we recommend.

The whole decision flow lives here so it can be read in one go:

    alert ──► recommend(alert) ──► operator clicks a button ──► record(alert, action, note)
                                                                  ├─ alert_log row (the "Revisadas" tab)
                                                                  └─ alert leaves the open list

Sending is a recorded decision, not a delivery: no message leaves this system (academic demo). To connect a
real channel, replace `deliver()`; nothing else changes.
"""
from __future__ import annotations

from services.common import db

ACTIONS = {
    "centro_mando": "Enviada al centro de mando",
    "operador": "Enviada al operador",
    "revisada": "Revisada",
}


def recommend(alert: dict) -> dict:
    """One recommended action per alert, with the reason in plain words."""
    criterion, level = alert["criterion"], alert["level"]
    if level == "critical" or criterion == "CR-INC-01":
        return {"accion": "centro_mando",
                "motivo": "Afecta a la circulación: decide el centro de mando."}
    if criterion in ("CR-RET-01", "CR-RET-02"):
        return {"accion": "operador",
                "motivo": "Retraso de un tren: el operador avisa a los viajeros."}
    if criterion == "CR-DAT-01":
        return {"accion": "revisada", "motivo": "Fallo de la fuente de datos: comprobar el sistema."}
    return {"accion": "revisada", "motivo": "Señal informativa: basta con dejar constancia."}


def recipient(alert: dict, action: str) -> str:
    if action == "centro_mando":
        return "Centro de mando (Adif)"
    if action == "operador":
        operators = {t["operator"] for tid in alert["train_ids"] if (t := db.train(tid))}
        return ", ".join(sorted(operators)) or "Operador del tren"
    return ""


def deliver(entry: dict) -> str:
    """Delivery channel. Demo: none, the decision is only recorded. Returns what happened, for the log."""
    return "registrado (envío simulado, no sale del sistema)" if entry["action"] != "revisada" else "registrado"


def record(alert: dict, action: str, note: str = "") -> dict:
    if action not in ACTIONS:
        raise ValueError(f"Acción no permitida: {action}")
    entry = {"alert_id": alert["id"], "action": action, "recipient": recipient(alert, action), "note": note.strip(),
             "title": alert["title"], "criterion": alert["criterion"], "level": alert["level"]}
    entry["delivery"] = deliver(entry)
    db.execute("""INSERT INTO alert_log(alert_id, action, recipient, note, title, criterion, level, delivery)
                  VALUES (%(alert_id)s, %(action)s, %(recipient)s, %(note)s, %(title)s, %(criterion)s, %(level)s,
                          %(delivery)s)""", entry)
    db.execute("UPDATE alerts SET status = %s, updated_at = now() WHERE id = %s",
               ("acknowledged" if action == "revisada" else "escalated", alert["id"]))
    return {**entry, "label": ACTIONS[action]}


def log(limit: int = 30) -> list[dict]:
    rows = db.query("SELECT * FROM alert_log ORDER BY created_at DESC LIMIT %s", (limit,))
    return [{**r, "label": ACTIONS.get(r["action"], r["action"])} for r in rows]
