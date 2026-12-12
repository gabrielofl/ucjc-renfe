const map = L.map("map", {
  attributionControl: false,
  minZoom: 5,
  maxZoom: 12,
  maxBounds: [
    [35.8, -7.3],
    [43.9, 0.2],
  ],
  maxBoundsViscosity: 1,
}).setView([39.3, -4.7], 6);
L.control.zoom({ position: "bottomright" }).addTo(map);
L.control
  .attribution({ prefix: false })
  .addTo(map)
  .addAttribution('<a href="https://www.ign.es/">IGR-RT CNIG/IGN</a> · CC BY 4.0');
let route = "MAD-SEV",
  scenarioId = "SYN-001",
  lastData = [],
  fallbackSchedule;
const infra = L.layerGroup().addTo(map),
  stopsLayer = L.layerGroup().addTo(map),
  trains = L.layerGroup().addTo(map);
fetch("data/madrid_sevilla_context.geojson")
  .then((r) => r.json())
  .then((g) =>
    L.geoJSON(
      {
        type: "FeatureCollection",
        features: g.features.filter((f) => f.properties.kind === "rail"),
      },
      { style: { color: "#98a8a1", weight: 1.5, opacity: 0.75 } },
    ).addTo(infra),
  );
const fallbackReady = fetch("data/madrid_sevilla_stations.json")
  .then((r) => r.json())
  .then((d) => (fallbackSchedule = d))
  .catch(() => null);
async function call(path, body) {
  const r = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const d = await r.json();
  if (!r.ok) throw Error(d.error || r.statusText);
  return d;
}
function showStops(schedule = {}) {
  stopsLayer.clearLayers();
  const stations = schedule.stations || [];
  L.geoJSON(
    {
      type: "FeatureCollection",
      features: stations.map((s) => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: [s.lon, s.lat] },
        properties: s,
      })),
    },
    {
      pointToLayer: (f, ll) =>
        L.circleMarker(ll, {
          radius: 6,
          color: "#fff",
          weight: 2,
          fillColor: "#145b4a",
          fillOpacity: 1,
        }),
      onEachFeature: (f, l) =>
        l.bindPopup(`${f.properties.name}<br>GTFS stop_id ${f.properties.stop_id}`),
    },
  ).addTo(stopsLayer);
  document.querySelector("#stations").innerHTML =
    "<b>Paradas de itinerario:</b>" +
    (schedule.station_variants || [])
      .map((v) => `<small>• ${v.map((s) => s.name).join(" → ")}</small>`)
      .join("");
}
async function load() {
  const d = await call(`/api/route/${route}`);
  lastData = d.trains || [];
  trains.clearLayers();
  if (route === "MAD-SEV") {
    if (!map.hasLayer(infra)) map.addLayer(infra);
    if (!map.hasLayer(stopsLayer)) map.addLayer(stopsLayer);
    if (!d.stations?.stations?.length) await fallbackReady;
    showStops(d.stations?.stations?.length ? d.stations : fallbackSchedule);
  } else {
    map.removeLayer(infra);
    map.removeLayer(stopsLayer);
    document.querySelector("#stations").textContent =
      "Ruta de laboratorio ficticia; no tiene paradas geográficas.";
  }
  for (const t of lastData)
    if (Number.isFinite(+t.lat) && Number.isFinite(+t.lon))
      L.circleMarker([t.lat, t.lon], {
        radius: 7,
        color: "#fff",
        weight: 2,
        fillColor: route.startsWith("SIM") ? "#e6a51a" : "#167d65",
        fillOpacity: 1,
      })
        .bindPopup(`${t.train_id || t.id}<br>${t.status || ""}<br>${d.source}`)
        .addTo(trains);
  document.querySelector("#count").textContent = `${lastData.length} tren(es)`;
  document.querySelector("#status").textContent = route.startsWith("SIM")
    ? `${d.source} · ${lastData.length} trenes simulados sin coordenadas reales`
    : `${d.source} · ${lastData.length} posiciones actuales`;
}
document.querySelector("#real").onclick = async () => {
  route = "MAD-SEV";
  await load();
};
document.querySelector("#simulate").onclick = async () => {
  const d = await call("/api/simulate", {});
  route = d.route_id;
  scenarioId = d.scenario_id;
  await load();
  document.querySelector("#status").textContent =
    "SIMULACIÓN · SIM-A 250 km/h + SIM-B 245 km/h · separación 1,2 km · ruta ficticia sin coordenadas · no operacional";
};
document.querySelector("#analyze").onclick = async () => {
  const o = document.querySelector("#result");
  o.textContent = "Analizando…";
  try {
    o.textContent = JSON.stringify(
      await call("/api/analyze", { route_id: route, scenario_id: scenarioId }),
      null,
      2,
    );
  } catch (e) {
    o.textContent = e.message;
  }
};
load().catch(
  (e) =>
    (document.querySelector("#status").textContent =
      `Sin datos del servicio: ${e.message}`),
);
setInterval(() => {
  if (route === "MAD-SEV") load().catch(() => {});
}, 15000);
