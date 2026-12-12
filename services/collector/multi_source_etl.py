"""Notebook-facing ETL runner; transforms live in the shared normalizer."""

from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
SERVICES_DIR = ROOT / "services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))

from common.availability import assess_availability
from common.http_fetch import FetchError, fetch_json
from common.normalizer import normalize_source
from common.quality import analyze_quality
from common.source_catalog import MANUAL_FEED_IDS, SOURCE_BY_ID, SOURCE_CATALOG


def collect_all(
    source_ids: list[str] | None = None, previous_report: list[dict] | None = None
) -> tuple[list[dict], list[dict]]:
    """Fetch configured live feeds concurrently so a slow origin cannot block others."""
    selected = source_ids if source_ids is not None else list(MANUAL_FEED_IDS)
    run_id = str(uuid4())
    all_rows: list[dict] = []
    previous_by_source = {
        item.get("source_id"): item.get("quality") for item in (previous_report or [])
    }

    def collect_one(source_id: str) -> tuple[list[dict], dict]:
        started = datetime.now(timezone.utc)
        if source_id not in SOURCE_BY_ID:
            return [], {
                "run_id": run_id,
                "source_id": source_id,
                "ok": False,
                "records": 0,
                "started_at": started.isoformat(),
                "captured_at": None,
                "availability": {
                    "status": "unknown_source",
                    "error": "Origen no registrado",
                },
                "error": "Origen no registrado",
            }
        fetch_meta = {}
        try:
            source = SOURCE_BY_ID[source_id]
            payload, fetch_meta = fetch_json(source["url"])
            captured_at = datetime.now(timezone.utc).isoformat()
            rows = normalize_source(source_id, payload, captured_at, run_id)
            quality = analyze_quality(
                source_id, payload, rows, previous_by_source.get(source_id)
            )
            availability = assess_availability(
                source_id,
                fetch=fetch_meta,
                captured_at=captured_at,
                records=rows,
                quality=quality,
            )
            return rows, {
                "run_id": run_id,
                "source_id": source_id,
                "ok": True,
                "records": len(rows),
                "started_at": started.isoformat(),
                "captured_at": captured_at,
                "quality": quality,
                "availability": availability,
                "error": "",
            }
        except Exception as exc:
            error_meta = exc.metadata if isinstance(exc, FetchError) else fetch_meta
            captured_at = datetime.now(timezone.utc).isoformat()
            availability = assess_availability(
                source_id,
                error=str(exc),
                error_metadata=error_meta,
                captured_at=captured_at,
            )
            return [], {
                "run_id": run_id,
                "source_id": source_id,
                "ok": False,
                "records": 0,
                "started_at": started.isoformat(),
                "captured_at": captured_at,
                "availability": availability,
                "error": f"{type(exc).__name__}: {exc}",
            }

    if not selected:
        return all_rows, []
    with ThreadPoolExecutor(
        max_workers=min(len(selected), 8), thread_name_prefix="rail-source"
    ) as pool:
        results = list(pool.map(collect_one, selected))
    report = []
    for rows, source_report in results:
        all_rows.extend(rows)
        report.append(source_report)
    return all_rows, report


def load_snapshots(
    snapshot_dir: str | Path, source_ids: list[str] | None = None
) -> dict[str, dict]:
    """Load persisted source snapshots without making any network request."""
    snapshot_dir = Path(snapshot_dir)
    project_root = Path(__file__).resolve().parents[2]
    selected = (
        source_ids
        if source_ids is not None
        else [source["id"] for source in SOURCE_CATALOG]
    )
    snapshots = {}
    for source_id in selected:
        path = snapshot_dir / f"{source_id}.json"
        if not path.exists():
            reference = {
                "renfe_gtfs_static": project_root
                / "services"
                / "web"
                / "data"
                / "madrid_sevilla_stations.json",
                "cnig_igr_rt": project_root
                / "frontend"
                / "data"
                / "rail_network.geojson",
            }.get(source_id)
            if reference is None or not reference.exists():
                snapshots[source_id] = {
                    "error": "No hay snapshot local",
                    "path": str(path),
                }
                continue
            try:
                snapshots[source_id] = {
                    "source_id": source_id,
                    "run_id": "saved-reference",
                    "captured_at": None,
                    "snapshot_kind": "saved_reference",
                    "payload": json.loads(reference.read_text(encoding="utf-8")),
                    "path": str(reference),
                }
            except Exception as exc:
                snapshots[source_id] = {
                    "error": f"{type(exc).__name__}: {exc}",
                    "path": str(reference),
                }
            continue
        try:
            wrapper = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(wrapper, dict) or "payload" not in wrapper:
                raise ValueError(
                    "El snapshot debe contener payload y metadatos de captura"
                )
            if wrapper.get("source_id") != source_id:
                raise ValueError(
                    "El source_id del snapshot no coincide con su nombre de archivo"
                )
            if wrapper.get("snapshot_kind") != "saved_reference" and (
                not isinstance(wrapper.get("captured_at"), str)
                or not wrapper["captured_at"]
            ):
                raise ValueError("El snapshot debe conservar captured_at")
            snapshots[source_id] = wrapper
        except Exception as exc:
            snapshots[source_id] = {
                "error": f"{type(exc).__name__}: {exc}",
                "path": str(path),
            }
    return snapshots


def process_snapshots(
    snapshots: dict[str, dict],
    source_ids: list[str] | None = None,
    previous_report: list[dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Normalize and assess local snapshots for the academic notebook."""
    selected = (
        source_ids
        if source_ids is not None
        else [source["id"] for source in SOURCE_CATALOG]
    )
    run_id = str(uuid4())
    previous_by_source = {
        item.get("source_id"): item.get("quality") for item in (previous_report or [])
    }
    all_rows: list[dict] = []
    report: list[dict] = []
    for source_id in selected:
        snapshot = snapshots.get(source_id, {"error": "No hay snapshot local"})
        if snapshot.get("error"):
            report.append(
                {
                    "run_id": run_id,
                    "source_id": source_id,
                    "ok": False,
                    "records": 0,
                    "quality": None,
                    "availability": {
                        "status": "baseline_missing",
                        "error": snapshot["error"],
                    },
                    "captured_at": None,
                    "error": snapshot["error"],
                }
            )
            continue
        captured_at = snapshot.get("captured_at")
        try:
            rows = normalize_source(source_id, snapshot["payload"], captured_at, run_id)
            quality = analyze_quality(
                source_id, snapshot["payload"], rows, previous_by_source.get(source_id)
            )
            availability = assess_availability(
                source_id, captured_at=captured_at, records=rows, quality=quality
            )
            if snapshot.get("snapshot_kind") == "saved_reference":
                availability["status"] = "saved_reference"
                availability["freshness_note"] = (
                    "Fecha de captura de origen no disponible"
                )
            all_rows.extend(rows)
            report.append(
                {
                    "run_id": run_id,
                    "source_id": source_id,
                    "ok": True,
                    "records": len(rows),
                    "quality": quality,
                    "availability": availability,
                    "captured_at": captured_at,
                    "error": "",
                }
            )
        except Exception as exc:
            report.append(
                {
                    "run_id": run_id,
                    "source_id": source_id,
                    "ok": False,
                    "records": 0,
                    "quality": None,
                    "availability": {
                        "status": "snapshot_invalid",
                        "error": f"{type(exc).__name__}: {exc}",
                    },
                    "captured_at": captured_at,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
    return all_rows, report


def save_run(
    rows: list[dict], report: list[dict], output_dir: str | Path
) -> tuple[Path, Path]:
    """Write normalized JSONL and a per-source run report, never raw payloads."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    run_id = report[0]["run_id"] if report else str(uuid4())
    safe_id = run_id.replace("-", "")
    data_path = output_dir / f"rail_network_{safe_id}.jsonl"
    report_path = output_dir / f"rail_network_{safe_id}_sources.json"
    data_path.write_text(
        "".join(
            json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows
        ),
        encoding="utf-8",
    )
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return data_path, report_path


def load_latest_report(output_dir: str | Path) -> list[dict] | None:
    """Load the most recently written source report for schema comparison."""
    reports = sorted(
        Path(output_dir).glob("rail_network_*_sources.json"),
        key=lambda path: path.stat().st_mtime_ns,
    )
    if not reports:
        return None
    payload = json.loads(reports[-1].read_text(encoding="utf-8"))
    return payload if isinstance(payload, list) else None
