from concurrent.futures import ProcessPoolExecutor
from functools import partial

import pytest

from stockfih.engine.match import OPENINGS, play_match
from stockfih.engine.stockfih import StockFihEngine
from stockfih.engine.tuning import default_workers, measure_noise, tune, worker_pool
from stockfih.engine.weights import DEFAULT_WEIGHTS

# Tiny games (depth 1, 10 plies) end as ply-cap draws, so the numbers are exact.
FAST = dict(depth=1, openings=OPENINGS[:1], max_plies=10)


def test_play_match_in_a_process_pool_keeps_order_and_reports_games():
    make = partial(StockFihEngine, depth=1)
    seen = []
    with ProcessPoolExecutor(2) as pool:
        results = play_match(make, make, OPENINGS[:2], 10, seen.append, executor=pool)
    assert [(g.opening, g.a_is_white) for g in results] == [(0, True), (0, False), (1, True), (1, False)]
    assert seen == results
    assert all(g.adjudicated for g in results)


def test_measure_noise_in_parallel():
    assert measure_noise(DEFAULT_WEIGHTS, 2, workers=2, **FAST) == [0.5, 0.5]


def test_tune_in_parallel():
    best, steps = tune(DEFAULT_WEIGHTS, 1, min_score=1.0, workers=2, **FAST)
    assert best is DEFAULT_WEIGHTS
    assert len(steps) == 1 and not steps[0].accepted


def test_bad_workers_rejected():
    with pytest.raises(ValueError):
        worker_pool(0)
    with pytest.raises(ValueError):
        measure_noise(DEFAULT_WEIGHTS, 1, workers=0, **FAST)


def test_default_workers_is_at_least_one():
    assert default_workers() >= 1
