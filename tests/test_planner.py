"""Planner: which read-only tools answer each kind of question."""
from services.agent import planner


def tools_of(steps):
    return [name for name, _args, _why in steps]


def test_regulatory_question_only_searches_the_manuals(fake_network):
    assert tools_of(planner.plan("¿Qué dice el RCF sobre la limitación temporal de velocidad?")) == ["search_manuals"]


def test_regulatory_question_about_now_also_reads_live_data(fake_network):
    assert "network_summary" in tools_of(planner.plan("¿Qué dice el reglamento sobre el estado actual de la red?"))


def test_general_status_reads_summary_alerts_and_their_criteria(fake_network):
    steps = planner.plan("¿Cómo está la red ahora?")
    assert tools_of(steps) == ["network_summary", "open_alerts", "search_manuals"]
    assert steps[-1][1]["criterion"] == "CR-RET-01"  # grounded on the top open alert


def test_prioritising_runs_risk_analysis(fake_network):
    assert {"open_alerts", "risk_analysis"} <= set(tools_of(planner.plan("¿Qué alertas debo priorizar?")))


def test_train_number_and_delay_threshold_are_extracted(fake_network):
    steps = dict((n, a) for n, a, _ in planner.plan("¿Por qué el 03183 lleva retraso de más de 20 min?"))
    assert steps["train_details"] == {"train_id": "03183"}
    assert steps["delayed_trains"] == {"min_delay": 20}


def test_unknown_train_number_is_not_queried(fake_network):
    assert "train_details" not in tools_of(planner.plan("¿Dónde está el tren 99999?"))




def test_criteria_behind_found_alerts_are_grounded_once():
    results = [("train_details", {}, {"alerts": [{"criterion": "CR-RET-02"}, {"criterion": "CR-RET-02"}]}),
               ("delayed_trains", {}, {}), ("search_manuals", {"criterion": "CR-RET-01"}, {})]
    assert planner.criteria_to_ground(results) == ["CR-RET-02"]
