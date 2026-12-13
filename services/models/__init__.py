"""Model download job (pull.py) and the wait other services do while it runs.

The job reports in the `models` row of service_status. rag and agent start at the same time as the job
(so `docker compose up -d` returns at once) and call wait_for_download() before they need a model.
"""

from __future__ import annotations

import time

from services.common import db

STALE_SECONDS = 120  # a "working" row not updated for this long belongs to a job that is no longer running


def download_state() -> str | None:
    """The job's state (working | ready | error), None if it has not reported, "stale" if it stopped reporting."""
    rows = db.query("SELECT state, extract(epoch FROM now() - updated_at) AS age_s FROM service_status WHERE step = 'models'")
    if not rows:
        return None
    if rows[0]["state"] == "working" and rows[0]["age_s"] > STALE_SECONDS:
        return "stale"
    return rows[0]["state"]


def wait_for_download(on_wait, grace_seconds: float = 60, poll_seconds: float = 3) -> str | None:
    """Block while the download job runs; give it `grace_seconds` to report at all. Returns its final state."""
    started = time.monotonic()
    while True:
        state = download_state()
        if state == "working" or (state is None and time.monotonic() - started < grace_seconds):
            on_wait()
            time.sleep(poll_seconds)
            continue
        return state
