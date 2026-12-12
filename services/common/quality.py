"""Per-source data quality metrics for normalized feed runs."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any


def _paths(value: Any, prefix: str = "", depth: int = 0) -> set[str]:
    found: set[str] = set()
    if depth >= 4:
        return found
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            found.add(path)
            found.update(_paths(child, path, depth + 1))
    elif isinstance(value, list):
        for child in value[:5]:
            found.update(_paths(child, f"{prefix}[]", depth + 1))
    return found


def _raw_count(payload: Any) -> int:
    if isinstance(payload, list):
        return len(payload)
    if not isinstance(payload, dict):
        return 0
    for key in ("entity", "trains", "incidents", "data"):
        if isinstance(payload.get(key), list):
            return len(payload[key])
    return 0


def analyze_quality(
    source_id: str, payload: Any, batch: list[dict], previous: dict | None = None
) -> dict:
    """Return quality indicators without retaining or returning source payload values."""
    raw_count = getattr(batch, "raw_count", _raw_count(payload))
    shape_valid = getattr(batch, "shape_valid", True)
    rejections = dict(getattr(batch, "rejections", {}))
    excluded = rejections.get("outside_spain_filter", 0)
    accepted_count = len(batch)
    invalid_count = max(0, raw_count - accepted_count - excluded)
    in_scope_count = max(0, raw_count - excluded)
    ids = [row.get("record_id") for row in batch if row.get("record_id")]
    duplicates = len(ids) - len(set(ids))

    required_by_type = {
        "position": ("source_entity_id", "train_id", "lat", "lon"),
        "trip_update": ("source_entity_id", "trip_id"),
        "incident": ("source_entity_id",),
        "schedule": ("source_entity_id", "lat", "lon", "geometry"),
        "infrastructure": ("source_entity_id", "geometry"),
    }
    missing_required: dict[str, int] = {}
    for row in batch:
        for field in required_by_type.get(
            row.get("record_type"), ("source_entity_id",)
        ):
            if row.get(field) is None or row.get(field) == "":
                missing_required[field] = missing_required.get(field, 0) + 1

    missing_observed_at = sum(row.get("observed_at") is None for row in batch)
    observed_times = []
    future_observations = 0
    now = datetime.now(timezone.utc)
    for row in batch:
        value = row.get("observed_at")
        if not value:
            continue
        try:
            timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            age = (now - timestamp.astimezone(timezone.utc)).total_seconds()
            observed_times.append(age)
            future_observations += age < -60
        except (ValueError, TypeError):
            pass

    schema_paths = sorted(_paths(payload))
    fingerprint = hashlib.sha256("\n".join(schema_paths).encode("utf-8")).hexdigest()
    previous_paths = set((previous or {}).get("schema_paths", []))
    current_paths = set(schema_paths)
    schema_drift = (
        None
        if previous is None
        else {
            "added_paths": sorted(current_paths - previous_paths),
            "removed_paths": sorted(previous_paths - current_paths),
        }
    )

    if not shape_valid:
        status = "schema_error"
    elif (
        invalid_count
        or rejections.get("invalid_observed_at")
        or duplicates
        or missing_required
        or future_observations
    ):
        status = "review"
    else:
        status = "ok"

    return {
        "status": status,
        "raw_count": raw_count,
        "normalized_count": accepted_count,
        "rejected_count": invalid_count,
        "filtered_outside_scope": excluded,
        "normalization_rate": (
            round(accepted_count / in_scope_count, 4) if in_scope_count else None
        ),
        "rejection_rate": (
            round(invalid_count / in_scope_count, 4) if in_scope_count else None
        ),
        "rejection_reasons": rejections,
        "missing_required_fields": missing_required,
        "missing_observed_at": missing_observed_at,
        "future_observations_over_60s": future_observations,
        "observed_age_seconds_min": (
            round(min(observed_times), 1) if observed_times else None
        ),
        "observed_age_seconds_max": (
            round(max(observed_times), 1) if observed_times else None
        ),
        "duplicate_record_ids": duplicates,
        "schema_fingerprint": fingerprint,
        "schema_paths": schema_paths,
        "schema_drift": schema_drift,
    }
