"""Persistence for normalized records and per-source ETL run reports."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def persist_postgres_source(connection, records: list[dict], report: dict) -> int:
    """Upsert one source result and diagnostics using an open psycopg connection."""
    with connection.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO normalized_records
               (record_id,run_id,source_id,record_type,source_entity_id,observed_at,captured_at,record_json)
               VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
               ON CONFLICT(record_id) DO UPDATE SET run_id=excluded.run_id,
                 source_id=excluded.source_id,record_type=excluded.record_type,
                 source_entity_id=excluded.source_entity_id,observed_at=excluded.observed_at,
                 captured_at=excluded.captured_at,record_json=excluded.record_json""",
            [
                (
                    r["record_id"],
                    r["run_id"],
                    r["source_id"],
                    r["record_type"],
                    r.get("source_entity_id"),
                    r.get("observed_at"),
                    r["captured_at"],
                    json.dumps(r, ensure_ascii=False, sort_keys=True),
                )
                for r in records
            ],
        )
        quality, availability = report.get("quality"), report.get("availability")
        cursor.execute(
            """INSERT INTO source_runs
               (run_id,source_id,started_at,completed_at,status,quality_json,availability_json,error)
               VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s)
               ON CONFLICT(run_id,source_id) DO UPDATE SET completed_at=excluded.completed_at,
                 status=excluded.status,quality_json=excluded.quality_json,
                 availability_json=excluded.availability_json,error=excluded.error""",
            (
                report["run_id"],
                report["source_id"],
                report.get("started_at"),
                report.get("captured_at"),
                (availability or {}).get("status", "unknown"),
                json.dumps(quality) if quality is not None else None,
                json.dumps(availability) if availability is not None else None,
                report.get("error", ""),
            ),
        )
    return len(records)


def save_source_snapshot(
    snapshot_dir: str | Path, source_id: str, payload, report: dict
) -> Path:
    """Atomically replace a source's last-good raw snapshot for offline analysis."""
    availability = (report.get("availability") or {}).get("status")
    if availability not in {"available", "available_with_quality_issues", "empty"}:
        raise ValueError(f"Snapshot no actualizado: estado {availability}")
    snapshot_dir = Path(snapshot_dir)
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    target = snapshot_dir / f"{source_id}.json"
    wrapper = {
        "source_id": source_id,
        "run_id": report["run_id"],
        "captured_at": report.get("captured_at"),
        "source_attribution": report.get("source_attribution", ""),
        "source_license": report.get("source_license", ""),
        "snapshot_kind": "live",
        "quality": report.get("quality"),
        "availability": report.get("availability"),
        "payload": payload,
    }
    encoded = json.dumps(wrapper, ensure_ascii=False, separators=(",", ":"))
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=snapshot_dir, delete=False
    ) as handle:
        handle.write(encoded)
        temp_path = Path(handle.name)
    os.replace(temp_path, target)
    return target
