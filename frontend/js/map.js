// The Leaflet map: basemap, high-speed lines, stations, trains (with popups and route) and incidents.
import { get } from "./api.js";
import { $, esc } from "./dom.js";

export const map = L.map("map", {
  zoomControl: true, attributionControl: true, minZoom: 4.5, maxZoom: 14, zoomSnap: 0.5, zoomDelta: 0.5,
  wheelDebounceTime: 50, wheelPxPerZoomLevel: 110, zoomAnimation: false, fadeAnimation: false,
  markerZoomAnimation: false, preferCanvas: true,
}).setView([39.8, -3.7], 5.5);
for (const [pane, z] of [["basemap", 350], ["tracks", 420], ["routeLines", 600], ["stations", 620], ["trainMarkers", 650]]) {
  map.createPane(pane);
  map.getPane(pane).style.zIndex = z;
}
map.attributionControl.addAttribution(
  '<a href="https://www.naturalearthdata.com/">Natural Earth</a> | Vías: IGR-RT CNIG/IGN, CC BY 4.0 | Estaciones: Renfe Data | Trenes: <a href="https://data.renfe.com/">Renfe Data</a>, CC BY 4.0 | Incidencias y Ouigo/Iryo: <a href="https://trenalia.org/">Trenalia</a>, CC BY 4.0',
);
map.zoomControl.setPosition("bottomright");
map.fitBounds([[35.7, -9.5], [44.0, 3.5]], { padding: [12, 12], maxZoom: 7 });

const color = (d) => (d == null ? "#69727a" : d >= 30 ? "#c33d3d" : d >= 15 ? "#d98922" : "#147d91");

// ------------------------------------------------------- static layers (loaded once)
fetch("data/spain.geojson").then((r) => r.json()).then((data) => L.geoJSON(data, {
  pane: "basemap", interactive: false, style: { color: "#d8dcda", weight: .65, fillColor: "#fbfaf7", fillOpacity: 1 },
}).addTo(map));

// High-speed lines (IGN, 1435 mm): white casing + grey line, ~170 polylines.
const trackRenderer = L.canvas({ pane: "tracks", padding: 0.5 });
export function loadNetwork() {
  get("/api/tracks").then(({ lines }) => {
    L.polyline(lines, { pane: "tracks", renderer: trackRenderer, color: "#ffffff", weight: 4.5, opacity: .95, interactive: false }).addTo(map);
    L.polyline(lines, { pane: "tracks", renderer: trackRenderer, color: "#9aa7a6", weight: 2, opacity: 1, interactive: false }).addTo(map);
  });
  get("/api/stations").then((rows) => {
    for (const s of rows) {
      L.circleMarker([s.lat, s.lon], { pane: "stations", radius: 3.8, color: "#172330", weight: 1.4, fillColor: "#fff", fillOpacity: 1 })
        .bindTooltip(esc(s.name), { direction: "top", className: "station-label" }).addTo(stationLayer);
    }
  });
}
const stationLayer = L.layerGroup().addTo(map);

// ------------------------------------------------------------------------ trains
const routeRenderer = L.canvas({ pane: "routeLines", padding: 0.5 });
const routeLayer = L.layerGroup().addTo(map);
const trainLayer = L.layerGroup().addTo(map);
const incidentLayer = L.layerGroup().addTo(map);
const markers = new Map();
let trains = [];
let selectedTrainId = null;
map.on("click", () => { if (selectedTrainId) { selectedTrainId = null; drawRoute(false); } });

function bearing(lat1, lon1, lat2, lon2) {
  const r = (v) => v * Math.PI / 180;
  const y = Math.sin(r(lon2 - lon1)) * Math.cos(r(lat2));
  const x = Math.cos(r(lat1)) * Math.sin(r(lat2)) - Math.sin(r(lat1)) * Math.cos(r(lat2)) * Math.cos(r(lon2 - lon1));
  return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
}
function heading(t) {
  if (t.next_lat != null && t.next_lon != null) return bearing(t.lat, t.lon, t.next_lat, t.next_lon);
  const r = t.route || [];
  return r.length > 1 ? bearing(...r[0], ...r[r.length - 1]) : 0;
}
function formatArrival(v) {
  const m = String(v || "").match(/(?:^|T|\s)(\d{2}:\d{2})/);
  return m ? m[1] : "";
}

function popupEstimated(t) {
  const km = t.precision_m ? Math.round(t.precision_m / 1000) : null;
  return `<div class="train-popup estimated">
    <div class="train-popup-head"><span>${esc([...new Set([t.operator, t.product].filter(Boolean).map((x) => x.toUpperCase()))].join(" "))}</span><strong>${esc(t.id)}</strong></div>
    <div class="train-popup-route"><span class="popup-label">Trayecto</span><div>${esc(t.origin)} <b>→</b> ${esc(t.destination)}</div></div>
    <div class="train-popup-facts">
      <div><span class="popup-label">Demora</span><strong class="neutral">No publicada</strong></div>
      <div><span class="popup-label">Posición</span><strong>Estimada por horario</strong><small>${km ? `±${km} km` : "precisión sin dato"}</small></div>
      <div class="train-popup-next"><span class="popup-label">Próxima parada (horario)</span><strong>${esc(t.next_station || "Sin dato")}</strong><small>${formatArrival(t.next_arrival) ? `Llegada programada a las ${formatArrival(t.next_arrival)}` : "Hora sin publicar"}</small></div>
    </div>
    <div class="train-popup-foot">Sin datos reales del operador: no genera alertas. Fuente: Trenalia (CC BY 4.0).</div>
  </div>`;
}
function popup(t) {
  if (t.estimated) return popupEstimated(t);
  const d = t.delay_min;
  return `<div class="train-popup">
    <div class="train-popup-head"><span>${esc((t.operator || "Renfe").toUpperCase())} ${esc((t.product || "").toUpperCase())}</span><strong>${esc(t.id)}</strong></div>
    <div class="train-popup-route"><span class="popup-label">Trayecto</span><div>${esc(t.origin)} <b>→</b> ${esc(t.destination)}</div></div>
    <div class="train-popup-facts">
      <div><span class="popup-label">Demora</span><strong class="${d == null ? "neutral" : d >= 30 ? "late" : d >= 15 ? "warning" : "on-time"}">${d == null ? "Sin dato" : d > 0 ? `+${d} min` : "A tiempo"}</strong></div>
      <div><span class="popup-label">Fuente</span><strong>${t.source === "live" ? "Datos en vivo" : "Simulación offline"}</strong><small>${esc(new Date(t.observed_at).toLocaleTimeString("es-ES"))}</small></div>
      <div class="train-popup-next"><span class="popup-label">Próxima parada</span><strong>${esc(t.next_station || "Sin dato")}</strong><small>${formatArrival(t.next_arrival) ? `Llegada estimada a las ${formatArrival(t.next_arrival)}` : "Hora sin publicar"}</small></div>
    </div>
    <div class="train-popup-foot">Pulsa el tren para resaltar su recorrido publicado.</div>
  </div>`;
}

function trainIcon(t) {
  return L.divIcon({
    className: "train-direction-icon", iconSize: [20, 22], iconAnchor: [10, 11],
    html: t.estimated
      ? `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" fill="#fff" fill-opacity=".85" stroke="#6b7280" stroke-width="2.4" stroke-dasharray="3 2.4"/></svg>`
      : `<svg viewBox="0 0 24 26" aria-hidden="true" style="transform:rotate(${heading(t)}deg)"><path d="M12 1 22 24 12 18 2 24Z" fill="${color(t.delay_min)}" stroke="#fff" stroke-width="2" stroke-linejoin="round"/></svg>`,
  });
}

/** Replace the trains on the map, moving existing markers instead of recreating them. */
export function setTrains(list) {
  trains = list;
  const seen = new Set();
  for (const t of trains) {
    seen.add(t.id);
    let m = markers.get(t.id);
    if (!m) {
      m = L.marker([t.lat, t.lon], { pane: "trainMarkers", icon: trainIcon(t), title: `${t.id}: ${t.origin} → ${t.destination}`, zIndexOffset: 1000 })
        .bindPopup("", { className: "train-popup-container", maxWidth: 320, minWidth: 240 })
        .on("click", () => { selectedTrainId = t.id; drawRoute(true); })
        .addTo(trainLayer);
      markers.set(t.id, m);
    } else {
      m.setLatLng([t.lat, t.lon]).setIcon(trainIcon(t));
    }
    m.setPopupContent(popup(t));
  }
  for (const [id, m] of markers) if (!seen.has(id)) { trainLayer.removeLayer(m); markers.delete(id); }
  drawRoute(false);
}

// The selected train's published route, highlighted over the network.
function drawRoute(fit) {
  routeLayer.clearLayers();
  const selected = trains.find((t) => t.id === selectedTrainId);
  const note = $(".legend-note");
  note.hidden = !selected;
  if (!selected) return;
  note.textContent = `${selected.id}: ${selected.origin} → ${selected.destination}`;
  if ((selected.route || []).length < 2) return;
  const style = { pane: "routeLines", renderer: routeRenderer, opacity: .96, interactive: false, lineCap: "round", lineJoin: "round" };
  L.polyline(selected.route, { ...style, color: "#fff", weight: 6.3, opacity: .94 }).addTo(routeLayer);
  L.polyline(selected.route, { ...style, color: "#0b4d73", weight: 4 }).addTo(routeLayer);
  if (fit) map.fitBounds(L.latLngBounds(selected.route).pad(.1), { padding: [42, 42], maxZoom: 8 });
}

/** Zoom to some trains (an alert's) and open the first popup. */
export function focusTrains(ids) {
  const pts = ids.map((id) => markers.get(id)).filter(Boolean);
  if (!pts.length) return;
  map.fitBounds(L.featureGroup(pts).getBounds().pad(.8), { maxZoom: 10 });
  pts[0].openPopup();
}

// --------------------------------------------------------------------- incidents
export function setIncidents(rows) {
  incidentLayer.clearLayers();
  for (const i of rows.filter((x) => x.lat != null && (x.severity ?? 1) >= 1)) {
    L.marker([i.lat, i.lon], { pane: "trainMarkers", icon: L.divIcon({ className: "incident-marker", html: "!", iconSize: [16, 16] }) })
      .bindPopup(`<div class="train-popup"><div class="train-popup-head"><span>INCIDENCIA DE GRAVEDAD ${i.severity ?? "?"}</span><strong>${esc(i.line || "")}</strong></div>
        <div class="train-popup-route"><div>${esc(i.title)}</div></div><div class="train-popup-foot">${esc((i.detail || "").slice(0, 320))}</div></div>`,
        { className: "train-popup-container", maxWidth: 320 })
      .addTo(incidentLayer);
  }
}
