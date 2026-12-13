// Alerts panel: "Abiertas" / "Revisadas" tabs and the human decision on each alert.
//
// Flow: the collector opens an alert → the gateway attaches a recommended action → the operator presses one
// of the three buttons → POST /api/alerts/{id}/action records it → the alert moves from "Abiertas" to "Revisadas".
// The same decision buttons appear under chat answers about an alert (decisionCard).
import { post } from "./api.js";
import { $, esc } from "./dom.js";
import { focusTrains } from "./map.js";

const ACTIONS = { centro_mando: "Enviar a centro de mando", operador: "Enviar al operador", revisada: "Marcar revisada" };
const DONE = { centro_mando: "Enviada al centro de mando", operador: "Enviada al operador", revisada: "Revisada" };
const LEVEL = { critical: "red", warning: "orange", info: "info" };

let alerts = [], alertLog = [], tab = "open";
let hooks = { explain: () => {}, changed: async () => {} };

/** explain(alert): ask the assistant about it. changed(): reload data after a decision. */
export function initAlerts({ explain, changed }) {
  hooks = { explain, changed };
  $(".alert-tabs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-tab]");
    if (b) { tab = b.dataset.tab; render(); }
  });
  $("#alerts").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const a = alerts.find((x) => x.id === btn.closest(".alert").dataset.id);
    focusTrains(a.train_ids);
    if (btn.dataset.act === "explain") hooks.explain(a);
  });
  // Decision buttons work the same in an alert card and in a chat answer.
  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-send]");
    if (!btn) return;
    const box = btn.closest(".decision");
    const a = alerts.find((x) => x.id === box.dataset.alert);
    if (!a || a.status !== "open") { box.outerHTML = '<p class="decided">Esta alerta ya no está abierta.</p>'; return; }
    const entry = await send(a, btn.dataset.send);
    // Cards re-render on refresh; a chat answer keeps a record of the decision in place of its buttons.
    if (entry && box.isConnected) box.outerHTML = `<p class="decided">✓ ${esc(DONE[entry.action])}${entry.recipient ? ` (${esc(entry.recipient)})` : ""}</p>`;
  });
}

export function setAlerts(list, log) {
  alerts = list;
  alertLog = log;
  render();
}

async function send(alert, action) {
  const note = prompt(`${ACTIONS[action]}: «${alert.title}»\nNota para el registro (opcional). El envío es simulado: queda registrado y no sale del sistema.`, "");
  if (note === null) return null;  // cancelled
  const entry = await post(`/api/alerts/${encodeURIComponent(alert.id)}/action`, { action, note });
  await hooks.changed();
  return entry;
}

// The three decision buttons, recommended one first and highlighted.
function actionButtons(alertId, recommended) {
  const order = [recommended, ...Object.keys(ACTIONS).filter((k) => k !== recommended)];
  return `<div class="decision" data-alert="${esc(alertId)}">${order.map((k) =>
    `<button type="button" data-send="${k}" class="${k === recommended ? "recommended" : "secondary"}">${ACTIONS[k]}</button>`).join("")}</div>`;
}

function alertCard(a) {
  const rec = a.recomendacion;
  return `<article class="alert ${LEVEL[a.level] || "info"}" data-id="${esc(a.id)}">
    <div class="alert-head"><strong>${esc(a.title)}</strong><span class="alert-crit">${esc(a.criterion)}</span></div>
    <p>${esc(a.detail)}</p>
    <div class="alert-actions">
      <button type="button" class="link" data-act="explain">Explicar y prevenir</button>
      ${a.train_ids.length ? '<button type="button" class="link" data-act="map">Ver en mapa</button>' : ""}
    </div>
    ${actionButtons(a.id, rec.accion)}
    <p class="rec">Recomendado: ${esc(rec.motivo)}</p>
  </article>`;
}

function logEntry(e) {
  const at = new Date(e.created_at).toLocaleString("es-ES", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" });
  return `<article class="log-entry ${esc(e.action)}">
    <div class="log-head"><span class="log-badge">${esc(e.label)}</span><time>${at}</time></div>
    <strong>${esc(e.title)}</strong> <span class="alert-crit">${esc(e.criterion)}</span>
    ${e.recipient ? `<p>Destinatario: ${esc(e.recipient)}</p>` : ""}
    ${e.note ? `<p class="note">«${esc(e.note)}»</p>` : ""}
    <small>${esc(e.delivery)}</small>
  </article>`;
}

function render() {
  const open = alerts.filter((a) => a.status === "open");
  $("#alert-count").textContent = open.length;
  $("#log-count").textContent = alertLog.length;
  document.querySelectorAll(".alert-tabs [data-tab]").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === tab));
  $("#alerts").innerHTML = tab === "open"
    ? (open.map(alertCard).join("") || '<p class="muted">Sin alertas abiertas.</p>')
    : (alertLog.map(logEntry).join("") || '<p class="muted">Todavía no se ha revisado ninguna alerta.</p>');
}

/** An alert a chat answer is about, with the recommended decision ready to press. */
export function decisionCard(a) {
  return `<div class="decision-card ${LEVEL[a.level] || "info"}"><p><b>${esc(a.title)}</b> <span class="alert-crit">${esc(a.criterion)}</span></p>
    ${a.status === "open" ? `${actionButtons(a.id, a.recomendacion.accion)}<p class="rec">Recomendado: ${esc(a.recomendacion.motivo)}</p>` : '<p class="decided">Ya revisada.</p>'}</div>`;
}
