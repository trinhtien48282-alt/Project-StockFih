# Prints the training log written by tune.py and noise.py. Run from the project root:
#   uv run python scripts\history.py
#   uv run python scripts\history.py --kind tune_round --last 50
# The log is a comparison record of matches, not an ELO.
import argparse
import sys

from stockfih.engine import training_log


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="StockFih training log.")
    parser.add_argument("--log", default=str(training_log.DEFAULT_PATH), help="log file to read")
    parser.add_argument("--kind", choices=training_log.KINDS, help="only this kind of row")
    parser.add_argument("--last", type=int, default=30, help="how many of the newest rows to show")
    args = parser.parse_args(argv)
    if args.last < 1:
        parser.error("last must be at least 1")
    records = training_log.read_records(args.log)
    if args.kind:
        records = [r for r in records if r.get("kind") == args.kind]
    if not records:
        print(f"No rows in {args.log}.")
        return 0
    print(training_log.format_table(records[-args.last :]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
