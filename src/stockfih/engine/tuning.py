import os
import random
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, fields, replace
from functools import partial

from stockfih.engine.match import MAX_PLIES, OPENINGS, MatchSummary, play_match, summarize
from stockfih.engine.stockfih import StockFihEngine
from stockfih.engine.weights import MAX_WEIGHT, EvalWeights

# Weight tuning by self-play (Phase 14.2): a hill climb. Each round changes ONE weight of the
# current best by a small step, plays the changed engine (A) against the current best (B), and
# keeps the change only if A scored at least `min_score`. Same depth for both, so only the
# weights differ. No GUI and no personality imports; it never touches the app's own engine.
#
# Honest limits:
#   * A match is a handful of games, so a result is noisy. Keeping a change means "it scored
#     well in this match", not "it is stronger". Lucky changes get kept (winner's curse), so
#     scripts/tune.py ends with one more match of the final weights against the start weights.
#   * No ELO comes from this. It compares two weight sets and nothing else.
# shortcut: one weight per round, fixed step. Upgrade (SPSA, more games per round) only if this
# proves too noisy to be useful.
#
# Speed (Phase 14.3): the games of a match are independent, so `workers` > 1 plays them in
# parallel in separate processes (Python threads would share one core). The pool lives for the
# whole run, because starting processes is slow on Windows. Engines use no clock (depth only),
# so parallel games give the same kind of results as serial ones.

MIN_SCORE = 0.625  # 5 of 8 points over a full match
SCALARS = tuple(f.name for f in fields(EvalWeights) if f.name not in ("version", "passed_cp"))
PASSED_INDEXES = range(1, 7)  # index 0 and 7 are never used: a pawn is never on its own back rank or the last


def default_workers() -> int:
    # Leave one core for the rest of the PC. cpu_count counts hyper-threads too.
    return max(1, (os.cpu_count() or 2) - 1)


def worker_pool(workers: int):
    # Use as `with worker_pool(n) as executor:`. executor is None (serial) when workers is 1.
    # ValueError for workers < 1.
    if workers < 1:
        raise ValueError("Workers must be at least 1.")
    return ProcessPoolExecutor(workers) if workers > 1 else nullcontext()


@dataclass(frozen=True)
class TuneStep:
    iteration: int
    change: str  # for example "move_cp: 2 to 4"
    weights: EvalWeights  # the candidate, kept or not
    summary: MatchSummary  # candidate (A) against the best before this round (B)
    accepted: bool


def _move(value: int, step: int, rng: random.Random) -> int:
    # Up or down by `step`, kept inside 0..MAX_WEIGHT. If that direction is blocked, go the
    # other way, so the value always changes.
    sign = rng.choice((-1, 1))
    new = min(MAX_WEIGHT, max(0, value + sign * step))
    return new if new != value else min(MAX_WEIGHT, max(0, value - sign * step))


def mutate(
    weights: EvalWeights, rng: random.Random, step: int, version: str
) -> tuple[EvalWeights, str]:
    # A copy of `weights` with exactly one number changed, plus a short description of it.
    if step < 1:
        raise ValueError("Step must be at least 1.")
    target = rng.choice([*SCALARS, *(("passed_cp", i) for i in PASSED_INDEXES)])
    if isinstance(target, str):
        old = getattr(weights, target)
        new = _move(old, step, rng)
        return replace(weights, version=version, **{target: new}), f"{target}: {old} to {new}"
    _name, index = target
    table = list(weights.passed_cp)
    old = table[index]
    table[index] = _move(old, step, rng)
    return (
        replace(weights, version=version, passed_cp=tuple(table)),
        f"passed_cp[{index}]: {old} to {table[index]}",
    )


def tune(
    base: EvalWeights,
    iterations: int,
    depth: int = 2,
    step: int = 2,
    min_score: float = MIN_SCORE,
    openings: tuple[tuple[str, ...], ...] = OPENINGS,
    max_plies: int = MAX_PLIES,
    rng: random.Random | None = None,
    on_step: Callable[[TuneStep], None] | None = None,
    workers: int = 1,
) -> tuple[EvalWeights, list[TuneStep]]:
    # Returns (best weights, every round). `base` itself is returned when nothing was kept.
    # ValueError for iterations < 1, step < 1, workers < 1 or min_score outside (0, 1].
    if iterations < 1:
        raise ValueError("Iterations must be at least 1.")
    if step < 1:
        raise ValueError("Step must be at least 1.")
    if not 0 < min_score <= 1:
        raise ValueError("Minimum score must be above 0 and at most 1.")
    rng = rng or random.Random()
    best = base
    steps: list[TuneStep] = []
    with worker_pool(workers) as executor:
        for i in range(1, iterations + 1):
            candidate, change = mutate(best, rng, step, f"tune-{i}")
            results = play_match(
                partial(StockFihEngine, depth=depth, weights=candidate),
                partial(StockFihEngine, depth=depth, weights=best),
                openings,
                max_plies,
                executor=executor,
            )
            summary = summarize(results)
            accepted = summary.score is not None and summary.score >= min_score
            record = TuneStep(i, change, candidate, summary, accepted)
            steps.append(record)
            if accepted:
                best = candidate
            if on_step is not None:
                on_step(record)
    return best, steps


def measure_noise(
    weights: EvalWeights,
    matches: int,
    depth: int = 2,
    openings: tuple[tuple[str, ...], ...] = OPENINGS,
    max_plies: int = MAX_PLIES,
    on_match: Callable[[float], None] | None = None,
    workers: int = 1,
) -> list[float]:
    # Plays `weights` against ITSELF `matches` times and returns A's score of each match. Both
    # sides are identical, so every score away from 0.5 is luck. This shows how often the bar
    # `min_score` of tune() would keep a change that did nothing (Phase 14.3).
    # ValueError for matches < 1, workers < 1 or no openings.
    if matches < 1:
        raise ValueError("Matches must be at least 1.")
    if not openings:
        raise ValueError("Need at least one opening.")
    scores: list[float] = []
    with worker_pool(workers) as executor:
        for _ in range(matches):
            results = play_match(
                partial(StockFihEngine, depth=depth, weights=weights),
                partial(StockFihEngine, depth=depth, weights=weights),
                openings,
                max_plies,
                executor=executor,
            )
            score = summarize(results).score
            scores.append(score)
            if on_match is not None:
                on_match(score)
    return scores
