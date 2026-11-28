# Zeroes one evaluation weight at a time and plays it against the full weights.
# Run from the project root:
#   uv run python scripts\ablate.py --depth 1 --openings 1        (quick timing run)
#   uv run python scripts\ablate.py --depth 2 --repeats 3 --workers 4
#   uv run python scripts\ablate.py --terms move_cp shield_cp --start weights\tuned.json --seed 1
# Low score = the engine leans on that term. Few games = noisy. This is NOT an ELO.
# --workers: game processes. Default 4 (= physical cores). Do not run pytest at the same time.
# Every finished term is also appended to the training log (--log), see scripts\history.py.
import argparse
import os
import sys
import time
from pathlib import Path

from stockfih.engine import training_log
from stockfih.engine.ablation import TERMS, AblationRow, format_table, log_record, run
from stockfih.engine.match import OPENINGS
from stockfih.engine.weights import DEFAULT_WEIGHTS, load_weights


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="StockFih weight ablation by self-play.")
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument("--repeats", type=int, default=1, help="matches per term (more = less noise)")
    parser.add_argument("--openings", type=int, default=len(OPENINGS), help="how many openings (2 games each)")
    parser.add_argument("--max-plies", type=int, default=200)
    parser.add_argument("--terms", nargs="+", choices=TERMS, default=list(TERMS))
    parser.add_argument("--start", help="weights JSON file to use as the base (default: built-in)")
    parser.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--seed", type=int, help="repeatable games (same table for any --workers)")
    parser.add_argument("--log", default=str(training_log.DEFAULT_PATH), help="training log file")
    args = parser.parse_args(argv)
    if args.depth < 1 or args.repeats < 1 or args.workers < 1:
        parser.error("depth, repeats and workers must be at least 1")
    if not 1 <= args.openings <= len(OPENINGS):
        parser.error(f"openings must be 1 to {len(OPENINGS)}")
    try:
        base = load_weights(args.start) if args.start else DEFAULT_WEIGHTS
    except ValueError as error:
        parser.error(str(error))

    log_path = Path(args.log)
    run_id = training_log.new_run_id()
    conditions = {
        "depth": args.depth,
        "openings": args.openings,
        "repeats": args.repeats,
        "games": 2 * args.openings * args.repeats,  # per term
        "max_plies": args.max_plies,
        "workers": args.workers,
        "seed": args.seed,
    }

    def show(row: AblationRow) -> None:
        s = row.summary
        print(f"{row.term:<14} +{s.wins} ={s.draws} -{s.losses}  score {s.score:.1%}", flush=True)
        try:
            training_log.append(log_path, log_record(row, base, run_id, conditions))
        except OSError as error:  # a log problem must not stop a long run
            print(f"Could not write the log: {error}", file=sys.stderr)

    start = time.perf_counter()
    rows = run(
        base,
        depth=args.depth,
        terms=tuple(args.terms),
        repeats=args.repeats,
        openings=OPENINGS[: args.openings],
        max_plies=args.max_plies,
        on_row=show,
        workers=args.workers,
        seed=args.seed,
    )
    seconds = time.perf_counter() - start
    games = sum(r.summary.games for r in rows)
    print(f"\nBase weights: {base.version}, depth {args.depth}, {args.repeats} match(es) per term.\n")
    print(format_table(rows))
    print(f"\n{games} games in {seconds:.1f} s = {games / seconds:.2f} games/s, {args.workers} worker(s).")
    print("Score is the zeroed engine's. Near 50% = barely matters. Few games = noisy. Not an ELO.")
    return 0


if __name__ == "__main__":  # required on Windows: workers re-import this file
    sys.exit(main())
