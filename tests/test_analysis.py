import chess
import pytest
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from stockfih.engine.analysis import analyze, bar_fraction, describe, format_eval
from stockfih.engine.stockfih import MATE_BOUND, StockFihEngine
from stockfih.ui.analyzer import Analyzer


def _engine() -> StockFihEngine:
    return StockFihEngine(depth=2, seed=1)


def test_start_position():
    board = chess.Board()
    result = analyze(_engine(), board)
    assert result.fen == board.fen()
    assert board.fen() == chess.STARTING_FEN  # left unchanged
    assert board.parse_san(result.best_san) in board.legal_moves
    assert result.depth >= 1 and result.nodes > 0
    assert abs(result.white_cp) < 200
    assert result.mate_moves is None


def test_black_to_move_score_is_white_view():
    # Black is a queen up: White's view is clearly negative.
    result = analyze(_engine(), chess.Board("q3k3/8/8/8/8/8/8/4K3 b - - 0 1"))
    assert result.white_cp < -500


def test_white_mates_in_one():
    result = analyze(_engine(), chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"))
    assert result.white_cp >= MATE_BOUND
    assert result.mate_moves == 1
    assert result.best_san == "Ra8#"
    assert format_eval(result.white_cp) == "M1"


def test_black_mates_in_one():
    result = analyze(_engine(), chess.Board("6k1/8/8/8/8/8/5PPP/r5K1 b - - 0 1"))
    assert result.mate_moves == -1
    assert format_eval(result.white_cp) == "-M1"
    assert bar_fraction(result.white_cp) == 0.0


def test_game_over_raises():
    with pytest.raises(ValueError):
        analyze(_engine(), chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1"))  # stalemate


def test_format_eval():
    assert format_eval(35) == "+0.35"
    assert format_eval(-120) == "-1.20"
    assert format_eval(0) == "+0.00"


def test_bar_fraction():
    assert bar_fraction(0) == 0.5
    assert bar_fraction(500) == 0.75
    assert bar_fraction(-500) == 0.25
    assert bar_fraction(5000) == 1.0  # clamped, not mate
    assert bar_fraction(-5000) == 0.0
    assert bar_fraction(MATE_BOUND) == 1.0
    assert bar_fraction(-MATE_BOUND) == 0.0


def test_describe_has_the_numbers():
    result = analyze(_engine(), chess.Board())
    text = describe(result)
    assert f"Best move: {result.best_san}" in text
    assert f"Depth: {result.depth}" in text
    assert f"Nodes: {result.nodes:,}" in text
    assert "Not a rating" in text


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def _first_result(analyzer: Analyzer, timeout_ms: int = 30000):
    got = []
    loop = QEventLoop()
    analyzer.result_ready.connect(lambda r: (got.append(r), loop.quit()))
    analyzer.failed.connect(lambda m: (got.append(m), loop.quit()))
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    return got[0] if got else None


def test_analyzer_returns_result(app):
    analyzer = Analyzer(depth=2, seconds=None)
    board = chess.Board()
    assert analyzer.request(board) is True
    assert analyzer.request(board) is False  # same position: nothing new asked
    result = _first_result(analyzer)
    analyzer.shutdown()
    assert result is not None and result.fen == board.fen()


def test_analyzer_drops_stale_request(app):
    analyzer = Analyzer(depth=2, seconds=None)
    first, second = chess.Board(), chess.Board()
    second.push_san("e4")
    analyzer.request(first)
    analyzer.request(second)
    result = _first_result(analyzer)
    analyzer.shutdown()
    assert result is not None and result.fen == second.fen()


def test_analyzer_cancel_drops_answer(app):
    analyzer = Analyzer(depth=1, seconds=None)
    analyzer.request(chess.Board())
    analyzer.cancel()
    assert _first_result(analyzer, timeout_ms=1500) is None
    analyzer.shutdown()


def _wait_for(signal, timeout_ms: int = 30000):
    got = []
    loop = QEventLoop()
    signal.connect(lambda value: (got.append(value), loop.quit()))
    QTimer.singleShot(timeout_ms, loop.quit)
    return got, loop


def test_analyzer_ensure_then_request_is_served_from_cache(app):
    analyzer = Analyzer(depth=1, seconds=None)
    board = chess.Board()
    got, loop = _wait_for(analyzer.evaluated)
    analyzer.ensure(board)
    loop.exec()
    assert got and analyzer.cached(board.fen()) == got[0]
    assert analyzer.request(board) is True
    result = _first_result(analyzer, timeout_ms=5000)
    analyzer.shutdown()
    assert result == got[0]


def test_analyzer_marks_failed_position_lost(app):
    analyzer = Analyzer(depth=1, seconds=None)
    board = chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")  # stalemate: nothing to search
    got, loop = _wait_for(analyzer.analysis_lost)
    analyzer.ensure(board)
    loop.exec()
    analyzer.shutdown()
    assert got == [board.fen()]
    assert analyzer.is_lost(board.fen())
    assert analyzer.cached(board.fen()) is None
