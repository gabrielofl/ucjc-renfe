// Entry point: wires the modules together and runs the refresh loop.
//
//   startup.js   loading screen (/api/startup): covers the app until everything is ready
//   map.js       Leaflet map: lines, stations, trains, incidents
//   alerts.js    alerts panel and human decisions
//   chat.js      assistant chat (answer.js renders each answer)
//   monitor.js   monitoring dialog
import { get } from "./api.js";
import { initAlerts, setAlerts } from "./alerts.js";
import { ask, initChat } from "./chat.js";
import { $ } from "./dom.js";
import { loadNetwork, map, setIncidents, setTrains } from "./map.js";
import { initMonitor } from "./monitor.js";
import { startStartup } from "./startup.js";

const REFRESH_MS = 15000;

initChat();
initMonitor();
initAlerts({
  explain: (a) => ask(`Explicar alerta: ${a.title}`, `/api/alerts/${encodeURIComponent(a.id)}/explain`, null),
  changed: refresh,
});

async function refresh() {
  const [st, incidents, alerts, log] = await Promise.all([
    get("/api/state"), get("/api/incidents"), get("/api/alerts"), get("/api/alerts/log")]);
  setTrains(st.trains);
  setIncidents(incidents);
  setAlerts(alerts, log);
  const s = st.summary;
  $("#backend-status").textContent = s.data_source === "live" ? "Datos en vivo" : "Simulación offline";
  $(".connection-dot").classList.add("is-connected");
  const time = s.last_update ? new Date(s.last_update).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }) : "—";
  $("#stats-updated").textContent = `Actualizado ${time}`;
  $("#stat-trains").textContent = s.trains;
  $("#stat-estimated").textContent = s.estimated_trains ?? 0;
  $("#stat-delayed").textContent = s.delayed_15;
  $("#stat-alerts").textContent = s.open_alerts;
}

async function poll() {
  try {
    await refresh();
  } catch {
    $("#backend-status").textContent = "Gateway no disponible";
    $(".connection-dot").classList.remove("is-connected");
  }
  setTimeout(poll, REFRESH_MS);
}

startStartup({
  onDataReady() { loadNetwork(); poll(); },
  onOpen() { setTimeout(() => map.invalidateSize(), 100); },
});
