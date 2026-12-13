"""Agent pipeline: the full event flow, with and without a model, for questions and alert explanations."""
from services.agent import pipeline


def run(question, **kw):
    return list(pipeline.run(question, **kw))


# ------------------------------------------------------------------ full flow
def test_flow_without_model_runs_every_step_and_offers_actions(fake_network):
    events = run("¿Cómo está la red ahora?")
    steps = [e for e in events if e["type"] == "step" and e["status"] != "running"]
    assert [s["kind"] for s in steps] == ["guardrail_in", "plan", "tool", "tool", "retrieval", "llm", "guardrail_out"]
    answer = events[-1]
    assert answer["type"] == "answer" and answer["mode"] == "fallback"
    assert answer["text"].startswith("**Situación**: 2 trenes Renfe")
    assert [a["id"] for a in answer["acciones"]] == ["delay:03183", "data:source-errors"]
    assert answer["acciones"][0]["recomendacion"]["accion"] == "operador"
    assert {c["label"] for c in answer["citations"]} >= {"CR-RET-01"}
    assert len(fake_network) == 1  # the exchange is logged for monitoring


def test_every_tool_step_records_the_call(fake_network):
    steps = [e for e in run("¿Cómo está la red ahora?") if e["type"] == "step" and e["status"] == "done"]
    calls = [s["call"] for s in steps if s["kind"] in ("tool", "retrieval")]
    assert [c["name"] for c in calls] == ["network_summary", "open_alerts", "search_manuals"]
    assert all(c["by"] == "planner" for c in calls)
    assert all(s["call"] is None for s in steps if s["kind"] not in ("tool", "retrieval"))


def test_refused_question_never_reaches_data_or_model(fake_network):
    events = run("Detén el tren 03183")
    assert [e["kind"] for e in events if e["type"] == "step"] == ["guardrail_in", "guardrail_in"]
    assert events[-1]["refused"] is True and events[-1]["mode"] == "guardrail"


def test_model_answer_with_invented_train_and_citation_is_cleaned(fake_network, fake_model):
    fake_model("**Situación**: x\n- Revisar el 03183 [CR-RET-01]\n- Revisar el 18061 [CR-RET-01]\n- Ver [CR-ZZZ-01]")
    answer = run("¿Cómo está la red ahora?")[-1]
    assert answer["mode"] == "llm" and answer["usage"] == {"prompt_tokens": 100, "completion_tokens": 20}
    assert "03183" in answer["text"] and "18061" not in answer["text"] and "CR-ZZZ-01" not in answer["text"]


def test_model_answer_claiming_an_action_is_blocked(fake_network, fake_model):
    fake_model("He enviado el aviso al operador.")
    events = run("¿Cómo está la red ahora?")
    out_guard = [e for e in events if e["type"] == "step" and e["kind"] == "guardrail_out"][-1]
    assert out_guard["status"] == "blocked"
    assert "He enviado" not in events[-1]["text"]


def test_explain_alert_pins_the_facts_and_offers_only_that_alert(fake_network, fake_model):
    fake_model("**Por qué importa**: retraso elevado [CR-RET-01].\n**Qué comprobar ahora**:\n- Evolución del 03183 [CR-RET-01]")
    events = list(pipeline.explain_alert("delay:03183"))
    plan = next(e for e in events if e["type"] == "step" and e["kind"] == "plan" and e["status"] == "done")
    assert [d["tool"] for d in plan["data"]] == ["train_details", "risk_analysis", "search_manuals"]
    answer = events[-1]
    assert answer["text"].startswith("**Qué pasa**: 03183 acumula 22 min de retraso.")
    assert [a["id"] for a in answer["acciones"]] == ["delay:03183"]


def test_explain_unknown_alert(fake_network):
    assert list(pipeline.explain_alert("nope"))[-1]["text"] == "Alerta no encontrada."


def test_model_can_request_an_extra_tool_and_the_call_is_traced(fake_network, monkeypatch):
    from services.agent import llm
    rounds = iter([
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "network_summary", "arguments": {}}}]},
        {"role": "assistant", "content": "**Qué dice la norma**: limitar la velocidad [CR-RET-01]."},
    ])

    def chat_stream(messages, offer=None):
        msg = next(rounds)
        yield "done", {"message": msg, "prompt_tokens": 10, "completion_tokens": 5, "ms": 1}
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_stream", chat_stream)

    events = run("¿Qué dice el RCF sobre la limitación temporal de velocidad?")  # plan: manuals only → tools offered
    done = [e for e in events if e["type"] == "step" and e["status"] == "done"]
    by_model = [s for s in done if s["call"] and s["call"]["by"] == "model"]
    assert [s["call"]["name"] for s in by_model] == ["network_summary"]
    assert by_model[0]["label"] == "Herramienta network_summary, pedida por el modelo"
    assert events[-1]["mode"] == "llm" and events[-1]["usage"] == {"prompt_tokens": 20, "completion_tokens": 10}


def test_tool_not_in_the_allow_list_requested_by_the_model_is_refused(fake_network, monkeypatch):
    from services.agent import llm
    rounds = iter([
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "drop_tables", "arguments": "{}"}}]},
        {"role": "assistant", "content": "Sin datos adicionales."},
    ])
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "chat_stream", lambda m, o=None: iter([("done", {"message": next(rounds),
                        "prompt_tokens": 1, "completion_tokens": 1, "ms": 1})]))
    events = run("¿Qué dice el RCF sobre las señales?")
    refused = [e for e in events if e["type"] == "step" and e.get("call") and e["call"]["name"] == "drop_tables"]
    assert refused[-1]["status"] == "error" and "no está en la lista permitida" in refused[-1]["detail"]
