# Measures how noisy a match is: StockFih plays an identical copy of itself several times, so
# any score away from 50% is luck. Run from the project root:
#   uv run python scripts\noise.py --matches 6 --depth 1          (quick timing run)
#   uv run python scripts\noise.py --matches 10 --depth 2 --repeats 3 --min-score 0.625
# If identical engines often pass the bar, a tune.py "KEPT" proves little. Raise --repeats
# (more games per match) or --min-score until they rarely do. This is NOT an ELO.
# Every match is also appended to the training log (--log), see scripts\history.py.
import argparse
import sys
from pathlib import Path

from stockfih.engine import training_log
from stockfih.engine.match import OPENINGS
from stockfih.engine.tuning import MIN_SCORE, default_workers, measure_noise
from stockfih.engine.weights import DEFAULT_WEIGHTS, load_weights


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="StockFih match noise: identical engines, repeated.")
    parser.add_argument("--matches", type=int, default=10)
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument("--openings", type=int, default=len(OPENINGS), help="how many openings (2 games each)")
    parser.add_argument("--repeats", type=int, default=1, help="times the openings are played per match")
    parser.add_argument("--max-plies", type=int, default=200)
    parser.add_argument("--workers", type=int, default=default_workers(), help="games played in parallel (default: cores minus one)")
    parser.add_argument("--min-score", type=float, default=MIN_SCORE, help="the bar to check against")
    parser.add_argument("--start", help="weights JSON file (default: built-in)")
    parser.add_argument("--log", default=str(training_log.DEFAULT_PATH), help="training log file")
    args = parser.parse_args(argv)
    if args.matches < 1 or args.depth < 1 or args.repeats < 1 or args.workers < 1:
        parser.error("matches, depth, repeats and workers must be at least 1")
    if not 0 < args.min_score <= 1:
        parser.error("min-score must be above 0 and at most 1")
    if not 1 <= args.openings <= len(OPENINGS):
        parser.error(f"openings must be 1 to {len(OPENINGS)}")
    try:
        weights = load_weights(args.start) if args.start else DEFAULT_WEIGHTS
    except ValueError as error:
        parser.error(str(error))
    openings = OPENINGS[: args.openings] * args.repeats
    games = 2 * len(openings)
    run = training_log.new_run_id()
    conditions = {
        "depth": args.depth,
        "openings": args.openings,
        "repeats": args.repeats,
        "games": games,
        "max_plies": args.max_plies,
        "workers": args.workers,
    }
    log_path = Path(args.log)
    count = 0

    def show(score: float) -> None:
        nonlocal count
        count += 1
        print(f"match {count:>3}  score {score:.1%}", flush=True)
        try:
            training_log.append(
                log_path, training_log.make_record("noise_match", run, conditions, weights, score=score)
            )
        except OSError as error:  # a log problem must not stop a long run
            print(f"Could not write the log: {error}", file=sys.stderr)

    scores = measure_noise(weights, args.matches, args.depth, openings, args.max_plies, show, args.workers)
    passed = sum(s >= args.min_score for s in scores)
    print(f"\n{games} games per match, {len(scores)} matches, {args.workers} worker(s). Identical engines.")
    print(f"lowest {min(scores):.1%}  highest {max(scores):.1%}  mean {sum(scores) / len(scores):.1%}")
    print(f"{passed} of {len(scores)} matches reached the {args.min_score:.1%} bar by luck alone.")
    print("Few matches = a rough guide only. This is not an ELO.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
