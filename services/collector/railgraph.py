"""Routing over the seeded high-speed network (seed/tracks.geojson).

Renfe publishes each train's stops, not its path, and Ouigo and Iryo are placed by timetable. To keep them on
the lines the map shows, we route them stop to stop over the same IGN geometry.
"""
from __future__ import annotations

import heapq
import json
import math
from functools import cache

from services.common import config, geo

JOIN_KM = 0.4      # vertices of different lines closer than this are treated as the same junction
STATION_KM = 6.0   # a stop farther than this from every high-speed line is not on the network
BRIDGE_KM = 3.0    # a loose piece of line (a station track, a line cut at a tunnel) this close to another is joined


@cache
def graph() -> tuple[list[tuple[float, float]], dict[int, list[tuple[int, float]]]]:
    """Vertices (lat, lon) and adjacency with km weights. Built once per process (~3,700 km, a few ms)."""
    nodes: list[tuple[float, float]] = []
    index: dict[tuple[float, float], int] = {}
    adj: dict[int, list[tuple[int, float]]] = {}

    def node(p):
        key = (round(p[0], 5), round(p[1], 5))
        if key not in index:
            index[key] = len(nodes)
            nodes.append(key)
            adj[index[key]] = []
        return index[key]

    def link(a, b):
        w = geo.km(nodes[a], nodes[b])
        adj[a].append((b, w))
        adj[b].append((a, w))

    features = json.loads((config.SEED_DIR / "tracks.geojson").read_text(encoding="utf-8"))["features"]
    for f in features:
        g = f["geometry"]
        for line in g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]:
            ids = [node((y, x)) for x, y in line]
            for a, b in zip(ids, ids[1:], strict=False):
                if a != b:
                    link(a, b)
    # Simplification can move a junction vertex a few metres: join near-coincident vertices (grid buckets).
    cell = JOIN_KM / 111
    buckets: dict[tuple[int, int], list[int]] = {}
    for i, (lat, lon) in enumerate(nodes):
        buckets.setdefault((int(lat / cell), int(lon / cell)), []).append(i)
    for (bx, by), members in buckets.items():
        near = [j for dx in (-1, 0, 1) for dy in (-1, 0, 1) for j in buckets.get((bx + dx, by + dy), [])]
        for i in members:
            for j in near:
                if i < j and all(n != j for n, _ in adj[i]) and geo.km(nodes[i], nodes[j]) <= JOIN_KM:
                    link(i, j)
    _bridge(nodes, adj, link)
    return nodes, adj


def _bridge(nodes, adj, link) -> None:
    """The IGN data leaves some pieces unjoined: station tracks next to the line, lines cut where a tunnel
    starts. Join each piece to the nearest other piece within BRIDGE_KM, until the pieces left are farther
    apart than that."""
    while True:
        piece: dict[int, int] = {}
        for start in adj:
            if start in piece:
                continue
            piece[start], stack = start, [start]
            while stack:
                for v, _ in adj[stack.pop()]:
                    if v not in piece:
                        piece[v] = start
                        stack.append(v)
        sizes: dict[int, int] = {}
        for p in piece.values():
            sizes[p] = sizes.get(p, 0) + 1
        members: dict[int, list[int]] = {}
        for i in adj:
            if sizes[piece[i]] < max(sizes.values()):
                members.setdefault(piece[i], []).append(i)
        # From the line ends; a piece without ends (a station loop) from all its points
        ends = {p: [i for i in m if len(adj[i]) <= 1] or m for p, m in members.items()}
        joined = set()
        for p, points in sorted(ends.items(), key=lambda e: sizes[e[0]]):
            if p in joined:
                continue
            km, i, j = min((geo.km(nodes[i], nodes[j]), i, j) for i in points for j in adj if piece[j] != p)
            if km <= BRIDGE_KM:
                link(i, j)
                joined.update((p, piece[j]))
        if not joined:
            return


def nearest(point) -> tuple[int, float]:
    nodes, _ = graph()
    best = min(range(len(nodes)), key=lambda i: geo.km(point, nodes[i]))
    return best, geo.km(point, nodes[best])


def path(a: int, b: int) -> list[int] | None:
    """Dijkstra between two vertices; None if the network does not connect them."""
    _, adj = graph()
    dist, prev, heap = {a: 0.0}, {}, [(0.0, a)]
    while heap:
        d, u = heapq.heappop(heap)
        if u == b:
            out = [b]
            while out[-1] != a:
                out.append(prev[out[-1]])
            return out[::-1]
        if d > dist.get(u, math.inf):
            continue
        for v, w in adj[u]:
            if d + w < dist.get(v, math.inf):
                dist[v], prev[v] = d + w, u
                heapq.heappush(heap, (d + w, v))
    return None


def route_through(stops: list[tuple[float, float]]) -> tuple[list[tuple[float, float]], list[float]] | None:
    """Rail path through the stops in order, and each stop's km along it. None if any leg is off-network."""
    nodes, _ = graph()
    snapped = []
    for p in stops:
        i, off = nearest(p)
        if off > STATION_KM:
            return None
        snapped.append(i)
    points: list[tuple[float, float]] = [nodes[snapped[0]]]
    stop_km, total = [0.0], 0.0
    for a, b in zip(snapped, snapped[1:], strict=False):
        leg = path(a, b) if a != b else [a]
        if leg is None:
            return None
        for u, v in zip(leg, leg[1:], strict=False):
            total += geo.km(nodes[u], nodes[v])
            points.append(nodes[v])
        stop_km.append(total)
    return points, stop_km
