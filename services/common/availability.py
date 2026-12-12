"""Per-source availability and freshness status for fetch/run reports."""

from __future__ import annotations

from datetime import datetime, timezone

from .source_catalog import SOURCE_BY_ID


def _age_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return (
            datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)
        ).total_seconds()
    except (ValueError, TypeError):
        return None


def assess_availability(
    source_id: str,
    *,
    fetch: dict | None = None,
    error: str = "",
    error_metadata: dict | None = None,
    captured_at: str | None = None,
    records: list[dict] | None = None,
    quality: dict | None = None,
) -> dict:
    source = SOURCE_BY_ID[source_id]
    metadata = fetch or error_metadata or {}
    if error:
        status = "unavailable"
    elif quality and quality.get("status") == "schema_error":
        status = "schema_changed"
    elif quality and quality.get("raw_count", 0) == 0:
        status = "empty"
    elif (
        quality
        and quality.get("normalized_count", 0) == 0
        and quality.get("raw_count", 0) > 0
    ):
        status = "invalid_data"
    else:
        status = "available"

    observed = [
        record.get("observed_at")
        for record in (records or [])
        if record.get("observed_at")
    ]
    last_observed_at = max(observed) if observed else None
    age = (
        _age_seconds(last_observed_at)
        if last_observed_at
        else _age_seconds(captured_at)
    )
    stale_after = source.get("stale_after_seconds")
    if (
        status == "available"
        and age is not None
        and stale_after is not None
        and age > stale_after
    ):
        status = "stale"
    elif status == "available" and age is None:
        status = "freshness_unknown"
    elif status == "available" and quality and quality.get("status") == "review":
        status = "available_with_quality_issues"

    return {
        "status": status,
        "http_status": metadata.get("http_status"),
        "latency_ms": metadata.get("latency_ms"),
        "attempts": metadata.get("attempts"),
        "retry_after_seconds": metadata.get("retry_after_seconds"),
        "last_observed_at": last_observed_at,
        "age_seconds": round(age, 1) if age is not None else None,
        "stale_after_seconds": stale_after,
        "error": error,
    }
