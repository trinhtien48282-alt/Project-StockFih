# Times the ablation at several worker counts under IDENTICAL conditions. Run from the project root:
#   uv run python scripts\bench_ablate.py
#   uv run python scripts\bench_ablate.py --workers 1 4 8 --runs 3
# Every run uses the same seed, so the tables must match for every worker count; the last column
# checks that. Close other programs first (and do not run pytest at the same time).
# CPU use and memory are not measured here: watch Task Manager (Details tab, python.exe) while it runs.
import argparse
import statistics
import sys
import time

from stockfih.engine.ablation import TERMS, run
from stockfih.engine.match import OPENINGS
from stockfih.engine.weights import DEFAULT_WEIGHTS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ablation speed by worker count.")
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 6, 8])
    parser.add_argument("--runs", type=int, default=2, help="repeats per worker count; median is shown")
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument("--terms", type=int, default=3, help="how many terms (first N of the 8)")
    parser.add_argument("--openings", type=int, default=len(OPENINGS))
    parser.add_argument("--max-plies", type=int, default=60)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args(argv)
    if min(args.workers) < 1 or args.runs < 1 or args.depth < 1 or not 1 <= args.terms <= len(TERMS):
        parser.error("bad value")
    if not 1 <= args.openings <= len(OPENINGS):
        parser.error(f"openings must be 1 to {len(OPENINGS)}")
    terms = TERMS[: args.terms]
    reference = None
    table = []
    for workers in args.workers:
        times, same = [], True
        for _ in range(args.runs):
            start = time.perf_counter()
            rows = run(
                DEFAULT_WEIGHTS,
                depth=args.depth,
                terms=terms,
                openings=OPENINGS[: args.openings],
                max_plies=args.max_plies,
                workers=workers,
                seed=args.seed,
            )
            times.append(time.perf_counter() - start)
            result = [(r.term, r.summary.wins, r.summary.draws, r.summary.losses) for r in rows]
            reference = reference or result
            same = same and result == reference
        games = sum(r.summary.games for r in rows)
        table.append((workers, statistics.median(times), min(times), games, same))
        print(f"workers {workers}: median {table[-1][1]:.1f} s", flush=True)

    base = next((t[1] for t in table if t[0] == 1), None)
    print(f"\n{'Workers':>7}{'Median s':>10}{'Best s':>9}{'Games/s':>9}{'Speedup':>9}  Same results")
    for workers, median, best, games, same in table:
        speed = "-" if base is None else f"{base / median:.2f}x"
        print(f"{workers:>7}{median:>10.1f}{best:>9.1f}{games / median:>9.2f}{speed:>9}  {'yes' if same else 'NO'}")
    print(f"\n{len(terms)} term(s), depth {args.depth}, {games} games per run, {args.runs} run(s) each.")
    return 0


if __name__ == "__main__":  # required on Windows: workers re-import this file
    sys.exit(main())
