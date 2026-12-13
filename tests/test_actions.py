"""Alert decisions: which action is recommended, and who receives it."""
import pytest

from services.common import actions


def alert(criterion, level="warning", trains=()):
    return {"id": "a", "criterion": criterion, "level": level, "title": "t", "train_ids": list(trains)}


@pytest.mark.parametrize("criterion, level, expected", [
    ("CR-RET-01", "critical", "centro_mando"),   # any critical alert goes to the command center
    ("CR-INC-01", "warning", "centro_mando"),
    ("CR-RET-01", "warning", "operador"),
    ("CR-RET-02", "warning", "operador"),
    ("CR-RET-03", "info", "revisada"),
    ("CR-PRX-01", "info", "revisada"),
    ("CR-DAT-01", "warning", "revisada"),
])
def test_recommended_action(criterion, level, expected):
    rec = actions.recommend(alert(criterion, level))
    assert rec["accion"] == expected and rec["motivo"]


def test_operator_recipient_comes_from_the_trains(fake_network):
    assert actions.recipient(alert("CR-RET-01", trains=["03183", "06221"]), "operador") == "Ouigo, Renfe"
    assert actions.recipient(alert("CR-RET-01"), "operador") == "Operador del tren"
    assert actions.recipient(alert("CR-INC-01"), "centro_mando") == "Centro de mando (Adif)"
    assert actions.recipient(alert("CR-RET-03"), "revisada") == ""


def test_unknown_action_is_rejected():
    with pytest.raises(ValueError):
        actions.record(alert("CR-RET-01"), "llamar_al_maquinista")
