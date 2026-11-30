from collections.abc import Callable, Sequence
from dataclasses import dataclass

import chess

from stockfih.engine.analysis import Analysis, analyze, format_eval
from stockfih.engine.stockfih import StockFihEngine
from stockfih.personality.events import EventKind
from stockfih.personality.judgement import MATE_BOUND, judge

# Game review (Phase 16.1): searches every position of a game ONCE with StockFih's own engine
# and judges each move from two measured scores, using the same rule as the live commentary
# (personality/judgement.py). No GUI imports. Nothing is estimated: a move is judged only when
# both positions were measured at the same depth (or a forced mate, which is exact).
# The numbers are StockFih's evaluation. They are NOT a rating and not Chess.com's evaluation.
# shortcut: fixed depth, no per-move alternatives list yet (16.2), no export yet (16.2).

REVIEW_DEPTH = 3
KIND_NAMES = {
    EventKind.INACCURACY: "Inaccuracy",
    EventKind.MISTAKE: "Mistake",
    EventKind.BLUNDER: "Blunder",
    EventKind.MISSED_WIN: "Missed win",
}


class ReviewCancelled(Exception):
    pass


@dataclass(frozen=True)
class MoveReview:
    ply: int  # 1 = first move of the game
    label: str  # "12." for White, "12..." for Black
    san: str
    color: chess.Color  # side that moved
    after_cp: int | None  # White's view after the move; None when the game ended or was not measured
    best_san: str | None  # engine's best move in the position before this move
    kind: EventKind | None  # INACCURACY, MISTAKE, BLUNDER, MISSED_WIN, or None
    loss: int | None  # centipawns lost by the mover; None when unmeasured or a mate score is involved


@dataclass(frozen=True)
class SideSummary:
    moves: int
    inaccuracies: int
    mistakes: int
    blunders: int
    missed_wins: int
    measured: int  # moves with a measured loss
    avg_loss: float | None  # centipawns, over `measured` moves; None when there are none


def _comparable(a: Analysis, b: Analysis) -> bool:
    # Same depth is a fair comparison. A forced mate is exact at any depth.
    return a.depth == b.depth or abs(a.white_cp) >= MATE_BOUND or abs(b.white_cp) >= MATE_BOUND


def review_game(
    board: chess.Board,
    moves: Sequence[chess.Move],
    engine: StockFihEngine | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> list[MoveReview]:
    # `board` is the starting position and is left unchanged. ValueError for an illegal move.
    # on_progress(done, total) counts positions. ReviewCancelled when should_stop() turns true
    # (checked between positions; a search in progress finishes first).
    if not moves:
        return []
    engine = engine or StockFihEngine(depth=REVIEW_DEPTH)
    work = board.copy()
    total = len(moves) + 1

    def look() -> Analysis | None:
        if should_stop is not None and should_stop():
            raise ReviewCancelled
        # A finished game has no move to search. Its analysis is None, not a made-up score.
        result = None if work.outcome() is not None else analyze(engine, work)
        if on_progress is not None:
            on_progress(len(analyses) + 1, total)
        return result

    analyses: list[Analysis | None] = []
    meta: list[tuple[str, str, chess.Color]] = []  # (label, san, color) per move
    analyses.append(look())
    for move in moves:
        if move not in work.legal_moves:
            raise ValueError(f"Illegal move {move.uci()} in {work.fen()}")
        label = f"{work.fullmove_number}." if work.turn == chess.WHITE else f"{work.fullmove_number}..."
        meta.append((label, work.san(move), work.turn))
        work.push(move)
        analyses.append(look())

    reviews = []
    for i, (label, san, color) in enumerate(meta):
        a, b = analyses[i], analyses[i + 1]
        kind = loss = None
        if a is not None and b is not None and _comparable(a, b):
            sign = 1 if color == chess.WHITE else -1  # the mover's point of view
            best, played = sign * a.white_cp, sign * b.white_cp
            kind = judge(best, played)
            if abs(best) < MATE_BOUND and abs(played) < MATE_BOUND:
                loss = max(0, best - played)
        reviews.append(
            MoveReview(
                ply=i + 1,
                label=label,
                san=san,
                color=color,
                after_cp=b.white_cp if b is not None else None,
                best_san=a.best_san if a is not None else None,
                kind=kind,
                loss=loss,
            )
        )
    return reviews


def summarize(reviews: Sequence[MoveReview]) -> dict[chess.Color, SideSummary]:
    result = {}
    for color in (chess.WHITE, chess.BLACK):
        mine = [r for r in reviews if r.color == color]
        losses = [r.loss for r in mine if r.loss is not None]
        count = lambda kind: sum(r.kind == kind for r in mine)  # noqa: E731
        result[color] = SideSummary(
            moves=len(mine),
            inaccuracies=count(EventKind.INACCURACY),
            mistakes=count(EventKind.MISTAKE),
            blunders=count(EventKind.BLUNDER),
            missed_wins=count(EventKind.MISSED_WIN),
            measured=len(losses),
            avg_loss=sum(losses) / len(losses) if losses else None,
        )
    return result


def _flag(r: MoveReview) -> str:
    if r.kind is None:
        return ""
    text = KIND_NAMES[r.kind]
    if r.loss is not None:
        text += f" (-{r.loss / 100:.2f})"
    if r.best_san and r.best_san != r.san:
        text += f", best: {r.best_san}"
    return "  " + text


def format_report(reviews: Sequence[MoveReview], depth: int = REVIEW_DEPTH) -> str:
    lines = [
        f"Review by StockFih's own search, depth {depth}. Not a rating, not Chess.com's evaluation.",
        "A move is judged only when both positions were measured at the same depth.",
        "Evaluation is from White's view, after the move.",
        "",
    ]
    for r in reviews:
        after = "-" if r.after_cp is None else format_eval(r.after_cp)
        lines.append(f"{r.label:<7}{r.san:<9}{after:>7}{_flag(r)}")
    lines.append("")
    summaries = summarize(reviews)
    for color, name in ((chess.WHITE, "White"), (chess.BLACK, "Black")):
        s = summaries[color]
        avg = "n/a" if s.avg_loss is None else f"{s.avg_loss:.0f} cp over {s.measured} measured move(s)"
        lines.append(
            f"{name}: {s.moves} moves, {s.inaccuracies} inaccuracies, {s.mistakes} mistakes, "
            f"{s.blunders} blunders, {s.missed_wins} missed wins. Average loss: {avg}."
        )
    return "\n".join(lines)
