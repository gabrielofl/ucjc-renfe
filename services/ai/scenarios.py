from datetime import datetime, timezone
from common.db import save_scenario, scenario

SCENARIO_ID = "SYN-001"


def create():
    now = datetime.now(timezone.utc).isoformat()
    payload = {
        "route_id": "SIM-FICTION-001",
        "source": "synthetic",
        "observed_at": now,
        "route_name": "Ruta ficticia de laboratorio (sin correspondencia geográfica)",
        "trains": [
            {
                "train_id": "SIM-A",
                "segment_id": "FICT-SEG-01",
                "speed_kmh": 250,
                "position_km": 12.0,
            },
            {
                "train_id": "SIM-B",
                "segment_id": "FICT-SEG-01",
                "speed_kmh": 245,
                "position_km": 13.2,
            },
        ],
        "separation_km": 1.2,
        "attention": "medium",
    }
    save_scenario(SCENARIO_ID, payload)
    return SCENARIO_ID, payload


def get(scenario_id=SCENARIO_ID):
    return scenario(scenario_id)
