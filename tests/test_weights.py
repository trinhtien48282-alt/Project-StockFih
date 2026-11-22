import dataclasses
from pathlib import Path

import chess
import pytest

from stockfih.engine.stockfih import StockFihEngine, evaluate
from stockfih.engine.weights import DEFAULT_WEIGHTS, EvalWeights, load_weights

SHIPPED = Path(__file__).resolve().parent.parent / "weights" / "v1.json"


def test_json_round_trip():
    assert EvalWeights.from_json(DEFAULT_WEIGHTS.to_json()) == DEFAULT_WEIGHTS


def test_shipped_v1_matches_defaults():
    # Keeps weights/v1.json from drifting away from the constants in the evaluation modules.
    assert load_weights(SHIPPED) == DEFAULT_WEIGHTS


def test_missing_keys_use_defaults():
    w = EvalWeights.from_json('{"version": "x", "move_cp": 3}')
    assert w.version == "x"
    assert w.move_cp == 3
    assert w.attack_cp == DEFAULT_WEIGHTS.attack_cp
    assert w.passed_cp == DEFAULT_WEIGHTS.passed_cp


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "null",
        "[]",
        '{"nope": 1}',
        '{"move_cp": true}',
        '{"move_cp": 1.5}',
        '{"move_cp": "2"}',
        '{"move_cp": -1}',
        '{"move_cp": 1001}',
        '{"passed_cp": [1, 2]}',
        '{"passed_cp": 5}',
        '{"version": ""}',
        '{"version": 3}',
    ],
)
def test_bad_weights_rejected(text):
    with pytest.raises(ValueError):
        EvalWeights.from_json(text)


def test_load_missing_file(tmp_path):
    with pytest.raises(ValueError):
        load_weights(tmp_path / "nope.json")


def test_load_accepts_byte_order_mark(tmp_path):
    path = tmp_path / "bom.json"
    path.write_text(DEFAULT_WEIGHTS.to_json(), encoding="utf-8-sig")
    assert load_weights(path) == DEFAULT_WEIGHTS


def test_weights_change_the_score():
    # White a2 + a3: one doubled extra (15) and two isolated pawns (30) = 45 off White's score.
    board = chess.Board("4k3/8/8/8/8/P7/P7/4K3 w - - 0 1")
    flat = dataclasses.replace(DEFAULT_WEIGHTS, doubled_cp=0, isolated_cp=0)
    assert evaluate(board, flat) - evaluate(board, DEFAULT_WEIGHTS) == 45


def test_engine_defaults_and_set_weights():
    engine = StockFihEngine(depth=2, seed=1)
    assert engine.weights is DEFAULT_WEIGHTS
    engine.choose_move(chess.Board())
    assert engine.table  # depth 2 fills the table
    other = dataclasses.replace(DEFAULT_WEIGHTS, version="v2", move_cp=4)
    engine.set_weights(other)
    assert engine.weights is other
    assert not engine.table  # old scores must not leak into the new weights


def test_engine_rejects_wrong_weights_type():
    engine = StockFihEngine(depth=1)
    with pytest.raises(ValueError):
        engine.set_weights("v2")  # type: ignore[arg-type]
    assert engine.weights is DEFAULT_WEIGHTS
    with pytest.raises(ValueError):
        StockFihEngine(weights={})  # type: ignore[arg-type]


def test_engine_with_custom_weights_plays_legal():
    board = chess.Board()
    engine = StockFihEngine(depth=2, seed=1, weights=dataclasses.replace(DEFAULT_WEIGHTS, attack_cp=20))
    assert engine.choose_move(board) in board.legal_moves
