// The assistant chat: quikchat widget, suggested questions and streaming answers from the agent.
// The loading screen (startup.js) keeps the whole app covered until the assistant is ready.
import { get } from "./api.js";
import { renderAnswer } from "./answer.js";
import { addSuggestions } from "./chat-suggestions.js";
import { $, esc } from "./dom.js";

const SUGGESTIONS = ["¿Cómo está la red ahora?", "¿Qué alertas debo priorizar?",
  "¿Qué dice el RCF sobre la limitación temporal de velocidad?"];

let chat, composer, suggestions;
let tools = [];       // the agent's tool allow-list, shown in every answer
let pending = false;  // one question at a time

export function initChat() {
  chat = new window.quikchat("#assistant-chat", (_, message) => {
    const q = String(message || "").trim();
    if (q) ask(q, "/api/chat", { question: q });
  }, {
    theme: "quikchat-theme-modern",
    titleArea: { title: "Asistente de red", align: "left", show: false },
    sanitize: (text) => text, // user text is escaped in ask(); the agent's text is escaped in answer.js
  });
  chat.inputAreaSetButtonText("Enviar");
  composer = $("#assistant-chat .quikchat-input-textbox");
  composer.placeholder = "Pregunta por la red, un tren, una alerta o el RCF…";
  composer.maxLength = 500;
  chat.messageAddNew(
    "Respondo con datos de la red y cito las normas. Si hay una alerta, propongo a quién enviarla; la decisión es tuya. Cada respuesta incluye «Proceso y revisión» con pasos, guardrails, herramientas, tokens y latencia.",
    "Asistente", "left", "assistant",
  );
  suggestions = addSuggestions($("#assistant-chat"), SUGGESTIONS, (q) => ask(q, "/api/chat", { question: q }));
}

function setInputEnabled(enabled) {
  chat.inputAreaSetEnabled(enabled);
  suggestions.setDisabled(!enabled);
}

// quikchat-md would run our trace through its markdown renderer (escaping it), so write the HTML directly.
// Redraws replace the message HTML; keep the process section open if the user opened it.
function setMessage(id, html) {
  const el = chat.messageGetDOMObject(id)?.querySelector(".quikchat-message-content");
  if (!el) return;
  const wasOpen = el.querySelector("details.process")?.open;
  el.innerHTML = html;
  if (wasOpen) el.querySelector("details.process").open = true;
  const area = $("#assistant-chat .quikchat-messages-area");
  if (area) area.scrollTop = area.scrollHeight;
}

/** Ask the agent (POST url with body) and stream its answer into a new message. */
export async function ask(label, url, body) {
  if (pending) return;
  pending = true;
  setInputEnabled(false);
  chat.inputAreaSetButtonText("Pensando…");
  setMessage(chat.messageAddNew("…", "Centro de control", "right", "user"), `<p>${esc(label)}</p>`);
  composer.value = "";
  const state = { steps: [], text: "", done: false };
  const id = chat.messageAddNew("…", "Asistente", "left", "assistant");
  let frame = 0;
  const draw = () => { frame = 0; setMessage(id, renderAnswer(state, tools)); };
  // Tokens arrive faster than the screen refreshes: redraw at most once per animation frame.
  const update = () => { if (!frame) frame = requestAnimationFrame(draw); };
  draw();
  try {
    const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const raw of lines.filter(Boolean)) apply(state, JSON.parse(raw));
      update();
    }
  } catch (err) {
    Object.assign(state, { text: `No pude completar la consulta: ${err.message}. No se ejecutó ninguna acción.`, mode: "error", done: true });
  } finally {
    if (frame) cancelAnimationFrame(frame);
    draw();
    chat.inputAreaSetButtonText("Enviar");
    pending = false;
    setInputEnabled(true);
  }
}

// One event of the agent's stream: a step started/finished, a token of the answer, or the final answer.
function apply(state, ev) {
  if (ev.type === "step") {
    const i = state.steps.findIndex((s) => s.id === ev.id);
    if (i >= 0) state.steps[i] = ev; else state.steps.push(ev);
  } else if (ev.type === "token") {
    state.text += ev.text;
  } else if (ev.type === "answer") {
    Object.assign(state, { text: ev.text, mode: ev.mode, model: ev.model, citations: ev.citations, usage: ev.usage,
      latency: ev.latency_ms, acciones: ev.acciones || [], done: true });
  }
}
