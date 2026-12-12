import { get, post } from "./api.js";

const map = L.map("map", {
  zoomControl: true,
  attributionControl: true,
  minZoom: 4.5,
  maxZoom: 13,
  zoomSnap: 0.5,
  zoomDelta: 0.5,
  wheelDebounceTime: 50,
  wheelPxPerZoomLevel: 110,
  zoomAnimation: false,
  fadeAnimation: false,
  markerZoomAnimation: false,
  preferCanvas: true,
  dragging: true,
  scrollWheelZoom: true,
  doubleClickZoom: true,
  worldCopyJump: false,
}).setView([39.8, -3.7], 5.5);
map.createPane("basemap");
map.getPane("basemap").style.zIndex = 350;
map.createPane("routeLines");
map.getPane("routeLines").style.zIndex = 600;
map.createPane("trainMarkers");
map.getPane("trainMarkers").style.zIndex = 650;
map.attributionControl.addAttribution(
  '<a href="https://www.naturalearthdata.com/">Natural Earth</a> · Recorridos AVE: <a href="https://trenes.pro/">Renfe Data vía trenes.pro</a>',
);
map.zoomControl.setPosition("bottomright");
fetch("data/iberia.geojson")
  .then((response) => {
    if (!response.ok) throw new Error("No se pudo cargar el contorno de España");
    return response.json();
  })
  .then((data) => L.geoJSON(data, {
    pane: "basemap",
    style: (feature) => feature.properties.country === "Portugal"
      ? { color: "#b8bfbe", weight: .8, fillColor: "#eeefeb", fillOpacity: 1 }
      : { color: "#d8dcda", weight: .65, fillColor: "#fbfaf7", fillOpacity: 1 },
    interactive: false,
  }).addTo(map))
  .catch(() => { document.querySelector(".legend-note").textContent = "No se pudo cargar el mapa base."; });
const routeLayer = L.layerGroup().addTo(map);
// Leaflet's shared Canvas renderer ignores an individual path's `pane`.
// Give the AVE lines their own canvas so they stay above the map polygons.
const routeRenderer = L.canvas({ pane: "routeLines", padding: 0.5 });
const trains = L.layerGroup().addTo(map);
let selectedTrainId = null;
let lastFeedState = null;
let routeCatalog = [];
map.fitBounds([[35.7, -9.5], [44.0, 3.5]], { padding: [12, 12], maxZoom: 7 });
const color = (d) => (d == null ? "#69727a" : d >= 30 ? "#c33d3d" : d >= 15 ? "#d98922" : "#147d91");
function esc(s = "") {
  return String(s).replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
}
function hasCoordinates(point) {
  if (point?.lat == null || point?.lon == null || point.lat === "" || point.lon === "")
    return false;
  const lat = Number(point.lat);
  const lon = Number(point.lon);
  return Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;
}
async function refresh() {
  const state = await get("/api/trenes-pro");
  lastFeedState = state;
  trains.clearLayers();
  for (const t of state.trains || []) {
    if (!hasCoordinates(t)) continue;
    const parsedDelay = t.delay == null || t.delay === "" ? NaN : Number(t.delay);
    const delay = Number.isFinite(parsedDelay) ? parsedDelay : null;
    const origin = t.origin_name || "Origen sin nombre";
    const destination = t.destination_name || "Destino sin nombre";
    const nextStop = t.next_station_name || "Estación sin nombre";
    const nextArrival = formatArrival(t.next_arrival);
    const speed = t.speed_kmh != null && Number.isFinite(Number(t.speed_kmh))
      ? Number(t.speed_kmh)
      : null;
    const speedDetail = t.speed_window_seconds
      ? `Calculada en ${Math.round(Number(t.speed_window_seconds) / 60)} min`
      : "Esperando otra posición";
    const track = t.nearest_track;
    const snapToTrack = track && Number(track.distance_km) <= .2
      && Number.isFinite(Number(track.lat)) && Number.isFinite(Number(track.lon));
    const markerLat = snapToTrack ? Number(track.lat) : Number(t.lat);
    const markerLon = snapToTrack ? Number(track.lon) : Number(t.lon);
    const proximity = track?.distance_km == null
      ? "Posición Renfe · vía más próxima sin datos"
      : snapToTrack
        ? `Posición Renfe · ajustada ${Math.round(Number(track.distance_km) * 1000)} m a la vía`
        : `Posición Renfe · ${formatDistance(track.distance_km)} de la vía más próxima`;
    const heading = trainHeading(t);
    const icon = L.divIcon({
      className: "train-direction-icon",
      iconSize: [20, 22],
      iconAnchor: [10, 11],
      html: `<svg viewBox="0 0 24 26" aria-hidden="true" style="transform:rotate(${heading}deg)"><path d="M12 1 22 24 12 18 2 24Z" fill="${color(delay)}" stroke="#fff" stroke-width="2" stroke-linejoin="round"/></svg>`,
    });
    const popup = `<div class="train-popup">
      <div class="train-popup-head"><span>RENFE · AVE</span><strong>${esc(t.id)}</strong></div>
      <div class="train-popup-route"><span class="popup-label">Trayecto</span><div>${esc(origin)} <b>→</b> ${esc(destination)}</div></div>
      <div class="train-popup-facts">
        <div><span class="popup-label">Demora</span><strong class="${delay == null ? "neutral" : delay >= 30 ? "late" : delay >= 15 ? "warning" : "on-time"}">${delay == null ? "Sin dato" : delay > 0 ? `+${delay} min` : "A tiempo"}</strong></div>
        <div><span class="popup-label">Velocidad estimada</span><strong>${speed == null ? "Calculando" : `${speed.toLocaleString("es-ES")} km/h`}</strong><small>${esc(speedDetail)}</small></div>
        <div class="train-popup-next"><span class="popup-label">Próxima parada</span><strong>${esc(nextStop)}</strong><small>${nextArrival ? `Llegada estimada · ${esc(nextArrival)}` : "Hora sin publicar"}</small></div>
      </div>
      <div class="train-popup-foot">${esc(proximity)}</div>
    </div>`;
    const marker = L.marker([markerLat, markerLon], {
      pane: "trainMarkers",
      icon,
      keyboard: true,
      title: `AVE ${t.id} · ${origin} → ${destination}`,
      zIndexOffset: 1000,
    }).bindPopup(popup, { className: "train-popup-container", maxWidth: 320, minWidth: 240 })
      .on("click", () => selectTrain(t));
    marker.addTo(trains);
  }
  const selected = (state.trains || []).find((train) => train.id === selectedTrainId);
  if (state.routes?.length) routeCatalog = state.routes;
  else if (!routeCatalog.length && state.trains?.length) routeCatalog = state.trains;
  if (selected) {
    const changed = selected.id !== selectedTrainId;
    selectedTrainId = selected.id;
    drawRoutes(routeCatalog, selected, false);
    if (changed) updateRouteNote(selected);
  } else {
    drawRoutes(routeCatalog, null, false);
    document.querySelector(".legend-note").textContent = routeCatalog.length
      ? "Recorridos AVE publicados, guardados y visibles aunque no haya trenes activos."
      : "Aún no hay recorridos AVE guardados; aparecerán al recibir posiciones con ruta publicada.";
  }
  document.querySelector("#backend-status").textContent = "Backend conectado";
  document.querySelector(".connection-dot").classList.add("is-connected");
  const updated = state.updated_at ? new Date(state.updated_at) : null;
  const updatedText = updated && !Number.isNaN(updated.valueOf())
    ? ` · actualizado ${updated.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}`
    : "";
  document.querySelector("#stats-details").innerHTML =
    `<b>${(state.trains || []).length}</b> trenes AVE con recorrido${state.stale ? " · datos en caché" : ""}${updatedText}`;
  document.querySelector(".scope-note span").textContent = state.stale
    ? "Posiciones y recorridos Renfe AVE publicados por trenes.pro. Se muestran los últimos datos disponibles en caché."
    : "Posiciones Renfe AVE vinculadas por número comercial a su recorrido real publicado.";
}

function formatArrival(value) {
  if (!value) return "";
  const parsed = new Date(value);
  if (!Number.isNaN(parsed.valueOf())) {
    return parsed.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
  }
  const match = String(value).match(/(?:T|\s)(\d{2}:\d{2})/);
  return match?.[1] || String(value);
}

function formatDistance(value) {
  const km = Number(value);
  return km < 1 ? `${Math.round(km * 1000)} m` : `${km.toFixed(1)} km`;
}

function updateRouteDetailLevel() {
  const selected = lastFeedState?.trains?.find((train) => train.id === selectedTrainId) || null;
  if (!lastFeedState) return;
  drawRoutes(routeCatalog, selected, false);
}
map.on("zoomend moveend", updateRouteDetailLevel);

function routeCoordinates(train) {
  return (train.route?.sequence || train.sequence)
    ?.map((point) => [Number(point.lat), Number(point.lon)])
    .filter(([lat, lon]) => Number.isFinite(lat) && Number.isFinite(lon));
}

function bearingBetween(fromLat, fromLon, toLat, toLon) {
  const radians = (value) => value * Math.PI / 180;
  const phi1 = radians(fromLat);
  const phi2 = radians(toLat);
  const deltaLambda = radians(toLon - fromLon);
  const y = Math.sin(deltaLambda) * Math.cos(phi2);
  const x = Math.cos(phi1) * Math.sin(phi2)
    - Math.sin(phi1) * Math.cos(phi2) * Math.cos(deltaLambda);
  return (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
}

function trainHeading(train) {
  if (train.next_station_lat != null && train.next_station_lon != null
      && Number.isFinite(Number(train.next_station_lat))
      && Number.isFinite(Number(train.next_station_lon))) {
    return bearingBetween(train.lat, train.lon, Number(train.next_station_lat), Number(train.next_station_lon));
  }
  const coords = routeCoordinates(train);
  if (!coords || coords.length < 2) return 0;
  const lat = Number(train.lat);
  const lon = Number(train.lon);
  const scale = Math.cos(lat * Math.PI / 180);
  let nearest = null;
  for (let i = 0; i < coords.length - 1; i += 1) {
    const [aLat, aLon] = coords[i];
    const [bLat, bLon] = coords[i + 1];
    const ax = (aLon - lon) * scale;
    const ay = aLat - lat;
    const bx = (bLon - lon) * scale;
    const by = bLat - lat;
    const dx = bx - ax;
    const dy = by - ay;
    const t = Math.max(0, Math.min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy || 1)));
    const distance = (ax + t * dx) ** 2 + (ay + t * dy) ** 2;
    if (!nearest || distance < nearest.distance) {
      nearest = { distance, from: [aLat, aLon], to: [bLat, bLon] };
    }
  }
  return nearest ? bearingBetween(...nearest.from, ...nearest.to) : 0;
}

function drawRoutes(allTrains, selected, fit = false) {
  routeLayer.clearLayers();
  for (const route of allTrains || []) {
    if (selected && String(route.id) === String(selected.id)) continue;
    const coords = routeCoordinates(route);
    if (!coords || coords.length < 2) continue;
    L.polyline(coords, {
      pane: "routeLines", color: "#ffffff", weight: 5, opacity: .94,
      renderer: routeRenderer, lineCap: "round", lineJoin: "round", interactive: false,
    }).addTo(routeLayer);
    L.polyline(coords, {
      pane: "routeLines", color: "#315f78", weight: 2.7, opacity: .96,
      renderer: routeRenderer, lineCap: "round", lineJoin: "round", interactive: false,
    }).addTo(routeLayer);
  }
  if (!selected) return;
  const coords = routeCoordinates(selected);
  if (!coords || coords.length < 2) return;
  L.polyline(coords, {
    pane: "routeLines", color: "#ffffff", weight: 7, opacity: .98,
    renderer: routeRenderer, lineCap: "round", lineJoin: "round", interactive: false,
  }).addTo(routeLayer);
  L.polyline(coords, {
    pane: "routeLines", color: "#0b4d73", weight: 4, opacity: 1,
    renderer: routeRenderer, lineCap: "round", lineJoin: "round", interactive: false,
  }).addTo(routeLayer);
  if (fit) map.fitBounds(L.latLngBounds(coords).pad(.1), { padding: [42, 42], maxZoom: 7 });
}

function updateRouteNote(train) {
  const origin = train.origin_name || train.origin || "Origen";
  const destination = train.destination_name || train.destination || "Destino";
  const stops = train.route?.stops?.length || 0;
  document.querySelector(".legend-note").textContent =
    `Ruta AVE ${train.id}: ${origin} → ${destination}${stops ? ` · ${stops} paradas` : ""}. Las demás rutas guardadas siguen visibles.`;
}

function selectTrain(train) {
  selectedTrainId = train.id;
  if (!routeCatalog.length && train.route?.sequence?.length) routeCatalog = [train];
  drawRoutes(routeCatalog, train, true);
  updateRouteNote(train);
}

async function pollRouteCatalog() {
  let nextPollMs = 5 * 60 * 1000;
  try {
    const result = await get("/api/ave-routes");
    if (result.routes?.length || !routeCatalog.length) routeCatalog = result.routes || [];
    const selected = lastFeedState?.trains?.find((train) => train.id === selectedTrainId) || null;
    drawRoutes(routeCatalog, selected, false);
    if (!selected) {
      document.querySelector(".legend-note").textContent = routeCatalog.length
        ? `Rutas AVE publicadas guardadas (${routeCatalog.length}); visibles aunque no haya trenes activos.`
        : "El servidor aún no ha recibido geometrías de rutas AVE; reintentando…";
    }
  } catch {
    // Keep the last successful catalogue visible and retry quickly after a cold start.
    nextPollMs = 20 * 1000;
    if (!routeCatalog.length) {
      document.querySelector(".legend-note").textContent =
        "No se pudo cargar el catálogo de rutas AVE; reintentando…";
    }
  }
  window.setTimeout(pollRouteCatalog, nextPollMs);
}
pollRouteCatalog();

const actionCards = document.querySelector("#chat-actions");
let requestPending = false;
const chat = new window.quikchat(
  "#assistant-chat",
  async (instance, message) => {
    const question = String(message || "").trim();
    if (!question || requestPending) return;
    requestPending = true;
    instance.historyGet().map((entry) => entry.msgid).forEach((id) => instance.messageRemove(id));
    instance.historyClear();
    instance.messageAddNew(question, "Centro de control", "right", "user");
    const composer = document.querySelector("#assistant-chat .quikchat-input-textbox");
    if (composer) composer.value = "";
    actionCards.replaceChildren();
    instance.inputAreaSetEnabled(false);
    instance.inputAreaSetButtonText("Validando…");
    const typing = instance.messageAddTypingIndicator("Asistente");
    try {
      const result = await post("/api/agent", { q: question });
      const sourceNames = (result.citations || []).map((citation) => citation.source);
      const sources = sourceNames.length
        ? `\n\n*Fuentes: ${sourceNames.join(", ")}*`
        : "";
      instance.messageReplaceContent(typing, result.answer + sources);
      renderFindingCards(result.findings || [], instance);
    } catch (error) {
      instance.messageReplaceContent(
        typing,
        `No pude completar la consulta: ${error.message}. No se ejecutó ninguna acción.`,
      );
    } finally {
      instance.inputAreaSetEnabled(true);
      instance.inputAreaSetButtonText("Enviar");
      requestPending = false;
    }
  },
  {
    theme: "quikchat-theme-modern",
    titleArea: { title: "Asistente de red", align: "left", show: false },
    sanitize: true,
  },
);
chat.inputAreaSetButtonText("Enviar");
const chatComposer = document.querySelector("#assistant-chat .quikchat-input-textbox");
chatComposer.placeholder = "Escribe una consulta sobre la red…";
chatComposer.maxLength = 500;
chat.messageAddNew(
  "El asistente consulta los datos y prepara hallazgos. El centro de control decide qué comunicar.",
  "Asistente",
  "left",
  "assistant",
);

function renderFindingCards(findings, instance) {
  findings.filter((finding) => finding.requires_hitl).forEach((finding) => {
    const card = document.createElement("article");
    card.className = "chat-finding-card";
    card.innerHTML = `
      <h3>◇ Riesgo potencial · requiere HITL</h3>
      <p>${esc(finding.summary)}<br><b>Trenes:</b> ${finding.trains.map(esc).join(" · ")}<br><b>Estado:</b> borrador; pendiente de revisión humana.</p>
      <div class="recipient-list">
        <label><input type="checkbox" value="Centro de control"> Centro de control</label>
        <label><input type="checkbox" value="Operador ferroviario"> Operador ferroviario</label>
        <label><input type="checkbox" value="Operador de infraestructura"> Operador de infraestructura</label>
      </div>
      <button type="button" class="approve-draft" ${finding.id ? "" : "disabled"}>Aprobar borrador</button>
      <p class="local-only">La IA no emite avisos. La aprobación solo registra esta decisión en la bandeja local; no se transmite a destinatarios.</p>`;
    const button = card.querySelector(".approve-draft");
    button.addEventListener("click", async () => {
      const recipients = [...card.querySelectorAll("input:checked")].map((item) => item.value);
      if (!recipients.length) {
        card.querySelector(".local-only").textContent = "Selecciona al menos un destinatario para registrar la aprobación local.";
        return;
      }
      button.disabled = true;
      button.textContent = "Registrando…";
      try {
        const approval = await post("/api/notifications/approve", {
          finding_id: finding.id,
          payload: {
            summary: `${finding.summary} Trenes: ${finding.trains.join(", ")}`,
            recipients,
          },
        });
        button.textContent = "Decisión humana registrada";
        card.querySelectorAll("input").forEach((input) => (input.disabled = true));
        card.querySelector(".local-only").textContent = approval.message;
        instance.messageAddNew(
          "He registrado la aprobación humana en la bandeja local de demostración. No se envió ninguna notificación.",
          "Registro HITL",
          "left",
          "system",
        );
      } catch (error) {
        button.disabled = false;
        button.textContent = "Aprobar borrador";
        card.querySelector(".local-only").textContent = error.message;
      }
    });
    actionCards.append(card);
  });
}
function showBackendUnavailable(error) {
  const feedUnavailable = error?.message?.includes("HTTP 503");
  document.querySelector("#backend-status").textContent = feedUnavailable
    ? "Feed Renfe no disponible"
    : "Backend no iniciado";
  document.querySelector(".connection-dot").classList.toggle("is-connected", feedUnavailable);
  document.querySelector("#stats-details").textContent = feedUnavailable
    ? "El servicio de trenes.pro no respondió; se reintentará automáticamente."
    : "Esperando al backend local…";
}
const startupScreen = document.querySelector("#startup-screen");
const startupSteps = document.querySelector("#startup-steps");
const startupSummary = document.querySelector("#startup-summary");
function renderStartup(status) {
  startupSummary.textContent = status.summary || "Preparando los servicios del centro…";
  startupSteps.replaceChildren(...(status.steps || []).map((step) => {
    const item = document.createElement("li");
    item.className = "startup-step";
    item.dataset.state = step.state;
    const icon = step.state === "ready" || step.state === "skipped" ? "✓" : step.state === "error" ? "!" : "·";
    const state = ({ ready: "Listo", skipped: "Omitido", error: "Error", working: "En curso", pending: "En espera" })[step.state] || step.state;
    item.innerHTML = `<span class="startup-step-icon">${icon}</span><span>${esc(step.label)}<small style="display:block;margin-top:3px;color:#89948d;font-size:10px">${esc(step.detail || "")}</small></span><span class="startup-step-state">${state}</span>`;
    return item;
  }));
  if (status.ready) {
    startupScreen.hidden = true;
    window.setTimeout(() => map.invalidateSize(), 100);
  }
}
async function pollStartup() {
  try {
    const response = await fetch("/api/startup", { cache: "no-store" });
    if (!response.ok) throw new Error("API aún no responde");
    renderStartup(await response.json());
  } catch {
    startupSummary.textContent = "Esperando a que arranque la API…";
    startupSteps.replaceChildren();
    const item = document.createElement("li");
    item.className = "startup-step";
    item.dataset.state = "working";
    item.innerHTML = '<span class="startup-step-icon">·</span><span>API del centro<small style="display:block;margin-top:3px;color:#89948d;font-size:10px">Esperando PostgreSQL y el backend</small></span><span class="startup-step-state">En curso</span>';
    startupSteps.append(item);
  }
  if (!startupScreen.hidden) window.setTimeout(pollStartup, 1000);
}
pollStartup();
let backendRetryMs = 15000;
async function pollBackend() {
  try {
    await refresh();
    backendRetryMs = 15000;
  } catch (error) {
    showBackendUnavailable(error);
    backendRetryMs = Math.min(backendRetryMs * 2, 120000);
  }
  window.setTimeout(pollBackend, backendRetryMs);
}
pollBackend();
new EventSource("/__reload").onmessage = () => location.reload();
