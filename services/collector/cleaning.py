"""Data cleaning, written in notebooks/limpieza_datos.ipynb.

The notebook explains each cleaning step in Spanish and holds its code. This module runs the notebook's code
cells once, at import, and exposes the functions they define. Cells tagged "demo" are skipped: they only show
each step on the sample in notebooks/datos_ejemplo/.
"""

from __future__ import annotations

import json
from pathlib import Path

from services.common import config

NOTEBOOK = config.ROOT / "notebooks" / "limpieza_datos.ipynb"


def load(path: Path = NOTEBOOK) -> dict:
    """Run the notebook's code cells (all but the "demo" ones) and return what they define."""
    namespace: dict = {"__name__": "limpieza_datos"}
    for n, cell in enumerate(json.loads(path.read_text(encoding="utf-8"))["cells"]):
        if cell["cell_type"] != "code" or "demo" in cell.get("metadata", {}).get("tags", []):
            continue
        source = "".join(cell["source"])
        exec(compile(source, f"{path.name}, celda {n}", "exec"), namespace)  # noqa: S102 - the repo's own notebook
    return namespace


_cells = load()

a_numero = _cells["a_numero"]
a_fecha_iso = _cells["a_fecha_iso"]
posicion_valida = _cells["posicion_valida"]
retraso_plausible = _cells["retraso_plausible"]
nombre_corto = _cells["nombre_corto"]
leer_horarios = _cells["leer_horarios"]
hora_prevista = _cells["hora_prevista"]
limpiar_trenes = _cells["limpiar_trenes"]
localizar_en_texto = _cells["localizar_en_texto"]
es_relevante_alta_velocidad = _cells["es_relevante_alta_velocidad"]
limpiar_incidencias = _cells["limpiar_incidencias"]
