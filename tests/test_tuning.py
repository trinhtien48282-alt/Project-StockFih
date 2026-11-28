import dataclasses
import random

import pytest

from stockfih.engine.match import OPENINGS
from stockfih.engine.tuning import SCALARS, measure_noise, mutate, tune
from stockfih.engine.weights import DEFAULT_WEIGHTS, EvalWeights


def _differences(a: EvalWeights, b: EvalWeights) -> int:
    scalars = sum(getattr(a, n) != getattr(b, n) for n in SCALARS)
    passed = sum(x != y for x, y in zip(a.passed_cp, b.passed_cp))
    return scalars + passed


def test_mutate_changes_exactly_one_number_and_stays_valid():
    rng = random.Random(0)
    for _ in range(200):
        new, change = mutate(DEFAULT_WEIGHTS, rng, 2, "t")
        assert new.version == "t"
        assert _differences(DEFAULT_WEIGHTS, new) == 1
        assert change
        assert EvalWeights.from_json(new.to_json()) == new  # still inside the loadable range


def test_mutate_from_all_zero_still_changes_one_number():
    zero = dataclasses.replace(
        DEFAULT_WEIGHTS,
        **{name: 0 for name in SCALARS},
        passed_cp=(0,) * 8,
    )
    rng = random.Random(1)
    for _ in range(50):
        new, _change = mutate(zero, rng, 3, "t")
        assert _differences(zero, new) == 1


def test_mutate_rejects_bad_step():
    with pytest.raises(ValueError):
        mutate(DEFAULT_WEIGHTS, random.Random(0), 0, "t")


@pytest.mark.parametrize("kwargs", [{"iterations": 0}, {"iterations": 1, "step": 0}, {"iterations": 1, "min_score": 0}])
def test_tune_rejects_bad_arguments(kwargs):
    with pytest.raises(ValueError):
        tune(DEFAULT_WEIGHTS, **kwargs)


# Tiny matches (depth 1, one opening, 10 plies) end as ply-cap draws: score 0.5 for the candidate.
FAST = dict(depth=1, openings=OPENINGS[:1], max_plies=10)


def test_tune_keeps_nothing_when_the_bar_is_not_met():
    best, steps = tune(DEFAULT_WEIGHTS, 2, min_score=1.0, rng=random.Random(0), **FAST)
    assert best is DEFAULT_WEIGHTS
    assert len(steps) == 2
    assert not any(s.accepted for s in steps)


def test_tune_keeps_a_change_when_the_bar_is_met_and_reports_each_round():
    seen = []
    best, steps = tune(
        DEFAULT_WEIGHTS, 1, min_score=0.5, rng=random.Random(0), on_step=seen.append, **FAST
    )
    assert steps[0].accepted
    assert best is steps[0].weights
    assert best != DEFAULT_WEIGHTS
    assert seen == steps


def test_measure_noise_reports_each_match():
    seen = []
    scores = measure_noise(DEFAULT_WEIGHTS, 2, on_match=seen.append, **FAST)
    assert scores == [0.5, 0.5]  # ply-cap draws
    assert seen == scores


def test_measure_noise_rejects_bad_arguments():
    with pytest.raises(ValueError):
        measure_noise(DEFAULT_WEIGHTS, 0, **FAST)
    with pytest.raises(ValueError):
        measure_noise(DEFAULT_WEIGHTS, 1, depth=1, openings=(), max_plies=10)
