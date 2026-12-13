// "Monitorización" dialog: model usage, RAG index, network data quality and per-service latency (/api/metrics).
import { get } from "./api.js";
import { $, esc } from "./dom.js";

export function initMonitor() {
  const dialog = $("#monitor");
  $("#open-monitor").addEventListener("click", () => { dialog.showModal(); render(); });
  $("#close-monitor").addEventListener("click", () => dialog.close());
}

function spark(values) {
  if (!values.length) return "";
  const max = Math.max(...values, 1), w = 600, h = 46;
  const pts = values.map((v, i) => `${(i / Math.max(values.length - 1, 1)) * w},${h - 4 - (v / max) * (h - 10)}`).join(" ");
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><polyline fill="none" stroke="#205b81" stroke-width="2" points="${pts}"/></svg>`;
}

const tile = (k, v) => `<div class="mon-tile"><span>${k}</span><b>${v ?? "—"}</b></div>`;

async function render() {
  const m = await get("/api/metrics");
  const llm = m.services.agent?.llm || {};
  const idx = m.services.rag?.index || {};
  const runs = [...m.source_runs].reverse();
  $("#monitor-body").innerHTML = `
    <div class="mon-section"><h3>Modelo ${esc(llm.model || "")} (${llm.available ? "disponible" : "no disponible"})</h3><div class="mon-grid">
      ${tile("Llamadas al modelo", llm.calls)}${tile("Errores del modelo", llm.errors)}
      ${tile("Tokens entrada", llm.prompt_tokens)}${tile("Tokens salida", llm.completion_tokens)}
      ${tile("Preguntas", m.chat.total)}${tile("Rechazadas (guardrails)", m.chat.refused)}
      ${tile("Respondidas con LLM", m.chat.llm_answers)}${tile("Latencia media chat", `${m.chat.avg_latency_ms} ms`)}</div></div>
    <div class="mon-section"><h3>RAG con ${esc(m.services.rag?.embed_model || "")}</h3><div class="mon-grid">
      ${tile("Fragmentos indexados", `${idx.done ?? 0}/${idx.total ?? 0}`)}${tile("Documentos", (idx.files || []).length)}
      ${tile("Estado", idx.state)}${tile("Tiempo embeddings", `${Math.round((idx.embed_ms || 0) / 1000)} s`)}</div></div>
    <div class="mon-section"><h3>Datos de la red</h3><div class="mon-grid">
      ${tile("Trenes", m.data.trains)}${tile("Retraso medio", `${m.data.avg_delay_min ?? "—"} min`)}
      ${tile("Puntualidad (<5 min)", `${m.data.punctuality_pct ?? "—"} %`)}${tile("Capturas correctas", `${m.source_ok_pct ?? "—"} %`)}</div>
      <p class="muted spark-label">Latencia de captura (últimas ${runs.length})</p>${spark(runs.map((r) => r.latency_ms))}</div>
    <div class="mon-section"><h3>Servicios</h3><table class="mon-table"><thead><tr><th>Servicio</th><th>Estado</th><th>Peticiones</th><th>Errores</th><th>p50</th><th>p95</th><th>Activo</th></tr></thead><tbody>
      ${Object.values(m.services).map((s) => `<tr><td>${esc(s.service)}</td><td class="${s.down ? "bad" : "ok"}">${s.down ? "caído" : "en línea"}</td><td>${s.requests ?? "—"}</td><td>${s.errors ?? "—"}</td><td>${s.p50_ms ?? "—"} ms</td><td>${s.p95_ms ?? "—"} ms</td><td>${s.uptime_s != null ? Math.round(s.uptime_s / 60) + " min" : "—"}</td></tr>`).join("")}
    </tbody></table></div>`;
}
