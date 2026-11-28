import json

import pytest

from stockfih.engine import training_log
from stockfih.engine.ablation import AblationRow, log_record
from stockfih.engine.match import MatchSummary
from stockfih.engine.weights import DEFAULT_WEIGHTS

CONDITIONS = {"depth": 2, "games": 8}


def _row(term, value):
    return AblationRow(term, value, MatchSummary(wins=3, draws=1, losses=4, adjudicated=0))


def test_ablation_is_a_known_kind():
    assert "ablation" in training_log.KINDS
    with pytest.raises(ValueError):
        training_log.make_record("nope", "run", {}, DEFAULT_WEIGHTS, score=None)


def test_scalar_row():
    rec = log_record(_row("move_cp", DEFAULT_WEIGHTS.move_cp), DEFAULT_WEIGHTS, "r1", CONDITIONS)
    assert rec["kind"] == "ablation"
    assert rec["weights"]["version"] == "no-move_cp"
    assert rec["weights"]["move_cp"] == 0
    assert rec["against"]["version"] == DEFAULT_WEIGHTS.version
    assert rec["against"]["move_cp"] == DEFAULT_WEIGHTS.move_cp
    assert rec["change"] == f"move_cp: {DEFAULT_WEIGHTS.move_cp} to 0"
    assert (rec["wins"], rec["draws"], rec["losses"]) == (3, 1, 4)
    assert rec["score"] == pytest.approx(3.5 / 8)
    assert rec["accepted"] is None


def test_passed_cp_row():
    rec = log_record(_row("passed_cp", DEFAULT_WEIGHTS.passed_cp), DEFAULT_WEIGHTS, "r1", CONDITIONS)
    assert tuple(rec["weights"]["passed_cp"]) == (0,) * 8
    assert rec["change"] == "passed_cp: all to 0"


def test_round_trip_and_table(tmp_path):
    path = tmp_path / "log.jsonl"
    rec = log_record(_row("move_cp", 2), DEFAULT_WEIGHTS, "r1", CONDITIONS)
    training_log.append(path, rec)
    rows = training_log.read_records(path)
    assert rows == [json.loads(json.dumps(rec))]  # JSON turns tuples into lists
    table = training_log.format_table(rows)
    assert "ablation" in table and "move_cp: 2 to 0" in table
