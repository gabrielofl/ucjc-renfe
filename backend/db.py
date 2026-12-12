"""PostgreSQL storage shared with the collector and AI service."""

import json
import hashlib
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).parent
DATA_DIR = ROOT / "data"
SEED = DATA_DIR / "sample.json"
DEFAULT_DATABASE_URL = "postgresql://rail:change-me@127.0.0.1:5432/rail"


def connect():
    return psycopg.connect(
        os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL), row_factory=dict_row
    )


def init():
    """Apply the shared schema idempotently and seed the local academic fallback."""
    schema = (ROOT.parent / "services" / "db" / "init.sql").read_text(encoding="utf-8")
    with connect() as connection, connection.cursor() as cursor:
        for statement in schema.split(";"):
            if statement.strip():
                cursor.execute(statement)
        cursor.execute("SELECT 1 FROM trains LIMIT 1")
        if cursor.fetchone() is None:
            now = datetime.now(timezone.utc)
            for train in json.loads(SEED.read_text(encoding="utf-8")):
                cursor.execute(
                    """INSERT INTO trains
                       (id,source,captured,lat,lon,delay,product,origin,destination,next_stop,status,raw)
                       VALUES(%s,'sample',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)
                       ON CONFLICT(id) DO NOTHING""",
                    (
                        train["id"],
                        now,
                        train["lat"],
                        train["lon"],
                        train["delay"],
                        train["product"],
                        train["origin"],
                        train["destination"],
                        train.get("next_stop", ""),
                        train.get("status", "En circulación"),
                        json.dumps(train, ensure_ascii=False),
                    ),
                )


def rows(sql, args=()):
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute(sql, args)
        return [
            {
                key: value.isoformat() if hasattr(value, "isoformat") else value
                for key, value in dict(row).items()
            }
            for row in cursor.fetchall()
        ]


def safe_query(question, intent):
    """Run only a query selected by the validated intent allowlist."""
    q = question.casefold()
    if intent == "incidents":
        sql = "SELECT id,source,captured,title,detail FROM incidents ORDER BY captured DESC LIMIT 50"
        args = ()
    elif intent == "delayed_trains":
        sql = "SELECT id,source,captured,delay,product,origin,destination,next_stop,lat,lon FROM trains WHERE delay >= %s ORDER BY delay DESC LIMIT 100"
        args = (15,)
    elif intent == "high_speed":
        sql = "SELECT id,source,captured,delay,product,origin,destination,next_stop,lat,lon FROM trains WHERE lower(product) LIKE %s ORDER BY captured DESC LIMIT 100"
        args = ("%ave%",)
    elif intent in ("trains", "network_alerts"):
        sql = "SELECT id,source,captured,delay,product,origin,destination,next_stop,lat,lon FROM trains ORDER BY captured DESC LIMIT 100"
        args = ()
    else:
        raise ValueError("La intención no pertenece a la lista permitida")
    return intent, rows(sql, args)


def trains():
    return rows("SELECT * FROM trains ORDER BY captured DESC")


def save_ave_positions(items):
    if not items:
        return
    with connect() as connection, connection.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO ave_positions
               (train_id,observed_at,lat,lon,delay_minutes,origin,destination,next_station)
               VALUES(%(train_id)s,%(observed_at)s,%(lat)s,%(lon)s,%(delay_minutes)s,
                 %(origin)s,%(destination)s,%(next_station)s)
               ON CONFLICT(train_id,observed_at) DO NOTHING""",
            items,
        )
        cursor.execute("DELETE FROM ave_positions WHERE observed_at < now() - interval '30 days'")


def ave_position_history(train_ids=None, minutes=10):
    if train_ids:
        return rows(
            """SELECT train_id,observed_at,lat,lon FROM ave_positions
               WHERE observed_at >= now() - (%s * interval '1 minute')
                 AND train_id=ANY(%s) ORDER BY train_id,observed_at""",
            (max(1, min(int(minutes), 43200)), list(train_ids)),
        )
    return rows(
        """SELECT train_id,observed_at,lat,lon FROM ave_positions
           WHERE observed_at >= now() - (%s * interval '1 minute')
           ORDER BY train_id,observed_at LIMIT 100000""",
        (max(1, min(int(minutes), 43200)),),
    )


def save_ave_routes(items):
    if not items:
        return
    prepared = []
    for item in items:
        route = item.get("route") or {}
        sequence = route.get("sequence") or []
        if len(sequence) < 2:
            continue
        signature = hashlib.sha256(
            json.dumps(sequence, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        prepared.append({
            "signature": signature,
            "train_id": str(item.get("train_id") or ""),
            "route": json.dumps(route, ensure_ascii=False),
        })
    if not prepared:
        return
    with connect() as connection, connection.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO ave_routes(route_signature,train_id,route_json,updated_at)
               VALUES(%(signature)s,%(train_id)s,%(route)s::jsonb,now())
               ON CONFLICT(route_signature) DO UPDATE SET
                 train_id=excluded.train_id,route_json=excluded.route_json,updated_at=now()""",
            prepared,
        )


def ave_routes(limit=2000):
    routes = rows(
        """SELECT route_signature,train_id,route_json,updated_at
           FROM ave_routes ORDER BY updated_at DESC LIMIT %s""",
        (max(1, min(int(limit), 5000)),),
    )
    return [
        {"id": route["train_id"], "signature": route["route_signature"], **route["route_json"]}
        for route in routes if isinstance(route.get("route_json"), dict)
    ]


def latest_ave_positions():
    return rows(
        """SELECT DISTINCT ON (train_id) train_id AS id,observed_at AS captured_at,
                  lat,lon,delay_minutes AS delay,origin,destination,next_station
           FROM ave_positions WHERE observed_at >= now() - interval '15 minutes'
           ORDER BY train_id,observed_at DESC"""
    )


def ave_incident_candidates(limit=200):
    return rows(
        """SELECT id,source,captured,title,detail,lat,lon,raw
           FROM incidents WHERE source='trenalia_incidents'
             AND lower(coalesce(raw->'attributes'->>'source','')) LIKE '%adif%'
           ORDER BY captured DESC LIMIT %s""",
        (max(1, min(int(limit), 500)),),
    )


def incidents():
    return rows("SELECT * FROM incidents ORDER BY captured DESC LIMIT 100")


def source_runs():
    return rows("""SELECT DISTINCT ON (source_id) source_id,status,completed_at,
                        quality_json,availability_json,error
                 FROM source_runs ORDER BY source_id,completed_at DESC NULLS LAST""")


def log(source, count, status="ok"):
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO sync_log(source,captured,count,status) VALUES(%s,%s,%s,%s)",
            (source, datetime.now(timezone.utc), count, status),
        )


def save_trains(source, items, captured):
    with connect() as connection, connection.cursor() as cursor:
        if items:
            cursor.execute("DELETE FROM trains WHERE source='sample'")
        cursor.execute("DELETE FROM trains WHERE source=%s", (source,))
        cursor.executemany(
            """INSERT INTO trains
               (id,source,captured,lat,lon,delay,product,origin,destination,next_stop,status,raw)
               VALUES(%(id)s,%(source)s,%(captured)s,%(lat)s,%(lon)s,%(delay)s,%(product)s,%(origin)s,
                 %(destination)s,%(next_stop)s,%(status)s,%(raw)s::jsonb)""",
            [
                {
                    **item,
                    "source": source,
                    "captured": captured,
                    "delay": item.get("delay"),
                    "product": item.get("product", ""),
                    "origin": item.get("origin", ""),
                    "destination": item.get("destination", ""),
                    "next_stop": item.get("next_stop", ""),
                    "status": item.get("status", ""),
                    "raw": json.dumps(item, ensure_ascii=False),
                }
                for item in items
            ],
        )
    log(source, len(items))


def save_incidents(source, items, captured):
    # Some feeds publish the same alert under multiple updates in one response.
    # Keep the last representation for each primary key before sending rows to
    # PostgreSQL (a single INSERT cannot upsert the same key twice).
    unique_items = {item["id"]: item for item in items}
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("DELETE FROM incidents WHERE source=%s", (source,))
        cursor.executemany(
            """INSERT INTO incidents(id,source,captured,title,detail,lat,lon,raw)
               VALUES(%(id)s,%(source)s,%(captured)s,%(title)s,%(detail)s,%(lat)s,%(lon)s,%(raw)s::jsonb)
               ON CONFLICT(id) DO UPDATE SET source=excluded.source,captured=excluded.captured,
                 title=excluded.title,detail=excluded.detail,lat=excluded.lat,lon=excluded.lon,raw=excluded.raw""",
            [
                {
                    **item,
                    "source": source,
                    "captured": captured,
                    "title": item.get("title", "Incidencia"),
                    "detail": item.get("detail", ""),
                    "lat": item.get("lat"),
                    "lon": item.get("lon"),
                    "raw": json.dumps(item, ensure_ascii=False),
                }
                for item in unique_items.values()
            ],
        )
    log(source, len(unique_items))


def save_route_stations(route_id, schedule):
    rows_to_save = [
        (
            route_id,
            variant_no,
            sequence,
            station["stop_id"],
            station["name"],
            station["lat"],
            station["lon"],
        )
        for variant_no, variant in enumerate(schedule.get("station_variants", []))
        for sequence, station in enumerate(variant)
    ]
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("DELETE FROM route_stations WHERE route_id=%s", (route_id,))
        cursor.executemany(
            """INSERT INTO route_stations
               (route_id,variant_no,stop_sequence,stop_id,name,lat,lon)
               VALUES(%s,%s,%s,%s,%s,%s,%s)""",
            rows_to_save,
        )


def route_stations(route_id):
    result = rows(
        """SELECT variant_no,stop_sequence,stop_id,name,lat,lon
           FROM route_stations WHERE route_id=%s
           ORDER BY variant_no,stop_sequence""",
        (route_id,),
    )
    grouped, unique = {}, {}
    for row in result:
        variant_no = row.pop("variant_no")
        row.pop("stop_sequence")
        grouped.setdefault(variant_no, []).append(row)
        unique[row["stop_id"]] = row
    return {"stations": list(unique.values()), "station_variants": list(grouped.values())}


def save_dataset(source, payload, captured):
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO datasets(source,captured,payload) VALUES(%s,%s,%s::jsonb)",
            (source, captured, json.dumps(payload, ensure_ascii=False)),
        )
    log(source, len(payload) if isinstance(payload, list) else 1)


def save_etl_source(records, report):
    from common.store import persist_postgres_source

    with connect() as connection:
        return persist_postgres_source(connection, records, report)


def history():
    return rows(
        "SELECT source,captured,count,status FROM sync_log ORDER BY id DESC LIMIT 30"
    )


def overview():
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM trains")
        train_count = cursor.fetchone()["count"]
        cursor.execute("SELECT count(*) FROM incidents")
        incident_count = cursor.fetchone()["count"]
        cursor.execute("SELECT count(*) FROM datasets")
        snapshot_count = cursor.fetchone()["count"]
        cursor.execute("SELECT max(captured) FROM sync_log WHERE source!='__request__'")
        latest = cursor.fetchone()["max"]
        cursor.execute("SELECT count(*) FROM sync_log WHERE source='__request__'")
        requests = cursor.fetchone()["count"]
        cursor.execute("SELECT count(*) FROM sync_log WHERE status='error'")
        errors = cursor.fetchone()["count"]
    return {
        "trains": train_count,
        "incidents": incident_count,
        "snapshots": snapshot_count,
        "latest": latest.isoformat() if hasattr(latest, "isoformat") else latest,
        "requests": requests,
        "errors": errors,
    }


def inventory():
    result = {}
    for table in ("trains", "incidents", "datasets"):
        result[table] = rows(
            f"SELECT source,count(*) AS records,max(captured) AS latest FROM {table} GROUP BY source ORDER BY source"
        )
    return result


def add_review(alert_id, train_ids, action, note, report, created):
    review_id = str(uuid.uuid4())
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO reviews(id,created,alert_id,train_ids,action,note,report)
               VALUES(%s,%s,%s,%s::jsonb,%s,%s,%s)""",
            (review_id, created, alert_id, json.dumps(train_ids), action, note, report),
        )
    return review_id


def reviews():
    return rows("SELECT * FROM reviews ORDER BY created DESC LIMIT 100")


def add_messages(review_id, train_ids, report, created):
    with connect() as connection, connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO messages(id,review_id,train_id,report,status,response,created) VALUES(%s,%s,%s,%s,%s,%s,%s)",
            [
                (
                    str(uuid.uuid4()),
                    review_id,
                    train_id,
                    f"INFORME PARA CABINA {train_id}\n{report}",
                    "pending_evaluation",
                    "",
                    created,
                )
                for train_id in train_ids
            ],
        )


def messages():
    return rows("SELECT * FROM messages ORDER BY created DESC LIMIT 100")


def respond_message(message_id, decision):
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(
            "UPDATE messages SET status=%s,response=%s WHERE id=%s AND status=%s",
            (decision, decision, message_id, "pending_evaluation"),
        )
        return cursor.rowcount > 0


def save_ai_finding(alert):
    """Persist a narrowly shaped review finding; never an operational order."""
    if alert.get("type") != "proximity" or alert.get("level") not in {
        "yellow", "orange", "red"
    }:
        raise ValueError("Hallazgo no permitido")
    trains = alert.get("trains", [])
    evidence = [
        {
            "train_id": str(t.get("id", ""))[:80],
            "source": str(t.get("source", ""))[:80],
            "captured": str(t.get("captured", ""))[:80],
        }
        for t in trains[:2]
    ]
    summary = str(alert.get("message", ""))[:500]
    finding_id = str(uuid.uuid5(uuid.NAMESPACE_URL, alert["id"]))
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO ai_findings
               (id,created,alert_id,category,level,summary,evidence)
               VALUES(%s,%s,%s,'proximity_review',%s,%s,%s::jsonb)
               ON CONFLICT(id) DO NOTHING""",
            (
                finding_id,
                datetime.now(timezone.utc),
                str(alert["id"])[:120],
                alert["level"],
                summary,
                json.dumps(evidence, ensure_ascii=False),
            ),
        )
    return finding_id


def approve_notification(finding_id, payload):
    """Record an explicitly human-approved local demo; has no outbound hook."""
    if not isinstance(payload, dict) or set(payload) != {"summary", "recipients"}:
        raise ValueError("El borrador tiene un formato no permitido")
    summary = str(payload["summary"])[:500]
    recipients = payload["recipients"]
    if not isinstance(recipients, list) or not 1 <= len(recipients) <= 10:
        raise ValueError("Selecciona entre 1 y 10 destinatarios de demostración")
    allowed_recipients = {
        "Centro de control",
        "Operador ferroviario",
        "Operador de infraestructura",
    }
    if any(item not in allowed_recipients for item in recipients):
        raise ValueError("Destinatario de demostración no permitido")
    recipients = [str(x)[:80] for x in recipients]
    outbox_id = str(uuid.uuid4())
    with connect() as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT id FROM ai_findings WHERE id=%s",
            (finding_id,),
        )
        if cursor.fetchone() is None:
            raise ValueError("El hallazgo ya no existe")
        cursor.execute(
            """INSERT INTO notification_outbox
               (id,finding_id,created,approved_by,payload,status)
               VALUES(%s,%s,%s,'control_center_user',%s::jsonb,'local_demo_only')""",
            (
                outbox_id,
                finding_id,
                datetime.now(timezone.utc),
                json.dumps({"summary": summary, "recipients": recipients}, ensure_ascii=False),
            ),
        )
    return outbox_id
