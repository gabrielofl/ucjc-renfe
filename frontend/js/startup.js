// Loading screen. Polls /api/startup and shows every startup step; on the first start it shows the model
// download with real progress. It covers the whole app until everything is ready (data, map and assistant),
// closes by itself, and comes back if that stops being true (for example, the agent goes down).
import { get } from "./api.js";
import { $, esc } from "./dom.js";

const STATE = { ready: "Listo", skipped: "Omitido", error: "Error", working: "En curso", pending: "En espera" };
const ICON = { ready: "✓", skipped: "–", error: "!" };
const screen = $("#startup-screen");
const started = Date.now();
// Everything else on the page: inert (no clicks, no keyboard focus) while the screen is up.
const behind = () => [...document.body.children].filter((el) => el !== screen && el.tagName !== "SCRIPT");
const block = (on) => behind().forEach((el) => { el.inert = on; });

/** onDataReady(): once, when the data is in, so the map loads behind the screen. onOpen(): each time it closes. */
export function startStartup({ onDataReady, onOpen }) {
  let dataReady = false;
  let closing = 0;  // the fade-out timer, so the screen can come back in the middle of it
  function show(visible) {
    if (visible) {
      clearTimeout(closing);
      closing = 0;
      screen.hidden = false;
      screen.classList.remove("leaving");
      block(true);
    } else if (!screen.hidden && !closing) {
      screen.classList.add("leaving");
      closing = setTimeout(() => { closing = 0; screen.hidden = true; block(false); onOpen(); }, 250);
    }
  }
  async function poll() {
    let ready = false;
    try {
      const status = await get("/api/startup");
      render(status);
      if (status.ready && !dataReady) { dataReady = true; onDataReady(); }
      ready = status.assistant_ready;
    } catch {
      $("#startup-summary").textContent = "Esperando al gateway…";
    }
    show(!ready);
    setTimeout(poll, ready ? 10000 : 1000);  // every second while the screen is up
  }
  block(true);
  setInterval(() => { $("#startup-elapsed").textContent = elapsed(); }, 1000);
  poll();
}

function elapsed() {
  const s = Math.round((Date.now() - started) / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function render(status) {
  const models = status.steps.find((s) => s.id === "models");
  const downloading = models?.state === "working";
  $("#startup-eyebrow").textContent = downloading ? "PRIMER ARRANQUE" : "INICIALIZANDO";
  $("#startup-summary").textContent = status.summary;
  screen.dataset.failed = status.failed.length > 0;
  $("#startup-problem").hidden = !status.failed.length;
  $("#startup-problem-detail").textContent = status.failed.map((s) => `${s.label}: ${s.detail}`).join(". ");

  // The download: the slow part of the first start, so it gets its own progress bar.
  const download = $("#startup-download");
  download.hidden = !downloading;
  if (downloading) {
    const pct = Math.round((models.progress ?? 0) * 100);
    $("#startup-download-detail").textContent = models.detail;
    $("#startup-download-pct").textContent = `${pct} %`;
    $("#startup-download-bar").style.width = `${pct}%`;
  }

  $("#startup-steps").innerHTML = status.steps.map((s) => `<li class="startup-step" data-state="${esc(s.state)}">
      <span class="startup-step-icon">${ICON[s.state] || ""}</span>
      <span>${esc(s.label)}<small>${esc(s.detail || "")}</small></span>
      <span class="startup-step-state">${STATE[s.state] || esc(s.state)}</span></li>`).join("");

}
