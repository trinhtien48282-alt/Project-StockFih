import chess
import pytest

from stockfih.engine.stockfih import StockFihEngine
from stockfih.personality.events import EventKind
from stockfih.review.game_review import (
    MoveReview,
    ReviewCancelled,
    format_report,
    review_game,
    summarize,
)


def _engine() -> StockFihEngine:
    return StockFihEngine(depth=2, seed=1)


def _moves(*ucis: str) -> list[chess.Move]:
    return [chess.Move.from_uci(u) for u in ucis]


FOOL = _moves("f2f3", "e7e5", "g2g4", "d8h4")  # Fool's mate: 2.g4 is a blunder, Qh4# ends it


def test_fools_mate_blunder_and_end():
    reviews = review_game(chess.Board(), FOOL, _engine())
    assert [r.san for r in reviews] == ["f3", "e5", "g4", "Qh4#"]
    assert reviews[2].kind == EventKind.BLUNDER
    assert reviews[3].after_cp is None  # the game ended: nothing to measure
    assert reviews[3].kind is None
    assert summarize(reviews)[chess.WHITE].blunders >= 1


def test_labels_and_colors():
    reviews = review_game(chess.Board(), FOOL[:2], _engine())
    assert [r.label for r in reviews] == ["1.", "1..."]
    assert [r.color for r in reviews] == [chess.WHITE, chess.BLACK]
    assert [r.ply for r in reviews] == [1, 2]


def test_start_board_is_unchanged():
    board = chess.Board()
    review_game(board, FOOL[:2], _engine())
    assert board.fen() == chess.STARTING_FEN


def test_no_moves_gives_no_reviews():
    assert review_game(chess.Board(), [], _engine()) == []


def test_illegal_move_raises():
    with pytest.raises(ValueError):
        review_game(chess.Board(), _moves("e2e5"), _engine())


def test_progress_counts_positions():
    seen = []
    review_game(chess.Board(), FOOL[:2], _engine(), on_progress=lambda d, t: seen.append((d, t)))
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_cancel():
    with pytest.raises(ReviewCancelled):
        review_game(chess.Board(), FOOL, _engine(), should_stop=lambda: True)


def _r(color, kind, loss) -> MoveReview:
    return MoveReview(1, "1.", "e4", color, 0, "e4", kind, loss)


def test_summary_counts_and_average():
    s = summarize(
        [
            _r(chess.WHITE, EventKind.MISTAKE, 100),
            _r(chess.WHITE, EventKind.BLUNDER, 300),
            _r(chess.WHITE, None, None),  # unmeasured: not in the average
            _r(chess.BLACK, None, 0),
        ]
    )
    white, black = s[chess.WHITE], s[chess.BLACK]
    assert (white.moves, white.mistakes, white.blunders, white.measured) == (3, 1, 1, 2)
    assert white.avg_loss == 200
    assert black.avg_loss == 0 and black.measured == 1


def test_summary_with_no_measures():
    assert summarize([_r(chess.WHITE, None, None)])[chess.WHITE].avg_loss is None


def test_report_text():
    text = format_report(review_game(chess.Board(), FOOL, _engine()), depth=2)
    assert "Blunder" in text and "g4" in text
    assert "Not a rating" in text
    assert "White:" in text and "Black:" in text
