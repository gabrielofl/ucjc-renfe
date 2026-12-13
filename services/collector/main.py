"""Collector service: seed the DB, then poll sources → clean → store → detect → alerts.

Run: uvicorn services.collector.main:app --port 8001
"""

from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI

from services.common import config, db
from services.common.text import count
from services.common.web import instrument

from . import detectors, sources
from .seed import load_seed

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("collector")
LAST: dict = {}


def store(result: dict) -> None:
    src, trains = result["source"], result["trains"]
    with db.connect() as c, c.cursor() as cur:
        ids = [t["id"] for t in trains]
        cur.execute("DELETE FROM trains WHERE NOT (id = ANY(%s))", (ids,))
        for t in trains:
            row = {"operator": "Renfe", "estimated": False, "precision_m": None, **t,
                   "route": db.jsonb(t.get("route") or []), "source": src}
            cur.execute(
                """INSERT INTO trains(id,product,origin,destination,next_station,next_lat,next_lon,next_arrival,
                       lat,lon,delay_min,route,source,observed_at,operator,estimated,precision_m)
                   VALUES(%(id)s,%(product)s,%(origin)s,%(destination)s,%(next_station)s,%(next_lat)s,%(next_lon)s,
                       %(next_arrival)s,%(lat)s,%(lon)s,%(delay_min)s,%(route)s,%(source)s,%(observed_at)s,
                       %(operator)s,%(estimated)s,%(precision_m)s)
                   ON CONFLICT(id) DO UPDATE SET product=excluded.product, origin=excluded.origin,
                     destination=excluded.destination, next_station=excluded.next_station,
                     next_lat=excluded.next_lat, next_lon=excluded.next_lon, next_arrival=excluded.next_arrival,
                     lat=excluded.lat, lon=excluded.lon, delay_min=excluded.delay_min, route=excluded.route,
                     source=excluded.source, observed_at=excluded.observed_at, operator=excluded.operator,
                     estimated=excluded.estimated, precision_m=excluded.precision_m""", row)
            if row["estimated"]:  # a timetable guess is not an observation: keep it out of the history
                continue
            cur.execute("INSERT INTO positions VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (t["id"], t["observed_at"], t["lat"], t["lon"], t.get("delay_min")))
        cur.execute("DELETE FROM positions WHERE observed_at < now() - interval '24 hours'")
        cur.execute("UPDATE incidents SET active=false WHERE active")
        for i in result["incidents"]:
            cur.execute(
                """INSERT INTO incidents(id,source,title,detail,line,severity,lat,lon,observed_at,active)
                   VALUES(%(id)s,%(source)s,%(title)s,%(detail)s,%(line)s,%(severity)s,%(lat)s,%(lon)s,%(observed_at)s,true)
                   ON CONFLICT(id) DO UPDATE SET title=excluded.title, detail=excluded.detail, line=excluded.line,
                     severity=excluded.severity, lat=excluded.lat, lon=excluded.lon, active=true""",
                {**i, "source": src})


def sync_alerts(alerts: list[dict]) -> None:
    with db.connect() as c, c.cursor() as cur:
        for a in alerts:
            cur.execute(
                """INSERT INTO alerts(id,rule,criterion,level,title,detail,train_ids,incident_id)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT(id) DO UPDATE SET level=excluded.level, title=excluded.title, detail=excluded.detail,
                     train_ids=excluded.train_ids, updated_at=now(),
                     status=CASE WHEN alerts.status='closed' THEN 'open' ELSE alerts.status END""",
                (a["id"], a["rule"], a["criterion"], a["level"], a["title"], a["detail"],
                 db.jsonb(a["train_ids"]), a.get("incident_id")))
        cur.execute("UPDATE alerts SET status='closed', updated_at=now() WHERE status!='closed' AND NOT (id = ANY(%s))",
                    ([a["id"] for a in alerts],))


def run_once() -> dict:
    started = time.perf_counter()
    result = sources.fetch_all()
    fetch_ms = int((time.perf_counter() - started) * 1000)
    store(result)
    trains = db.trains()
    histories = {r["train_id"]: r["samples"] for r in db.query(
        """SELECT train_id, json_agg(json_build_object('delay_min', delay_min) ORDER BY observed_at) AS samples
           FROM positions WHERE observed_at >= now() - interval '30 minutes' GROUP BY train_id""")}

    def station_km(lat, lon):
        s = db.nearest_station(lat, lon)
        return s["km"] if s else 99.0

    # Alerts only from observed positions: estimated (timetable) trains would create false proximity warnings.
    observed = [t for t in trains if not t["estimated"]]
    alerts = detectors.detect_all(observed, db.incidents(), histories, result["source"], result["errors"], station_km)
    sync_alerts(alerts)
    db.execute("INSERT INTO source_runs(source,ok,records,latency_ms,error) VALUES(%s,%s,%s,%s,%s)",
               (result["source"], bool(result["trains"]), len(result["trains"]) + len(result["incidents"]),
                fetch_ms, "; ".join(result["errors"].values())[:300]))
    LAST.update(source=result["source"], trains=len(trains), incidents=len(result["incidents"]),
                alerts=len(alerts), errors=result["errors"], fetch_ms=fetch_ms)
    log.info("source=%s trains=%d incidents=%d alerts=%d fetch=%dms", result["source"], len(trains),
             len(result["incidents"]), len(alerts), fetch_ms)
    return dict(LAST)


def _loop(stop: threading.Event) -> None:
    db.set_status("data", "Fuentes de datos", "working", "Primera captura en curso")
    while not stop.is_set():
        try:
            r = run_once()
            label = "Datos en vivo" if r["source"] == "live" else "Simulación offline"
            db.set_status("data", "Fuentes de datos", "ready",
                          f"{label}: {count(r['trains'], 'tren', 'trenes')}, "
                          f"{count(r['incidents'], 'incidencia')} y {count(r['alerts'], 'alerta')}")
        except Exception as exc:
            log.exception("collector iteration failed")
            db.set_status("data", "Fuentes de datos", "error", f"{type(exc).__name__}: {exc}")
        stop.wait(config.POLL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.wait_and_init()
    db.set_status("database", "Base de datos", "ready", "PostgreSQL responde")
    db.set_status("seed", "Datos semilla (IGN)", "working", "Cargando estaciones y vías")
    seed = load_seed()
    db.set_status("seed", "Datos semilla (IGN)", "ready", f"{seed['stations']} estaciones y {seed['tracks']} tramos de vía")
    stop = threading.Event()
    threading.Thread(target=_loop, args=(stop,), daemon=True, name="poll").start()
    yield
    stop.set()


app = FastAPI(title="collector", lifespan=lifespan)
instrument(app, "collector", lambda: {"last_run": LAST})


@app.post("/run")
def run_now():
    """Force a collection cycle (demos/tests)."""
    return run_once()
