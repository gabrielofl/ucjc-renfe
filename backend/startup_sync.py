"""One background acquisition pass for every catalogued source at backend startup."""

from __future__ import annotations

import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import db, network_data, sources

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "services"
COLLECTOR = SERVICES / "collector"
for path in (str(SERVICES), str(COLLECTOR)):
    if path not in sys.path:
        sys.path.insert(0, path)

from common.availability import assess_availability
from common.http_fetch import FetchError
from common.normalizer import normalize_source
from common.quality import analyze_quality
from common.source_catalog import SOURCE_BY_ID
from common.store import save_source_snapshot
from schedule import fetch_with_meta as fetch_gtfs

log = logging.getLogger(__name__)


def _report(source_id: str, started: str, run_id: str, error: Exception) -> dict:
    captured = datetime.now(timezone.utc).isoformat()
    metadata = error.metadata if isinstance(error, FetchError) else None
    availability = assess_availability(
        source_id, error=str(error), error_metadata=metadata, captured_at=captured
    )
    report = {
        "run_id": run_id,
        "source_id": source_id,
        "started_at": started,
        "captured_at": captured,
        "quality": None,
        "availability": availability,
        "error": f"{type(error).__name__}: {error}",
    }
    db.save_etl_source([], report)
    return report


def _persist(
    source_id: str, payload, started: str, run_id: str, fetch_meta=None
) -> dict:
    captured = datetime.now(timezone.utc).isoformat()
    rows = normalize_source(source_id, payload, captured, run_id)
    quality = analyze_quality(source_id, payload, rows)
    availability = assess_availability(
        source_id,
        fetch=fetch_meta or {},
        captured_at=captured,
        records=rows,
        quality=quality,
    )
    source = SOURCE_BY_ID[source_id]
    report = {
        "run_id": run_id,
        "source_id": source_id,
        "started_at": started,
        "captured_at": captured,
        "quality": quality,
        "availability": availability,
        "source_attribution": source["attribution"],
        "source_license": source["license"],
        "error": "",
    }
    db.save_etl_source(rows, report)
    if availability["status"] in {
        "available",
        "available_with_quality_issues",
        "empty",
    }:
        save_source_snapshot(
            db.DATA_DIR / "source_snapshots", source_id, payload, report
        )
    return report


def _sync_source(source_id: str) -> dict:
    started = datetime.now(timezone.utc).isoformat()
    run_id = str(uuid4())
    try:
        if source_id in sources.URLS:
            sources.sync(source_id)
            return {"source_id": source_id, **sources.LAST_RUN.get(source_id, {})}
        if source_id == "renfe_gtfs_static":
            schedule, fetch_meta = fetch_gtfs()
            payload = {
                "route_id": "MAD-SEV",
                "attribution": SOURCE_BY_ID[source_id]["attribution"],
                "license": SOURCE_BY_ID[source_id]["license"],
                "stations": schedule["stations"],
                "station_variants": schedule["station_variants"],
                "trip_ids": sorted(schedule["trip_ids"]),
            }
            report = _persist(source_id, payload, started, run_id, fetch_meta)
            db.save_route_stations("MAD-SEV", schedule)
            return report
        if source_id == "cnig_igr_rt":
            network_data.download()
            payload = network_data.load()
            return _persist(source_id, payload, started, run_id)
        raise ValueError(f"No existe adaptador de captura para {source_id}")
    except Exception as exc:
        log.exception("Falló la captura inicial de %s", source_id)
        if source_id in sources.URLS:
            return {
                "source_id": source_id,
                **sources.LAST_RUN.get(source_id, {}),
                "error": str(exc),
            }
        try:
            return _report(source_id, started, run_id, exc)
        except Exception:
            log.exception("No se pudo persistir el resultado fallido de %s", source_id)
            return {"source_id": source_id, "error": str(exc)}


def run_initial_sync() -> list[dict]:
    """Fetch only AVE-supporting fault candidates and official rail geometry."""
    source_ids = ["trenalia_incidents", "cnig_igr_rt"]
    with ThreadPoolExecutor(
        max_workers=min(len(source_ids), 8), thread_name_prefix="initial-source-sync"
    ) as pool:
        reports = list(pool.map(_sync_source, source_ids))
    log.info("Captura inicial terminada para %d orígenes", len(reports))
    return reports
