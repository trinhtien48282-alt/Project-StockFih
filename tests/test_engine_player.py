import time

import chess
import pytest
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from stockfih.engine.stockfih import DIFFICULTIES
from stockfih.ui.engine_player import DEFAULT_DIFFICULTY, DIFFICULTY_NAMES, EnginePlayer

AFTER_E4 = chess.Board()
AFTER_E4.push_san("e4")
FOOLS_MATE = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def player(app):
    p = EnginePlayer()
    p.configure("Easy", 0.0, None)  # no artificial delay: tests stay fast
    yield p
    p.shutdown()


def _wait_for(signal, timeout_ms=30000):
    # Runs the event loop until `signal` fires once (or the timeout). Returns what it carried.
    loop = QEventLoop()
    got = []
    signal.connect(lambda *args: (got.append(args), loop.quit()))
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    return got


def _pause(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _drain(player):
    # Lets a search that is still running finish, then delivers any signals it queued.
    player._pool.waitForDone(30000)
    QCoreApplication.processEvents()


def test_returns_a_legal_move_and_reports_thinking(player):
    thinking = []
    player.thinking_changed.connect(thinking.append)
    board = chess.Board()
    player.request(board)
    assert player.thinking
    got = _wait_for(player.move_ready)
    assert len(got) == 1
    assert got[0][0] in board.legal_moves
    assert not player.thinking
    assert thinking == [True, False]


def test_request_does_not_change_the_callers_board(player):
    board = chess.Board()
    before = board.fen()
    player.request(board)
    _wait_for(player.move_ready)
    assert board.fen() == before


def test_cancel_drops_the_move(player):
    moves = []
    player.move_ready.connect(moves.append)
    player.request(chess.Board())
    player.cancel()
    assert not player.thinking
    _drain(player)
    assert moves == []


def test_newer_request_replaces_older(player):
    moves = []
    player.move_ready.connect(moves.append)
    player.request(chess.Board())
    player.request(AFTER_E4)  # a different position: only this one may be answered
    _wait_for(player.move_ready)
    _drain(player)
    assert len(moves) == 1
    assert moves[0] in AFTER_E4.legal_moves


def test_same_position_twice_gives_one_move(player):
    moves = []
    player.move_ready.connect(moves.append)
    board = chess.Board()
    player.request(board)
    player.request(board)
    _wait_for(player.move_ready)
    _drain(player)
    assert len(moves) == 1


def test_a_position_with_no_moves_reports_failure(player):
    thinking = []
    player.thinking_changed.connect(thinking.append)
    player.request(FOOLS_MATE)
    got = _wait_for(player.failed)
    assert len(got) == 1 and got[0][0]
    assert not player.thinking
    assert thinking == [True, False]


def test_can_ask_again_after_an_answer(player):
    player.request(chess.Board())
    _wait_for(player.move_ready)
    player.request(AFTER_E4)
    got = _wait_for(player.move_ready)
    assert got and got[0][0] in AFTER_E4.legal_moves


# --- Phase 15.2: difficulty, minimum thinking time, time limit ---


def test_difficulty_names_come_from_the_engine_presets():
    assert DIFFICULTY_NAMES == tuple(DIFFICULTIES)
    assert DEFAULT_DIFFICULTY in DIFFICULTIES


def test_configure_rejects_bad_values(player):
    with pytest.raises(ValueError):
        player.configure("Nope", 0.0, None)
    with pytest.raises(ValueError):
        player.configure("Easy", -1.0, None)
    with pytest.raises(ValueError):
        player.configure("Easy", 0.0, 0.0)


def test_settings_reach_the_engine_when_a_search_starts(player):
    player.configure("Normal", 0.0, 0.25)
    player.request(chess.Board())
    assert player._engine.depth == DIFFICULTIES["Normal"]["depth"]
    assert player._engine.time_limit == 0.25
    _wait_for(player.move_ready)


def test_no_time_limit_keeps_the_preset(player):
    player.configure("Easy", 0.0, None)
    player.request(chess.Board())
    assert player._engine.depth == DIFFICULTIES["Easy"]["depth"]
    assert player._engine.time_limit == DIFFICULTIES["Easy"]["time_limit"]
    _wait_for(player.move_ready)


def test_min_think_holds_the_move_back(player):
    player.configure("Easy", 0.6, None)
    start = time.perf_counter()
    player.request(chess.Board())
    got = _wait_for(player.move_ready)
    elapsed = time.perf_counter() - start
    assert got
    assert elapsed >= 0.5
    assert not player.thinking


def test_cancel_during_the_delay_drops_the_move(player):
    moves = []
    player.move_ready.connect(moves.append)
    player.configure("Easy", 0.6, None)
    player.request(chess.Board())
    player._pool.waitForDone(30000)  # the search is done, the move is waiting for the delay
    QCoreApplication.processEvents()
    assert player.thinking
    player.cancel()
    _pause(900)
    assert moves == []
    assert not player.thinking


def test_new_request_during_the_delay_wins(player):
    moves = []
    player.move_ready.connect(moves.append)
    player.configure("Easy", 0.5, None)
    player.request(chess.Board())
    player._pool.waitForDone(30000)
    QCoreApplication.processEvents()
    player.request(AFTER_E4)
    _wait_for(player.move_ready)
    _pause(700)
    assert len(moves) == 1
    assert moves[0] in AFTER_E4.legal_moves
