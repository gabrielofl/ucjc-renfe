"""Text normalisation shared by the guardrails, the planner and the incident locator."""
from __future__ import annotations

import unicodedata


def fold(text: str) -> str:
    """Lower case without accents: 'Detén la Circulación' -> 'deten la circulacion'."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def count(n: int, singular: str, plural: str | None = None) -> str:
    """"1 incidencia", "3 incidencias": a number with the noun in the right form."""
    return f"{n} {singular if n == 1 else plural or singular + 's'}"
