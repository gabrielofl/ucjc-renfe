"""Allowlisted notification hook registry; delivery adapters are explicit."""

def _local_demo(finding_id, payload):
    """Validated human approval sink for the academic demo; performs no network I/O."""
    from . import db

    outbox_id = db.approve_notification(finding_id, payload)
    return {
        "id": outbox_id,
        "status": "local_demo_only",
        "message": "Decisión humana registrada en PostgreSQL local. No se envió ninguna notificación.",
    }


HOOKS = {"local_demo": _local_demo}


def execute_validated_hook(hook_id, finding_id, payload):
    """Execute only a registered sink after the operator uses the UI control."""
    hook = HOOKS.get(hook_id)
    if hook is None:
        raise ValueError("Hook de notificación no permitido")
    return hook(finding_id, payload)
