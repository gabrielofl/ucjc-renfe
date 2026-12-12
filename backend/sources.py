"""Feed acquisition and persistence adapters; transformations are shared."""

import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import db

SERVICES_DIR = Path(__file__).resolve().parents[1] / "services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))

from common.normalizer import normalize_source
from common.availability import assess_availability
from common.http_fetch import FetchError, fetch_json
from common.quality import analyze_quality
from common.source_catalog import MANUAL_FEED_IDS, SOURCE_BY_ID, SOURCE_CATALOG
from common.store import save_source_snapshot

URLS = {source_id: SOURCE_BY_ID[source_id]["url"] for source_id in MANUAL_FEED_IDS}
SOURCES = [
    {
        key: source[key]
        for key in (
            "id",
            "name",
            "kind",
            "cadence",
            "license",
            "attribution",
            "url",
            "expected_fields",
            "ingestion",
            "stale_after_seconds",
        )
    }
    for source in SOURCE_CATALOG
]
LAST_ATTRIBUTION: dict[str, str] = {}
LAST_RUN: dict[str, dict] = {}


def fetch(url: str):
    payload, _ = fetch_json(url)
    return payload


def sync(source: str) -> int:
    """Fetch one manually enabled feed, normalize once, and persist normalized rows."""
    if source not in URLS:
        raise ValueError("Fuente no permitida")
    captured = datetime.now(timezone.utc).isoformat()
    run_id = str(uuid4())
    started = captured
    try:
        payload, fetch_meta = fetch_json(URLS[source])
        captured = datetime.now(timezone.utc).isoformat()
        records = normalize_source(source, payload, captured, run_id)
        quality = analyze_quality(source, payload, records)
        availability = assess_availability(
            source,
            fetch=fetch_meta,
            captured_at=captured,
            records=records,
            quality=quality,
        )
    except Exception as exc:
        fetch_meta = exc.metadata if isinstance(exc, FetchError) else {}
        availability = assess_availability(
            source,
            error=str(exc),
            error_metadata=fetch_meta,
            captured_at=datetime.now(timezone.utc).isoformat(),
        )
        source_report = {
            "run_id": run_id,
            "source_id": source,
            "started_at": started,
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "quality": None,
            "availability": availability,
            "error": str(exc),
        }
        LAST_RUN[source] = {
            "quality": None,
            "availability": availability,
        }
        db.save_etl_source([], source_report)
        raise
    source_report = {
        "run_id": run_id,
        "source_id": source,
        "started_at": started,
        "captured_at": captured,
        "quality": quality,
        "availability": availability,
        "source_attribution": SOURCE_BY_ID[source]["attribution"],
        "source_license": SOURCE_BY_ID[source]["license"],
        "error": "",
    }
    LAST_RUN[source] = {"quality": quality, "availability": availability}
    db.save_etl_source(records, source_report)
    if availability["status"] in {
        "available",
        "available_with_quality_issues",
        "empty",
    }:
        save_source_snapshot(
            db.DATA_DIR / "source_snapshots", source, payload, source_report
        )
    LAST_ATTRIBUTION[source] = SOURCE_BY_ID[source]["attribution"]
    next(item for item in SOURCES if item["id"] == source)["last_attribution"] = (
        LAST_ATTRIBUTION[source]
    )

    if source in ("renfe_positions", "radar_fleet", "trenalia_trains"):
        items = [
            {
                "id": f"{source}-{record['train_id']}-{record.get('trip_id') or ''}",
                "lat": record["lat"],
                "lon": record["lon"],
                "delay": record["delay_minutes"],
                "product": record["product"] or "",
                "origin": record["origin"] or "",
                "destination": record["destination"] or "",
                "next_stop": record["next_stop"] or "",
                "status": record["status"] or "",
            }
            for record in records
        ]
        db.save_trains(source, items, captured)
    elif source in ("renfe_alerts", "trenalia_incidents"):
        items = [
            {
                "id": f"{source}-{record['source_entity_id'] or record['record_id']}",
                "title": record["title"] or "Incidencia",
                "detail": record["detail"] or "",
                "lat": record["lat"],
                "lon": record["lon"],
                "observed_at": record.get("observed_at"),
                "attributes": record.get("attributes", {}),
            }
            for record in records
        ]
        db.save_incidents(source, items, captured)
    else:
        db.save_dataset(source, records, captured)
    return len(records)
