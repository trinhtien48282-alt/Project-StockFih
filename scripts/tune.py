# Tunes StockFih's evaluation weights by self-play. Run from the project root:
#   uv run python scripts\tune.py --iterations 3 --depth 1        (quick timing run)
#   uv run python scripts\tune.py --iterations 20 --depth 2 --seed 1
# Every kept change is written to --out at once, so Ctrl+C loses nothing already kept.
# The result is a comparison between weight sets over a few games. It is NOT an ELO.
import argparse
import random
import sys
from pathlib import Path

from stockfih.engine.match import OPENINGS, play_match, summarize
from stockfih.engine.stockfih import StockFihEngine
from stockfih.engine.tuning import MIN_SCORE, TuneStep, tune
from stockfih.engine.weights import DEFAULT_WEIGHTS, load_weights


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="StockFih weight tuning by self-play.")
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument("--step", type=int, default=2, help="size of each change, centipawns")
    parser.add_argument("--min-score", type=float, default=MIN_SCORE, help="score a change needs to be kept")
    parser.add_argument("--openings", type=int, default=len(OPENINGS), help="how many openings (2 games each)")
    parser.add_argument("--max-plies", type=int, default=200)
    parser.add_argument("--seed", type=int, help="repeatable choice of which weight to change")
    parser.add_argument("--start", help="weights JSON file to start from (default: built-in)")
    parser.add_argument("--out", default="weights/tuned.json", help="where the best weights are written")
    args = parser.parse_args(argv)
    if args.iterations < 1 or args.depth < 1 or args.step < 1:
        parser.error("iterations, depth and step must be at least 1")
    if not 0 < args.min_score <= 1:
        parser.error("min-score must be above 0 and at most 1")
    if not 1 <= args.openings <= len(OPENINGS):
        parser.error(f"openings must be 1 to {len(OPENINGS)}")
    try:
        base = load_weights(args.start) if args.start else DEFAULT_WEIGHTS
    except ValueError as error:
        parser.error(str(error))
    out = Path(args.out)

    def show(step: TuneStep) -> None:
        s = step.summary
        verdict = "KEPT" if step.accepted else "dropped"
        print(
            f"round {step.iteration:>3}  {step.change:<24} +{s.wins} ={s.draws} -{s.losses}  "
            f"score {s.score:.1%}  {verdict}",
            flush=True,
        )
        if step.accepted:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(step.weights.to_json(), encoding="utf-8")

    best, steps = tune(
        base,
        args.iterations,
        depth=args.depth,
        step=args.step,
        min_score=args.min_score,
        openings=OPENINGS[: args.openings],
        max_plies=args.max_plies,
        rng=random.Random(args.seed),
        on_step=show,
    )
    kept = sum(s.accepted for s in steps)
    print(f"\n{kept} of {len(steps)} changes kept. Best weights: {best.version}")
    if best is base:
        print("Nothing beat the start weights, so nothing was written.")
        return 0
    print(f"Written to {out}. Checking them once against the start weights:")
    results = play_match(
        lambda: StockFihEngine(depth=args.depth, weights=best),
        lambda: StockFihEngine(depth=args.depth, weights=base),
        OPENINGS[: args.openings],
        args.max_plies,
    )
    s = summarize(results)
    print(f"best vs start: +{s.wins} ={s.draws} -{s.losses}  score {s.score:.1%} over {s.games} games")
    print("Few games = noisy. A kept change is a hint, not proof, and this is not an ELO.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
