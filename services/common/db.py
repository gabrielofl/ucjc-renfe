"""PostgreSQL access shared by the services. Plain SQL, no ORM."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import config

SCHEMA = Path(__file__).with_name("schema.sql")
SCHEMA_LOCK = 7_310_001  # any constant: the advisory lock id used while applying the schema


def connect() -> psycopg.Connection:
    if not config.DATABASE_URL:
        raise RuntimeError("DATABASE_URL no está definida: copia .env.example a .env (o usa docker compose)")
    return psycopg.connect(config.DATABASE_URL, row_factory=dict_row, autocommit=True)


def wait_and_init(retries: int = 30) -> None:
    """Wait for Postgres (it may start after the service) and apply the schema.

    Every service calls this at startup. On an empty database they would race on CREATE TABLE IF NOT EXISTS
    (it is not safe concurrently), so an advisory lock lets one service at a time apply the schema."""
    for attempt in range(retries):
        try:
            with connect() as c:
                c.execute("SELECT pg_advisory_lock(%s)", (SCHEMA_LOCK,))
                try:
                    c.execute(SCHEMA.read_text(encoding="utf-8"))
                finally:
                    c.execute("SELECT pg_advisory_unlock(%s)", (SCHEMA_LOCK,))
            return
        except psycopg.OperationalError:
            if attempt == retries - 1:
                raise
            time.sleep(1)


def _clean(row: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


def query(sql: str, args: tuple | dict = ()) -> list[dict]:
    with connect() as c:
        return [_clean(r) for r in c.execute(sql, args).fetchall()]


def execute(sql: str, args: tuple | dict = ()) -> int:
    with connect() as c:
        return c.execute(sql, args).rowcount


def jsonb(value: Any) -> Jsonb:
    return Jsonb(value)


# ------------------------------------------------------------- service status
def set_status(step: str, label: str, state: str, detail: str = "", progress: float | None = None) -> None:
    """state: pending | working | ready | skipped | error. progress: 0..1 when the step can measure it."""
    execute(
        """INSERT INTO service_status(step,label,state,detail,progress,updated_at) VALUES(%s,%s,%s,%s,%s,now())
           ON CONFLICT(step) DO UPDATE SET label=excluded.label, state=excluded.state,
             detail=excluded.detail, progress=excluded.progress, updated_at=now()""",
        (step, label, state, detail[:300], progress),
    )


# --------------------------------------------------------------------- reads
def trains(min_delay: int | None = None) -> list[dict]:
    if min_delay is None:
        return query("SELECT * FROM trains ORDER BY delay_min DESC NULLS LAST, id")
    return query("SELECT * FROM trains WHERE delay_min >= %s ORDER BY delay_min DESC", (min_delay,))


def train(train_id: str) -> dict | None:
    rows = query("SELECT * FROM trains WHERE id=%s", (train_id,))
    return rows[0] if rows else None


def history(train_id: str, minutes: int = 30) -> list[dict]:
    return query(
        """SELECT observed_at, lat, lon, delay_min FROM positions
           WHERE train_id=%s AND observed_at >= now() - make_interval(mins => %s) ORDER BY observed_at""",
        (train_id, minutes),
    )


def positions_since(minutes: int = 30) -> list[dict]:
    """Every stored GPS position of the last N minutes (input of the risk analysis)."""
    return query("""SELECT train_id, observed_at, lat, lon, delay_min FROM positions
                    WHERE observed_at >= now() - make_interval(mins => %s) ORDER BY train_id, observed_at""", (minutes,))


def incidents() -> list[dict]:
    return query("SELECT * FROM incidents WHERE active ORDER BY severity DESC NULLS LAST, observed_at DESC")


_LEVEL = "CASE level WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END"


def alerts(include_closed: bool = False) -> list[dict]:
    where = "" if include_closed else "WHERE status != 'closed'"
    return query(f"SELECT * FROM alerts {where} ORDER BY {_LEVEL}, updated_at DESC")


def alert(alert_id: str) -> dict | None:
    rows = query("SELECT * FROM alerts WHERE id=%s", (alert_id,))
    return rows[0] if rows else None


def nearest_station(lat: float, lon: float) -> dict | None:
    rows = query(
        """SELECT name, code, lat, lon,
                  111.0 * sqrt(power(lat-%s,2) + power((lon-%s)*cos(radians(%s)),2)) AS km
           FROM stations ORDER BY km LIMIT 1""",
        (lat, lon, lat),
    )
    return rows[0] if rows else None


def network_summary() -> dict:
    row = query(
        """SELECT count(*) FILTER (WHERE NOT estimated) AS trains,
                  count(*) FILTER (WHERE estimated) AS estimated_trains,
                  count(delay_min) AS with_delay,
                  round(avg(delay_min)::numeric, 1)::float AS avg_delay_min, max(delay_min) AS max_delay_min,
                  count(*) FILTER (WHERE delay_min >= 15) AS delayed_15,
                  round(100.0 * count(*) FILTER (WHERE delay_min < 5) / nullif(count(delay_min),0), 1)::float
                    AS punctuality_pct,
                  max(source) AS data_source
           FROM trains"""
    )[0]
    row["active_incidents"] = query("SELECT count(*) AS n FROM incidents WHERE active")[0]["n"]
    row["open_alerts"] = query("SELECT count(*) AS n FROM alerts WHERE status='open'")[0]["n"]
    last = query("SELECT ts FROM source_runs ORDER BY id DESC LIMIT 1")
    row["last_update"] = last[0]["ts"] if last else None
    return row


def log_chat(question: str, mode: str, refused: bool, steps: list[dict], latency_ms: int,
             prompt_tokens: int = 0, completion_tokens: int = 0) -> None:
    execute(
        """INSERT INTO chat_log(question,mode,refused,steps,latency_ms,prompt_tokens,completion_tokens)
           VALUES(%s,%s,%s,%s,%s,%s,%s)""",
        (question[:500], mode, refused, Jsonb(steps), latency_ms, prompt_tokens, completion_tokens),
    )


