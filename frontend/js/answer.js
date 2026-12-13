// HTML for one assistant answer: the text, decision cards for the alerts it is about, and the folded
// "Proceso y revisión" section (steps, guardrails, tool calls, metrics, cited sources).
// `state` is built by chat.js from the agent's NDJSON stream: { steps, text, done, mode, model, usage, ... }.
import { decisionCard } from "./alerts.js";
import { esc } from "./dom.js";

const ICON = { running: "…", done: "✓", blocked: "!", error: "!" };
const BY = { planner: "planificador", model: "modelo" };
const MODE = { llm: "modelo + datos", fallback: "reglas (sin modelo)", guardrail: "guardrail", error: "error" };
const isGuardrail = (s) => s.kind.startsWith("guardrail");
const seconds = (ms) => `${(ms / 1000).toFixed(1)} s`;

// Minimal markdown for the model's answer: escape first, then bold, bullets and citation chips.
function markdown(raw) {
  let html = "", list = false;
  for (const line of esc(raw || "").split("\n")) {
    const item = line.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)$/);
    if (item && !list) { html += "<ul>"; list = true; }
    if (!item && list) { html += "</ul>"; list = false; }
    const body = (item ? item[1] : line)
      .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
      .replace(/\[((?:CR-[A-Z]{3}-\d{2})|(?:(?:RCF|RD|Ley|AESF) [^\]]{1,40}))\]/g, '<span class="inline-cite">$1</span>');
    html += item ? `<li>${body}</li>` : body ? `<p>${body}</p>` : "";
  }
  return html + (list ? "</ul>" : "");
}

function stepItem(s, i) {
  const hits = s.kind === "retrieval" && s.data?.length
    ? `<ul class="agent-hits">${s.data.map((h) => `<li><code>${h.score}</code> ${esc(h.source)} › ${esc(h.section)}${h.page ? `, p. ${h.page}` : ""}</li>`).join("")}</ul>` : "";
  const tag = isGuardrail(s) ? '<span class="tag">guardrail</span>' : "";
  return `<li class="agent-step" data-status="${s.status}"><span class="icon">${ICON[s.status] ?? ""}</span>
    <span><b>${i + 1}. ${esc(s.label)}</b>${tag}<small>${esc(s.detail || "")}</small>${hits}</span>
    <span class="ms">${s.status === "running" ? "…" : `${s.ms} ms`}</span></li>`;
}

// The calls made for this answer (who asked, with which arguments) and the full allow-list of tools.
function toolsBlock(steps, tools) {
  const calls = steps.filter((s) => s.call);
  const used = new Set(calls.map((s) => s.call.name));
  const rows = calls.map((s) => {
    const args = JSON.stringify(s.call.args);
    return `<li><div><code>${esc(s.call.name)}</code><span class="by">${BY[s.call.by] || esc(s.call.by)}, ${s.status === "running" ? "…" : `${s.ms} ms`}</span></div>
      <small title="${esc(args)}">${esc(args.length > 70 ? `${args.slice(0, 70)}…` : args)}</small></li>`;
  }).join("");
  const all = tools.map((t) => `<li class="${used.has(t.name) ? "used" : ""}"><code>${esc(t.name)}(${t.params.map(esc).join(", ")})</code> ${esc(t.description)}</li>`).join("");
  return `<h4>Herramientas (${calls.length} llamadas)</h4>
    ${rows ? `<ul class="tool-calls">${rows}</ul>` : '<p class="none">Ninguna.</p>'}
    ${all ? `<details class="tool-list"><summary>Disponibles (${tools.length}, solo lectura)</summary><ul>${all}</ul></details>` : ""}`;
}

function processSection(state, tools) {
  const blocked = state.steps.filter((s) => isGuardrail(s) && s.status === "blocked").length;
  const llmMs = state.steps.filter((s) => s.kind === "llm").reduce((t, s) => t + s.ms, 0);
  const u = state.usage || {};
  const summary = state.done
    ? `${state.steps.length} pasos en ${seconds(state.latency || 0)}, ${blocked ? `${blocked} bloqueo de guardrail` : "guardrails OK"}`
    : `En curso: ${state.steps.find((s) => s.status === "running")?.label || "…"}`;
  const metrics = [
    ["Modo", MODE[state.mode] || state.mode],
    ["Modelo", state.model || "—"],
    ["Tokens", u.completion_tokens ? `${u.prompt_tokens} entrada → ${u.completion_tokens} salida` : "—"],
    ["Latencia", `${seconds(state.latency || 0)} en total, ${seconds(llmMs)} del modelo`],
  ];
  const sources = (state.citations || []).map((c) => `<li><span class="cite">${esc(c.label || c.criterion || c.section)}</span> ${esc(c.source)} › ${esc(c.section)}</li>`).join("");
  return `<details class="process"><summary>Proceso y revisión <span class="meta">${esc(summary)}</span></summary>
    <h4>Pasos</h4><ol class="steps">${state.steps.map(stepItem).join("")}</ol>
    ${toolsBlock(state.steps, tools)}
    ${state.done ? `<h4>Métricas</h4><dl class="metrics">${metrics.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>` : ""}
    ${sources ? `<h4>Fuentes citadas</h4><ul class="sources">${sources}</ul>` : ""}
  </details>`;
}

export function renderAnswer(state, tools) {
  const text = markdown(state.text);
  const answer = text ? `<div class="agent-answer ${state.done ? "" : "streaming"}">${text}</div>` : "";
  const cards = state.done && state.acciones?.length ? `<div class="decisions">${state.acciones.map(decisionCard).join("")}</div>` : "";
  return answer + cards + processSection(state, tools);
}
