"""The agent: one question in, a stream of visible steps and a checked answer out.

    1. Input guardrail     guardrails.check_input        refuse before touching data or the model
    2. Plan                planner.plan                  which read-only tools answer the question
    3. Tools + RAG         tools.call                    network data and manual fragments (Chroma)
    4. Model               llm.chat_stream               Ollama writes the answer from prompts.messages;
                                                         it may ask for one more tool (rounds ≤ 3)
    5. Output guardrails   guardrails.*                  remove invented citations/trains, pin figures, block orders

Every step is yielded as an event the UI shows live (NDJSON on the wire):
  {"type": "step",  "id", "kind", "label", "status": running|done|blocked|error, "detail", "ms", "data",
                     "call": {"name", "args", "by": planner|model} on tool and retrieval steps}
  {"type": "token", "text"}          streamed model output
  {"type": "answer", "text", "mode", "model", "citations", "latency_ms", "usage", "acciones"}

Without a model (Ollama down) step 4 is skipped and prompts.fallback_answer writes a rule-based answer.
The agent only reads: sending an alert is a person's decision (services/common/actions.py).
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator

from services.common import actions, config, db
from services.common.text import count

from . import citations, guardrails, llm, planner, prompts, tools

MAX_MODEL_ROUNDS = 3       # model turns: the last one cannot ask for tools, so it must answer
MAX_TOOLS_PER_ROUND = 3


class Trace:
    """Builds step events and keeps a compact copy for the chat log."""

    def __init__(self):
        self.steps: list[dict] = []
        self.n = 0

    def start(self, kind: str, label: str, detail: str = "", call: dict | None = None) -> dict:
        """`call` records a tool invocation (name, args, who asked for it) so the UI can list every tool used."""
        self.n += 1
        step = {"type": "step", "id": f"s{self.n}", "kind": kind, "label": label, "status": "running",
                "detail": detail, "ms": 0, "data": None, "call": call, "_t": time.perf_counter()}
        self.steps.append(step)
        return step

    @staticmethod
    def event(step: dict) -> dict:
        return {k: v for k, v in step.items() if k != "_t"}

    def finish(self, step: dict, status: str = "done", detail: str | None = None, data=None) -> dict:
        step.update(status=status, ms=int((time.perf_counter() - step["_t"]) * 1000))
        if detail is not None:
            step["detail"] = detail
        if data is not None:
            step["data"] = data
        return self.event(step)

    def log(self) -> list[dict]:
        return [{k: s[k] for k in ("kind", "label", "status", "detail", "ms")} for s in self.steps]


_HIT_KEYS = ("source", "section", "page", "score", "match")


def _tool_step(trace: Trace, results: list, name: str, args: dict, by: str, label: str = "") -> Iterator[dict]:
    """Run one allow-listed tool as a visible step (planner or model asked for it) and keep its result.
    Use with `res = yield from _tool_step(...)`."""
    rag = name == "search_manuals"
    label = label or (f"Recuperación RAG (Chroma + {config.EMBED_MODEL})" if rag else f"Herramienta {name}")
    if by == "model":
        label = f"Herramienta {name}, pedida por el modelo"
    s = trace.start("retrieval" if rag else "tool", label, json.dumps(args, ensure_ascii=False),
                    call={"name": name, "args": args, "by": by})
    yield trace.event(s)
    res, summary = tools.call(name, args)
    results.append((name, args, res))
    hits = [{k: h.get(k) for k in _HIT_KEYS} for h in res.get("results", [])] if rag else None
    yield trace.finish(s, "error" if "error" in res else "done", summary, data=hits)
    return res


def run(question: str, preset: list[planner.Step] | None = None, alert: dict | None = None) -> Iterator[dict]:
    """Answer a question (or explain an alert: `preset` plan + `alert` facts). Yields step events, then the answer."""
    trace, started = Trace(), time.perf_counter()
    usage = {"prompt_tokens": 0, "completion_tokens": 0}

    # 1. Input guardrail
    s = trace.start("guardrail_in", "Validación de entrada", "Reglas deterministas: ámbito, inyección, acciones")
    yield trace.event(s)
    allowed, reason = guardrails.check_input(question)
    if not allowed:
        yield trace.finish(s, "blocked", f"Rechazada: {reason}. No se consultan datos ni el modelo.")
        db.log_chat(question or "", "guardrail", True, trace.log(), int((time.perf_counter() - started) * 1000))
        yield {"type": "answer", "text": guardrails.REFUSAL, "mode": "guardrail", "citations": [], "refused": True,
               "latency_ms": int((time.perf_counter() - started) * 1000), "usage": usage}
        return
    yield trace.finish(s, detail="Permitida" + (" (saludo)" if reason == "greeting" else ""))
    if reason == "greeting":
        yield {"type": "answer", "mode": "guardrail", "citations": [], "refused": False, "usage": usage, "latency_ms": 0,
               "text": "Hola. Puedo resumir la red, explicar retrasos, incidencias y alertas, y citar el RCF y los "
                       "criterios de vigilancia. ¿Qué quieres revisar?"}
        return

    # 2. Plan
    s = trace.start("plan", "Planificación", "Elegir herramientas de solo lectura")
    yield trace.event(s)
    steps = preset or planner.plan(question)
    yield trace.finish(s, detail="; ".join(f"{n} ({why})" for n, _, why in steps),
                       data=[{"tool": n, "args": a, "why": w} for n, a, w in steps])

    # 3. Tools + RAG, then the criteria behind what the tools found
    results: list = []
    for name, args, _ in steps:
        yield from _tool_step(trace, results, name, args, "planner")
    for crit in planner.criteria_to_ground(results):
        yield from _tool_step(trace, results, "search_manuals", {"query": question, "criterion": crit, "k": 1},
                              "planner", label=f"Recuperación RAG del criterio {crit}")

    # 4. Model
    mode, text = yield from _ask_model(trace, results, question, alert, usage)

    # 5. Output guardrails
    answer = yield from _check_answer(trace, text, mode, results, alert)

    latency = int((time.perf_counter() - started) * 1000)
    db.log_chat(question, mode, False, trace.log(), latency, usage["prompt_tokens"], usage["completion_tokens"])
    yield {"type": "answer", "text": answer, "mode": mode, "citations": citations.collect(results), "refused": False,
           "latency_ms": latency, "usage": usage, "model": config.CHAT_MODEL,
           "acciones": alerts_to_act_on(results, (alert or {}).get("id"))}


def _ask_model(trace: Trace, results: list, question: str, alert: dict | None, usage: dict):
    """Step 4. Returns (mode, text): ("llm", answer) or ("fallback", rule-based answer) if the model is unavailable."""
    if not llm.available():
        s = trace.start("llm", f"Modelo {config.CHAT_MODEL}", "")
        yield trace.finish(s, "error", "Ollama o el modelo no están disponibles; respuesta por reglas")
        return "fallback", prompts.fallback_answer(results)
    messages = prompts.messages(question, results, alert)
    try:
        for rnd in range(1, MAX_MODEL_ROUNDS + 1):
            # Offer tools only when the plan found no data tool: otherwise the evidence is already in the prompt
            # and an extra round only adds latency on CPU. Never on the last round, so the model must answer.
            has_data = any(n != "search_manuals" for n, _a, _r in results)
            offer = tools.SCHEMAS if rnd < MAX_MODEL_ROUNDS and not has_data else None
            s = trace.start("llm", f"Modelo {config.CHAT_MODEL} (ronda {rnd})",
                            "Generando…" + (" (puede pedir más herramientas)" if offer else ""))
            yield trace.event(s)
            out = None
            for kind, value in llm.chat_stream(messages, offer):
                if kind == "token":
                    yield {"type": "token", "text": value}
                else:
                    out = value
            usage["prompt_tokens"] += out["prompt_tokens"]
            usage["completion_tokens"] += out["completion_tokens"]
            msg, calls = out["message"], out["message"].get("tool_calls") or []
            tok = f"{out['prompt_tokens']} tokens de entrada y {out['completion_tokens']} de salida"
            if not calls:
                yield trace.finish(s, detail=f"Respuesta generada ({tok})")
                text = msg["content"].strip()
                return ("llm", text) if text else ("fallback", prompts.fallback_answer(results))
            yield trace.finish(s, detail=f"El modelo pide {count(len(calls), 'herramienta')} ({tok})")
            messages.append(msg)
            for call in calls[:MAX_TOOLS_PER_ROUND]:
                fn = call.get("function", {})
                args = fn.get("arguments") or {}
                args = json.loads(args) if isinstance(args, str) else args
                res = yield from _tool_step(trace, results, fn.get("name", ""), args, "model")
                messages.append({"role": "tool", "tool_name": fn.get("name", ""),
                                 "content": json.dumps(res, ensure_ascii=False, default=str)[:4000]})
    except Exception as exc:  # any model/transport failure: the rule-based answer still uses the same evidence
        yield trace.finish(s, "error", f"Modelo no disponible ({type(exc).__name__}); se usa respuesta por reglas")
    return "fallback", prompts.fallback_answer(results)


def _check_answer(trace: Trace, text: str, mode: str, results: list, alert: dict | None):
    """Step 5. Returns the answer the user sees."""
    s = trace.start("guardrail_out", "Validación de salida", "Órdenes operativas, acciones inventadas y citas no recuperadas")
    yield trace.event(s)
    invented, ghost_trains = [], []
    if mode == "llm":  # the rule-based answer only contains tool data
        text, invented = guardrails.strip_unknown_citations(text, results)
        text, ghost_trains = guardrails.strip_unknown_trains(text, results)
    text = guardrails.pin_summary(text, results)
    if alert:
        text = guardrails.pin_alert_facts(text, alert)
    checked = guardrails.check_output(text)
    note = f". {len(invented)} cita(s) no recuperada(s) eliminada(s): {', '.join(invented)[:120]}" if invented else ""
    note += f". Líneas con trenes inexistentes eliminadas: {', '.join(ghost_trains)[:80]}" if ghost_trains else ""
    yield trace.finish(s, "blocked" if checked != text else "done",
                       "Respuesta bloqueada y sustituida" if checked != text else f"Sin órdenes ni acciones: OK{note}")
    return checked


def alerts_to_act_on(results, alert_id: str | None = None) -> list[dict]:
    """The alerts an answer is about, with the recommended action, so the UI can offer the send buttons.
    The agent never sends anything: only a person clicking a button does (gateway /api/alerts/{id}/action)."""
    if alert_id:
        rows = [db.alert(alert_id)]
    elif any(name == "open_alerts" for name, _, _ in results):
        rows = [a for a in db.alerts() if a["status"] == "open"][:3]
    else:
        return []
    return [{**{k: a[k] for k in ("id", "title", "criterion", "level", "status")},
             "recomendacion": actions.recommend(a)} for a in rows if a]


def explain_alert(alert_id: str) -> Iterator[dict]:
    a = db.alert(alert_id)
    if not a:
        yield {"type": "answer", "text": "Alerta no encontrada.", "mode": "guardrail", "citations": [],
               "refused": True, "latency_ms": 0, "usage": {}}
        return
    question = (f"Explica la alerta [{a['criterion']}] «{a['title']}» y qué comprobaciones debería hacer la persona "
                "operadora para evitar que la situación empeore.")
    preset = [("train_details", {"train_id": t}, "tren de la alerta") for t in a["train_ids"][:3]]
    if a["train_ids"]:
        preset.append(("risk_analysis", {"focus": "todo", "train_ids": a["train_ids"][:3]},
                       "análisis de riesgo de los trenes de la alerta (notebook)"))
    preset.append(("search_manuals", {"query": a["title"] + ". " + a["detail"], "criterion": a["criterion"]},
                   "criterio de la alerta + RCF relacionado"))
    yield from run(question, preset, {k: a[k] for k in ("id", "criterion", "level", "title", "detail")})
