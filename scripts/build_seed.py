"""Rebuild the bundled seed data from official public sources.

    python scripts/build_seed.py            # tracks + stations + manuals
    python scripts/build_seed.py --manuals  # only the PDFs

Outputs (committed to the repo so the app works offline on first run):
  seed/tracks.geojson    IGN/CNIG IGR-RT high-speed railway links, simplified (CC BY 4.0 scne.es)
  seed/stations.geojson  IGN/CNIG IGR-RT passenger stations          (CC BY 4.0 scne.es)
  seed/manuals/*.pdf     public Spanish railway regulations (BOE, AESF)
"""

from __future__ import annotations

import heapq
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "seed"
IGN = "https://api-features.idee.es/collections"
ATTRIBUTION = "Vías: IGR-RT CNIG/IGN, CC BY 4.0 scne.es. Estaciones: Renfe Data (vía trenes.pro)"
TRENESPRO = "https://trenes.pro"
MANUALS = {
    "rcf_real_decreto_664_2015.pdf": "https://www.boe.es/buscar/pdf/2015/BOE-A-2015-8042-consolidado.pdf",
    "aesf_recomendacion_4_emergencias.pdf": (
        "https://cfv.adif.es/Almacen/AREA1328/PORTAL%20DE%20CONSULTAS.%20CFV/RCF%20NAR%20CC%20html/rcf/"
        "8_docs/fichas%20aesf/2019%20Rec%204%20AESF%20Formacion%20personal%20conduccion%20-%20situaciones%20de%20emergencia.pdf"
    ),
}


def _pages(client: httpx.Client, collection: str, params: dict):
    offset = 0
    while True:
        page = client.get(f"{IGN}/{collection}/items",
                          params={"f": "json", "limit": 5000, "offset": offset, **params}).raise_for_status().json()
        features = page.get("features", [])
        yield from features
        offset += len(features)
        print(f"  {collection}: {offset}/{page.get('numberMatched')}", file=sys.stderr)
        if len(features) < 5000:
            return


def _simplify(points: list, tolerance: float = 0.0004) -> list:
    """Douglas–Peucker in degrees (~40 m): keeps the shape, shrinks the file ~5x."""
    if len(points) < 3:
        return points
    (x1, y1), (x2, y2) = points[0], points[-1]
    dx, dy = x2 - x1, y2 - y1
    norm = (dx * dx + dy * dy) ** 0.5 or 1e-12
    dists = [abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm for x, y in points[1:-1]]
    i = max(range(len(dists)), key=dists.__getitem__)
    if dists[i] <= tolerance:
        return [points[0], points[-1]]
    return _simplify(points[: i + 2], tolerance)[:-1] + _simplify(points[i + 1:], tolerance)


def _extend(chain: list, lines: list, ends: dict, used: list) -> None:
    """Append links to the end of the chain while its end node joins exactly two links."""
    while True:
        node = tuple(chain[-1])
        nxt = [j for j in ends[node] if not used[j]]
        if len(ends[node]) != 2 or not nxt:
            return
        used[nxt[0]] = True
        seg = lines[nxt[0]]
        chain.extend((seg if tuple(seg[0]) == node else seg[::-1])[1:])


def _merge_chains(tracks: list[dict]) -> list[dict]:
    """Stitch links that meet end to end (at nodes shared by exactly two links with the same attributes) into one
    polyline: IGN splits lines at every node, so this turns ~60k tiny features into a few thousand."""
    groups: dict[tuple, list[list]] = defaultdict(list)
    for t in tracks:
        p = t["properties"]
        groups[(p["gauge_mm"], p["tracks"], p["electrified"])].append(t["geometry"]["coordinates"])
    merged = []
    for props, lines in groups.items():
        ends: dict[tuple, list[int]] = defaultdict(list)
        for i, line in enumerate(lines):
            ends[tuple(line[0])].append(i)
            ends[tuple(line[-1])].append(i)
        used = [False] * len(lines)

        for i, line in enumerate(lines):
            if used[i]:
                continue
            used[i] = True
            chain = list(line)
            _extend(chain, lines, ends, used)
            # walk backwards by reversing, extending at the end, and reversing back
            chain.reverse()
            _extend(chain, lines, ends, used)
            chain.reverse()
            merged.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": _simplify(chain)},
                           "properties": dict(zip(("gauge_mm", "tracks", "electrified"), props, strict=True))})
    return merged


PENINSULA = (-9.6, 35.9, 3.5, 43.9)  # lon/lat box: mainland Spain (excludes the Canaries and Balearic trams)
JOIN_M = 60                          # link ends closer than this are treated as connected when matching
MIN_NETWORK_KM = 25                  # drops isolated standard-gauge pieces (FGC, trams, workshops)
HS_PRODUCTS = {2, 3, 25, 28}         # Renfe codProduct: AVE, Avant, AVE TGV, AVLO
EXTRA_HS_STATIONS = {                # AVE/Avant stations often without a train in a given snapshot
    "Toledo", "Ciudad Real", "Puertollano", "Huesca", "Tardienta", "Medina del Campo Alta Velocidad",
    "Antequera Alta Velocidad", "Córdoba - Julio Anguita", "Camp de Tarragona", "Guadalajara - Yebes",
    "Cuenca - Fernando Zobel", "Segovia - Guiomar", "Requena Utiel", "Villena Alta Velocidad", "Elx Alta Velocidad",
    "Zamora", "Sanabria Alta Velocidad", "Ourense", "Burgos Rosa Manzano", "Palencia", "Leon", "Girona",
    "Figueres - Vilafant", "Lleida - Pirineus", "Calatayud", "Granada", "Loja",
}

# High-speed corridors that are always matched, even when no train runs on them at build time.
# Station names as Renfe publishes them; each sequence is map-matched over the IGN network like a live route.
HS_CORRIDORS = [
    ["Leon", "Pola de Lena/La Pola", "Oviedo/Uviéu", "Gijón/Xixón"],                      # Pajares (Iberian gauge)
    ["Ourense", "Santiago de Compostela", "A Coruña"],
    ["Santiago de Compostela", "Pontevedra", "Vigo Urzaiz"],                              # Atlantic axis
    ["Plasencia", "Cáceres", "Mérida", "Badajoz"],                                        # Extremadura
    ["Zaragoza - Delicias", "Tardienta", "Huesca"],
    ["Antequera Alta Velocidad", "Loja", "Granada"],
    ["Villena Alta Velocidad", "Alicante/Alacant"],
    ["Villena Alta Velocidad", "Elx Alta Velocidad", "Orihuela - Miguel Hernández", "Murcia"],
]
EXTRA_HS_STATIONS |= {name for corridor in HS_CORRIDORS for name in corridor}


def _km(a: list, b: list) -> float:
    """Flat-earth approximation on GeoJSON [lon, lat]: accurate to <0.5% at link scale and much faster than
    haversine over ~60k links. The services use services/common/geo.py."""
    return math.hypot((a[0] - b[0]) * 111.32 * math.cos(math.radians(a[1])), (a[1] - b[1]) * 110.57)


def _seg_km(p, a, b) -> float:
    """Distance from point p to segment a-b (lon/lat, local flat projection), in km."""
    k = math.cos(math.radians(p[1])) * 111.32
    ax, ay, bx, by = (a[0] - p[0]) * k, (a[1] - p[1]) * 110.57, (b[0] - p[0]) * k, (b[1] - p[1]) * 110.57
    dx, dy = bx - ax, by - ay
    seg = dx * dx + dy * dy
    f = 0.0 if seg == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / seg))
    return math.hypot(ax + f * dx, ay + f * dy)


def _components(lines: list[list]) -> list[list[int]]:
    """Group polylines into connected networks: they touch if an end of one lies within 2*JOIN_M of any
    segment of another (IGN links often meet with a small gap, and simplification removes the vertex where a
    branch joins the middle of a line)."""
    parent = list(range(len(lines)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    cell = 0.005
    cells: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for i, line in enumerate(lines):
        for k in range(len(line) - 1):
            (x1, y1), (x2, y2) = line[k], line[k + 1]
            for cx in range(int(min(x1, x2) / cell) - 1, int(max(x1, x2) / cell) + 2):
                for cy in range(int(min(y1, y2) / cell) - 1, int(max(y1, y2) / cell) + 2):
                    cells[(cx, cy)].append((i, k))
    for i, line in enumerate(lines):
        for end in (line[0], line[-1]):
            for j, k in cells.get((int(end[0] / cell), int(end[1] / cell)), []):
                if j != i and find(i) != find(j) and _seg_km(end, lines[j][k], lines[j][k + 1]) * 1000 <= 2 * JOIN_M:
                    parent[find(i)] = find(j)
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(lines)):
        groups[find(i)].append(i)
    return list(groups.values())


def _download_links(client: httpx.Client) -> list[dict]:
    """Every IGN railway link on the peninsula (~60k). Half have no gauge recorded, including stretches of
    recent high-speed lines (e.g. Antequera-Granada near Loja), so the gauge alone cannot select the network."""
    w, s_, e, n = PENINSULA
    links = []
    # "fictitious" only marks approximate geometry in INSPIRE, so it is not filtered.
    for f in _pages(client, "railwaylink", {"bbox": f"{w},{s_},{e},{n}"}):
        geom, props = f.get("geometry") or {}, f.get("properties") or {}
        if geom.get("type") != "LineString":
            continue
        coords = [[round(x, 5), round(y, 5)] for x, y, *_ in geom["coordinates"]]
        links.append({"geometry": {"coordinates": coords},
                      "properties": {"gauge_mm": props.get("nominalgauge"), "tracks": None,
                                     "electrified": props.get("electrified")}})
    return links


def _match_routes(links: list[dict], routes: list[list[tuple[float, float]]]) -> set[int]:
    """Map-match Renfe high-speed routes onto IGN links: between consecutive route points (stations and
    timing points, 10-60 km apart) take the shortest path through the IGN network and keep the links it uses.
    This finds high-speed lines built to Iberian gauge (Atlantic axis, Pajares, Extremadura) or with no gauge
    recorded, which the IGN data cannot tell apart from conventional lines by any attribute."""
    nodes: dict[tuple, int] = {}
    adj: dict[int, list[tuple[int, float, int]]] = defaultdict(list)
    cells: dict[tuple[int, int], list[tuple]] = defaultdict(list)

    def node(pt):
        """IGN links do not always share an exact end vertex: ends closer than JOIN_M are one node."""
        cx, cy = int(pt[0] / 0.001), int(pt[1] / 0.001)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for q in cells.get((cx + dx, cy + dy), []):
                    if _km(q, pt) * 1000 <= JOIN_M:
                        return nodes[q]
        key = tuple(pt)
        nodes[key] = len(nodes)
        cells[(cx, cy)].append(key)
        return nodes[key]

    for i, link in enumerate(links):
        c = link["geometry"]["coordinates"]
        a, b = node(c[0]), node(c[-1])
        km = sum(_km(c[k], c[k + 1]) for k in range(len(c) - 1))
        km *= 0.85 if link["properties"]["gauge_mm"] == 1435 else 1.0  # prefer the standard-gauge HSL where both exist
        adj[a].append((b, km, i))
        adj[b].append((a, km, i))
    coords = list(nodes)
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, (x, y) in enumerate(coords):
        grid[(int(x * 20), int(y * 20))].append(i)

    def snap(lat, lon):
        """Up to 8 network points within 2.5 km: a station often has several lines (e.g. metre gauge at
        Oviedo) and the nearest point may not belong to the one the train uses."""
        cands = [j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in grid.get((int(lon * 20) + dx, int(lat * 20) + dy), [])]
        near = sorted((_km(coords[j], [lon, lat]), j) for j in cands)
        return [j for d, j in near[:8] if d <= 2.5]

    def path(sources, targets, limit):
        """Multi-source Dijkstra: shortest path from any source point to any target point."""
        targets = set(targets)
        dist = dict.fromkeys(sources, 0.0)
        prev, heap = {}, [(0.0, u) for u in sources]
        heapq.heapify(heap)
        while heap:
            d, u = heapq.heappop(heap)
            if u in targets:
                end, used = u, []
                while u in prev:
                    u, link = prev[u]
                    used.append(link)
                return used, end
            if d > limit or d > dist.get(u, math.inf):
                continue
            for v, w, link in adj[u]:
                if d + w < dist.get(v, math.inf):
                    dist[v], prev[v] = d + w, (u, link)
                    heapq.heappush(heap, (d + w, v))
        return None

    keep: set[int] = set()
    for route in routes:
        snapped = [(p, n) for p in route if (n := snap(*p))]
        start = None  # where the previous leg ended: the next leg continues from that same track
        for (pa, a), (pb, b) in zip(snapped, snapped[1:], strict=False):
            chord = _km([pa[1], pa[0]], [pb[1], pb[0]])
            sources = [start] if start is not None else a
            if set(sources).isdisjoint(b) and chord <= 120:
                found = path(sources, b, 2.2 * chord + 10)  # mountain lines wind (Pajares, Oviedo)
                if found is None and start is not None:
                    found = path(a, b, 2.2 * chord + 10)
                if found:
                    keep.update(found[0])
                    start = found[1]
                    continue
            start = None
    return keep


def _served_only(tracks: list[dict], stations: list[dict], station_km: float = 2.0) -> list[dict]:
    """Keep only the pieces of network that serve a high-speed station. This drops standard-gauge lines that
    exist in IGN but have no service yet (Y vasca, Murcia-Almería, Sevilla-Osuna) and short matching leftovers
    (station connectors, sidings), while keeping separate lines in service such as Extremadura."""
    lines = [t["geometry"]["coordinates"] for t in tracks]
    points = [s["geometry"]["coordinates"] for s in stations]
    kept, dropped = [], []
    for group in _components(lines):
        km = sum(_km(c[i], c[i + 1]) for j in group for c in [lines[j]] for i in range(len(c) - 1))
        serves = any(_km(p, v) <= station_km for j in group for v in lines[j] for p in points)
        (kept if serves and km >= 10 else dropped).extend((j, km) for j in group)
    print(f"  dropped {len({k for _, k in dropped})} unserved pieces "
          f"({sum({k for _, k in dropped}):.0f} km), kept {sum({k for _, k in kept}):.0f} km", file=sys.stderr)
    return [tracks[j] for j, _ in kept]


def build_network() -> None:
    """High-speed network only: standard-gauge (1435 mm) IGN links, plus the other IGN links that Renfe's
    high-speed services run on (map-matched from the live route snapshot), and Renfe stations."""
    w, s_, e, n = PENINSULA
    with httpx.Client(timeout=httpx.Timeout(300, connect=20)) as client:
        every = _download_links(client)
        standard = [x for x in every if x["properties"]["gauge_mm"] == 1435]
        other = [x for x in every if x["properties"]["gauge_mm"] != 1435]
        fleet = client.get(f"{TRENESPRO}/api/flota").raise_for_status().json().get("trenes", [])
        routes = {str(r.get("idTren")).lstrip("0"): r for r in client.get(f"{TRENESPRO}/api/rutas").raise_for_status()
                  .json().get("trenes", [])}
        hs_routes = [[(p["lat"], p["lon"])
                      for p in (routes.get(str(t.get("codComercial")).lstrip("0")) or {}).get("secuencia", [])
                      if p.get("lat") is not None]
                     for t in fleet if t.get("codProduct") in HS_PRODUCTS]
        raw = client.get(f"{TRENESPRO}/api/estaciones").raise_for_status().json()
        items = raw if isinstance(raw, list) else next(v for v in raw.values() if isinstance(v, list))
        renfe = {str(f["properties"]["CODIGO"]).zfill(5): f["properties"] for f in items if f.get("properties")}
        by_name = {p["NOMBRE"]: (p["LAT"], p["LON"]) for p in renfe.values()}
        for corridor in HS_CORRIDORS:
            missing = [name for name in corridor if name not in by_name]
            if missing:
                print(f"  corridor {corridor[0]} -> {corridor[-1]}: unknown stations {missing}", file=sys.stderr)
            hs_routes.append([by_name[name] for name in corridor if name in by_name])
        everything = standard + other
        matched = _match_routes(everything, hs_routes)
        extra = [everything[i] for i in matched if i >= len(standard)]
        print(f"  {len(hs_routes)} high-speed routes and corridors matched; +{len(extra)} links of other or "
              "unrecorded gauge", file=sys.stderr)
        for link in standard + extra:  # one style for every high-speed line, whatever its gauge
            link["properties"]["gauge_mm"] = None
        # Standard-gauge links include trams, FGC and workshops: keep only networks of MIN_NETWORK_KM or more.
        # Matched links are on high-speed routes by construction, so they are kept as they are.
        chains = [t["geometry"]["coordinates"] for t in _merge_chains(standard)]
        keep = []
        for group in _components(chains):
            km = sum(_km(c[i], c[i + 1]) for j in group for c in [chains[j]] for i in range(len(c) - 1))
            if km >= MIN_NETWORK_KM:
                keep += [chains[j] for j in group]
        keep += [t["geometry"]["coordinates"] for t in _merge_chains(extra)]
        links = standard + extra
        tracks = [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": c}, "properties": {}}
                  for c in keep]
        total = sum(_km(c[i], c[i + 1]) for c in keep for i in range(len(c) - 1))
        print(f"  {len(links)} links -> {len(keep)} lines, {total:.0f} km", file=sys.stderr)

        # Stations = where Renfe high-speed services stop (live route snapshot) + AVE/Avant stations that may have
        # no train running at build time. The Renfe list gives names and coordinates.
        served = {str(e["p"]).zfill(5) for t in fleet if t.get("codProduct") in HS_PRODUCTS
                  for e in (routes.get(str(t.get("codComercial")).lstrip("0")) or {}).get("estaciones", [])}
        served |= {c for c, p in renfe.items() if p.get("NOMBRE") in EXTRA_HS_STATIONS}
        stations = []
        for code in sorted(served):
            p = renfe.get(code)
            in_spain = p and w <= p["LON"] <= e and s_ <= p["LAT"] <= n and not (p["LAT"] > 42.45 and p["LON"] > 1.7)
            if in_spain:  # skip France (Perpignan, Narbonne...); duplicate codes stay so every train is named
                stations.append({"type": "Feature",
                                 "geometry": {"type": "Point", "coordinates": [round(p["LON"], 5), round(p["LAT"], 5)]},
                                 "properties": {"name": p["NOMBRE"], "code": code}})
        print(f"  {len(stations)} high-speed stations ({len(fleet)} trains in snapshot)", file=sys.stderr)
    tracks = _served_only(tracks, stations)
    for name, features in (("tracks", tracks), ("stations", stations)):
        path = SEED / f"{name}.geojson"
        path.write_text(json.dumps({"type": "FeatureCollection", "attribution": ATTRIBUTION, "features": features},
                                   ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"{path.relative_to(ROOT)}: {len(features)} features, {path.stat().st_size // 1024} KB")


def build_manuals() -> None:
    target = SEED / "manuals"
    target.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=180, follow_redirects=True) as client:
        for name, url in MANUALS.items():
            try:
                data = client.get(url).raise_for_status().content
                if not data.startswith(b"%PDF"):
                    raise ValueError("not a PDF")
                (target / name).write_bytes(data)
                print(f"seed/manuals/{name}: {len(data) // 1024} KB")
            except Exception as exc:  # noqa: BLE001 - one failing source must not stop the others
                print(f"SKIPPED {name}: {type(exc).__name__}: {exc}", file=sys.stderr)


if __name__ == "__main__":
    if "--manuals" not in sys.argv:
        build_network()
    build_manuals()
