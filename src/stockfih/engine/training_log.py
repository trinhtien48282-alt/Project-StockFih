import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from stockfih.engine.match import MatchSummary
from stockfih.engine.weights import EvalWeights

# Persistent training data (Phase 14.4): one JSON object per line (JSON Lines) in a plain text
# file. Each row says what was played and under which conditions, and carries the FULL weights
# it is about, because version labels like "tune-2" restart in every run. Rows are only
# appended, so Ctrl+C or a crash loses at most the row being written. No GUI and no personality
# imports. The file is read back as external data: bad lines are skipped, never fatal.
# Nothing here is a rating. A row records a match result, nothing more.
# shortcut: one file, no rotation and no index. Upgrade (SQLite, per-run files) when it is big
# enough to be slow to read.

DEFAULT_PATH = Path("training") / "log.jsonl"
KINDS = ("tune_round", "final_check", "noise_match", "ablation")


def new_run_id() -> str:
    # One id per script run, so rows can be grouped. UTC, sortable.
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def make_record(
    kind: str,
    run: str,
    conditions: dict,
    weights: EvalWeights,
    *,
    score: float | None,
    summary: MatchSummary | None = None,
    against: EvalWeights | None = None,
    change: str = "",
    accepted: bool | None = None,
) -> dict:
    # `weights` is the engine being measured (A), `against` the opponent when it differs.
    # `summary` gives the win/draw/loss counts when the caller has them (noise matches only
    # report a score). `accepted` is for tuning rounds, None elsewhere.
    # ValueError for an unknown kind.
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}.")
    return {
        "run": run,
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": kind,
        "conditions": dict(conditions),
        "weights": asdict(weights),
        "against": asdict(against) if against is not None else None,
        "change": change,
        "wins": summary.wins if summary else None,
        "draws": summary.draws if summary else None,
        "losses": summary.losses if summary else None,
        "adjudicated": summary.adjudicated if summary else None,
        "score": score,
        "accepted": accepted,
    }


def append(path: Path | str, record: dict) -> None:
    # OSError if the file cannot be written; callers decide whether that stops the run.
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, sort_keys=True) + "\n")  # no indent: one row, one line


def read_records(path: Path | str) -> list[dict]:
    # Oldest first. A missing file is an empty log. Blank, unreadable or non-object lines are
    # skipped.
    try:
        text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return []
    records = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            records.append(row)
    return records


def format_table(records: list[dict]) -> str:
    # Rows come from a file, so every value is checked before it is shown.
    header = f"{'Time':<20}{'Kind':<13}{'Weights':<12}{'Change':<26}{'Score':>7}{'Games':>6}  Kept"
    lines = [header, "-" * len(header)]
    for r in records:
        weights = r.get("weights")
        version = weights.get("version") if isinstance(weights, dict) else None
        score = r.get("score")
        counts = [r.get(k) for k in ("wins", "draws", "losses")]
        games = sum(counts) if all(isinstance(c, int) for c in counts) else None
        accepted = r.get("accepted")
        kept = "yes" if accepted is True else "no" if accepted is False else "-"
        lines.append(
            f"{str(r.get('time', ''))[:19]:<20}{str(r.get('kind', '?'))[:12]:<13}"
            f"{str(version or '?')[:11]:<12}{str(r.get('change') or '')[:25]:<26}"
            f"{f'{score:.1%}' if isinstance(score, (int, float)) and not isinstance(score, bool) else '-':>7}"
            f"{games if games is not None else '-':>6}  {kept}"
        )
    return "\n".join(lines)
