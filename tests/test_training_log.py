import json

import pytest

from stockfih.engine.match import MatchSummary
from stockfih.engine.training_log import append, format_table, make_record, new_run_id, read_records
from stockfih.engine.weights import DEFAULT_WEIGHTS

CONDITIONS = {"depth": 2, "games": 8}


def _round(**extra):
    return make_record(
        "tune_round",
        "run1",
        CONDITIONS,
        DEFAULT_WEIGHTS,
        score=0.5,
        summary=MatchSummary(wins=2, draws=4, losses=2, adjudicated=1),
        against=DEFAULT_WEIGHTS,
        change="move_cp: 2 to 4",
        accepted=False,
        **extra,
    )


def test_record_holds_conditions_weights_and_counts():
    r = _round()
    assert r["kind"] == "tune_round" and r["run"] == "run1"
    assert r["conditions"] == CONDITIONS
    assert r["weights"]["version"] == DEFAULT_WEIGHTS.version
    assert r["against"]["move_cp"] == DEFAULT_WEIGHTS.move_cp
    assert (r["wins"], r["draws"], r["losses"], r["adjudicated"]) == (2, 4, 2, 1)
    assert r["score"] == 0.5 and r["accepted"] is False


def test_noise_record_has_score_but_no_counts():
    r = make_record("noise_match", "run1", CONDITIONS, DEFAULT_WEIGHTS, score=0.4375)
    assert r["wins"] is None and r["against"] is None and r["accepted"] is None
    assert r["score"] == 0.4375


def test_unknown_kind_rejected():
    with pytest.raises(ValueError):
        make_record("nope", "run1", CONDITIONS, DEFAULT_WEIGHTS, score=None)


def test_run_id_is_text():
    assert isinstance(new_run_id(), str) and new_run_id()


def test_append_adds_rows_and_creates_folders(tmp_path):
    path = tmp_path / "deep" / "log.jsonl"
    append(path, _round())
    append(path, _round())
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2  # one row, one line
    rows = read_records(path)
    assert len(rows) == 2
    assert rows[0] == json.loads(json.dumps(_round() | {"time": rows[0]["time"]}))


def test_read_skips_bad_lines_and_missing_file(tmp_path):
    assert read_records(tmp_path / "none.jsonl") == []
    path = tmp_path / "log.jsonl"
    path.write_text('\n{"kind": "tune_round"}\nnot json\n[1, 2]\n"text"\n{"kind": "final_check"}\n', encoding="utf-8")
    assert [r["kind"] for r in read_records(path)] == ["tune_round", "final_check"]


def test_table_shows_rows_and_survives_incomplete_ones():
    text = format_table([_round(), {}, {"weights": "x", "score": "high", "wins": 1, "accepted": "maybe"}])
    assert "v1" in text and "move_cp: 2 to 4" in text and "50.0%" in text and "no" in text
    assert len(text.splitlines()) == 5  # header, rule, three rows
