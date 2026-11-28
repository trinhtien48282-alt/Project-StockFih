import random
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, replace

from stockfih.engine import training_log
from stockfih.engine.match import (
    MAX_PLIES,
    OPENINGS,
    GameResult,
    MatchSummary,
    _opening_board,  # private helper of match.py, reused so openings are set up identically
    play_game,
    summarize,
)
from stockfih.engine.stockfih import StockFihEngine
from stockfih.engine.tuning import SCALARS
from stockfih.engine.weights import EvalWeights

# Weight ablation (Phase 14.5): set ONE weight to 0, play that engine (A) against the full
# weights (B) at the same depth, and see how much A loses. A low score means the engine leans
# on that term; a score near 50% means the term barely matters at this depth.
# Honest limits: a match is a handful of games, so a result is noisy (see scripts/noise.py for
# the size of that noise). This compares weight sets only. No ELO comes from it.
#
# Parallel design: every game is one task (term x repeat x opening x colour). One process pool
# serves the whole run and hands tasks out one at a time, so a long game never leaves other
# workers idle. The engine itself is single-threaded, so there is no nested parallelism.
# Results are stored by task key and sorted before scoring: completion order cannot change them.
# With a seed, every game gets its own derived engine seeds, so workers=1 and workers=N give
# identical tables. Without a seed, tie-breaks are random as before.

TERMS = (*SCALARS, "passed_cp")


@dataclass(frozen=True)
class AblationRow:
    term: str
    base_value: object  # the base weight that was zeroed (int, or the passed_cp tuple)
    summary: MatchSummary  # zeroed engine (A) against the base (B)


def zeroed(base: EvalWeights, term: str) -> EvalWeights:
    # A copy of `base` with one term set to 0 (passed_cp: all 8 numbers). ValueError if unknown.
    if term not in TERMS:
        raise ValueError(f"Unknown weight: {term!r}. Choose from {TERMS}.")
    value = (0,) * 8 if term == "passed_cp" else 0
    return replace(base, version=f"no-{term}", **{term: value})


def _seeds(seed: int | None, term: int, repeat: int, opening: int, a_white: bool):
    # Engine seeds for one game. None stays None (random tie-breaks, original behaviour).
    if seed is None:
        return None, None
    rng = random.Random(f"{seed}/{term}/{repeat}/{opening}/{int(a_white)}")  # str seed: stable
    return rng.randrange(2**31), rng.randrange(2**31)


def _play_one(task: tuple) -> tuple[int, int, int, bool, GameResult]:
    # Top-level (picklable) so Windows "spawn" workers can import it. Fresh engines per game,
    # exactly like play_match, so no transposition table carries over.
    ti, rep, oi, a_white, line, depth, a_weights, b_weights, max_plies, seeds = task
    a = StockFihEngine(depth=depth, weights=a_weights, seed=seeds[0])
    b = StockFihEngine(depth=depth, weights=b_weights, seed=seeds[1])
    white, black = (a, b) if a_white else (b, a)
    result, plies, adjudicated = play_game(white, black, _opening_board(line), max_plies)
    return ti, rep, oi, a_white, GameResult(oi, a_white, result, plies, adjudicated)


def run(
    base: EvalWeights,
    depth: int = 2,
    terms: tuple[str, ...] = TERMS,
    repeats: int = 1,
    openings: tuple[tuple[str, ...], ...] = OPENINGS,
    max_plies: int = MAX_PLIES,
    on_row: Callable[[AblationRow], None] | None = None,
    workers: int = 1,
    seed: int | None = None,
) -> list[AblationRow]:
    # ValueError for depth, repeats or workers < 1, or an unknown term (checked before any
    # game). Rows come back in the order of `terms`; on_row fires as each term finishes.
    # workers=1 runs in this process (no pool). Call with workers > 1 only from code guarded
    # by `if __name__ == "__main__":` (Windows starts workers by importing the main module).
    if depth < 1 or repeats < 1 or workers < 1:
        raise ValueError("Depth, repeats and workers must be at least 1.")
    variants = [(term, zeroed(base, term)) for term in terms]
    tasks = [
        (ti, rep, oi, a_white, line, depth, weights, base, max_plies, _seeds(seed, ti, rep, oi, a_white))
        for ti, (_term, weights) in enumerate(variants)
        for rep in range(repeats)
        for oi, line in enumerate(openings)
        for a_white in (True, False)
    ]
    per_term = repeats * len(openings) * 2
    pending: dict[int, list] = {ti: [] for ti in range(len(variants))}
    rows: dict[int, AblationRow] = {}

    def handle(item: tuple) -> None:
        ti, rep, oi, a_white, game = item
        pending[ti].append(((rep, oi, not a_white), game))
        if len(pending[ti]) == per_term:
            games = [g for _key, g in sorted(pending[ti], key=lambda x: x[0])]
            term = variants[ti][0]
            rows[ti] = AblationRow(term, getattr(base, term), summarize(games))
            if on_row is not None:
                on_row(rows[ti])

    if workers == 1:
        for task in tasks:
            handle(_play_one(task))
    else:
        pool = ProcessPoolExecutor(max_workers=workers)
        try:
            futures = [pool.submit(_play_one, task) for task in tasks]
            for future in as_completed(futures):
                handle(future.result())
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        pool.shutdown()
    return [rows[ti] for ti in range(len(variants))]


def format_table(rows: list[AblationRow]) -> str:
    header = f"{'Zeroed term':<14}{'Was':>22}{'W':>4}{'D':>4}{'L':>4}{'Score':>8}"
    lines = [header, "-" * len(header)]
    for r in rows:
        s = r.summary
        score = "-" if s.score is None else f"{s.score:.1%}"
        was = str(list(r.base_value)) if isinstance(r.base_value, tuple) else str(r.base_value)
        lines.append(f"{r.term:<14}{was:>22}{s.wins:>4}{s.draws:>4}{s.losses:>4}{score:>8}")
    return "\n".join(lines)


def log_record(row: AblationRow, base: EvalWeights, run: str, conditions: dict) -> dict:
    # One training-log row (Phase 14.4 format) for a finished term: the zeroed weights (A)
    # against the base (B).
    was = "all" if isinstance(row.base_value, tuple) else row.base_value
    return training_log.make_record(
        "ablation",
        run,
        conditions,
        zeroed(base, row.term),
        score=row.summary.score,
        summary=row.summary,
        against=base,
        change=f"{row.term}: {was} to 0",
    )
