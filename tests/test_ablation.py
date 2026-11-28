import pytest

from stockfih.engine.ablation import TERMS, format_table, run, zeroed
from stockfih.engine.match import OPENINGS
from stockfih.engine.weights import DEFAULT_WEIGHTS


def test_terms_cover_every_weight_but_version():
    assert "version" not in TERMS
    assert "passed_cp" in TERMS
    assert len(TERMS) == len(set(TERMS)) == 9


@pytest.mark.parametrize("term", TERMS)
def test_zeroed_changes_only_that_term(term):
    w = zeroed(DEFAULT_WEIGHTS, term)
    assert w.version == f"no-{term}"
    zero = (0,) * 8 if term == "passed_cp" else 0
    assert getattr(w, term) == zero
    for other in TERMS:
        if other != term:
            assert getattr(w, other) == getattr(DEFAULT_WEIGHTS, other)


def test_zeroed_unknown_term():
    with pytest.raises(ValueError):
        zeroed(DEFAULT_WEIGHTS, "nope")


def test_run_rejects_bad_input():
    with pytest.raises(ValueError):
        run(DEFAULT_WEIGHTS, depth=0)
    with pytest.raises(ValueError):
        run(DEFAULT_WEIGHTS, repeats=0)
    with pytest.raises(ValueError):
        run(DEFAULT_WEIGHTS, workers=0)
    with pytest.raises(ValueError):
        run(DEFAULT_WEIGHTS, terms=("nope",))


def _tiny(**extra):
    return run(
        DEFAULT_WEIGHTS,
        depth=1,
        terms=("move_cp", "passed_cp"),
        openings=OPENINGS[:1],
        max_plies=6,
        **extra,
    )


def test_run_small_match_and_table():
    seen = []
    rows = _tiny(on_row=seen.append)
    assert [r.term for r in rows] == ["move_cp", "passed_cp"] == [r.term for r in seen]
    assert all(r.summary.games == 2 for r in rows)
    table = format_table(rows)
    assert "move_cp" in table and "passed_cp" in table


def _counts(rows):
    return [(r.term, r.summary.wins, r.summary.draws, r.summary.losses) for r in rows]


def test_seed_is_reproducible():
    assert _counts(_tiny(seed=7)) == _counts(_tiny(seed=7))


def test_parallel_matches_sequential_with_seed():
    assert _counts(_tiny(seed=7, workers=2)) == _counts(_tiny(seed=7, workers=1))
