import json, os
import psycopg
from psycopg.rows import dict_row


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def save_etl_source(records, report):
    from common.store import persist_postgres_source

    with connect() as db:
        return persist_postgres_source(db, records, report)


def save_latest(rows):
    if not rows:
        return 0
    sql = """INSERT INTO train_latest(route_id,train_id,trip_id,lat,lon,status,stop_id,observed_at,source)
    VALUES(%(route_id)s,%(train_id)s,%(trip_id)s,%(lat)s,%(lon)s,%(status)s,%(stop_id)s,%(observed_at)s,%(source)s)
    ON CONFLICT(route_id,train_id) DO UPDATE SET trip_id=excluded.trip_id,lat=excluded.lat,lon=excluded.lon,status=excluded.status,stop_id=excluded.stop_id,observed_at=excluded.observed_at,source=excluded.source"""
    with connect() as db, db.cursor() as cur:
        cur.executemany(sql, rows)
        cur.execute(
            "DELETE FROM train_latest WHERE observed_at < now() - interval '7 days'"
        )
    return len(rows)


def latest(route_id):
    with connect() as db, db.cursor() as cur:
        cur.execute(
            "SELECT route_id,train_id,trip_id,lat,lon,status,stop_id,observed_at,source FROM train_latest WHERE route_id=%s AND observed_at > now() - interval '2 minutes' ORDER BY observed_at DESC LIMIT 100",
            (route_id,),
        )
        return [dict(r) for r in cur.fetchall()]


def save_route_stations(route_id, schedule):
    rows = []
    for variant_no, variant in enumerate(schedule.get("station_variants", [])):
        for sequence, station in enumerate(variant):
            rows.append(
                (
                    route_id,
                    variant_no,
                    sequence,
                    station["stop_id"],
                    station["name"],
                    station["lat"],
                    station["lon"],
                )
            )
    with connect() as db, db.cursor() as cur:
        cur.execute("DELETE FROM route_stations WHERE route_id=%s", (route_id,))
        cur.executemany(
            "INSERT INTO route_stations(route_id,variant_no,stop_sequence,stop_id,name,lat,lon) VALUES(%s,%s,%s,%s,%s,%s,%s)",
            rows,
        )


def route_stations(route_id):
    with connect() as db, db.cursor() as cur:
        cur.execute(
            "SELECT variant_no,stop_sequence,stop_id,name,lat,lon FROM route_stations WHERE route_id=%s ORDER BY variant_no,stop_sequence",
            (route_id,),
        )
        grouped = {}
        unique = {}
        for r in cur.fetchall():
            d = dict(r)
            variant = d.pop("variant_no")
            d.pop("stop_sequence")
            grouped.setdefault(variant, []).append(d)
            unique[d["stop_id"]] = d
        return {
            "stations": list(unique.values()),
            "station_variants": list(grouped.values()),
        }


def save_scenario(scenario_id, payload):
    with connect() as db, db.cursor() as cur:
        cur.execute(
            "INSERT INTO synthetic_scenarios(scenario_id,route_id,payload) VALUES(%s,%s,%s) ON CONFLICT(scenario_id) DO UPDATE SET payload=excluded.payload,created_at=now()",
            (scenario_id, payload["route_id"], json.dumps(payload)),
        )


def scenario(scenario_id):
    with connect() as db, db.cursor() as cur:
        cur.execute(
            "SELECT payload FROM synthetic_scenarios WHERE scenario_id=%s",
            (scenario_id,),
        )
        row = cur.fetchone()
        return dict(row["payload"]) if row else None
