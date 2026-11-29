import random
from dataclasses import replace

import chess

from stockfih.personality.session import CommentarySession
from stockfih.personality.settings import PersonalitySettings
from stockfih.profiles.memory import Habit

# Unhinged frequency speaks on every line that exists, so these tests do not depend on luck.
PRO = PersonalitySettings(mode="professional", frequency="unhinged", alien=False, elo_personality=False)
TOXIC = replace(PRO, mode="toxic_comedian")


def _session(settings: PersonalitySettings) -> CommentarySession:
    return CommentarySession(settings, rng=random.Random(1))


def _e4() -> tuple[chess.Board, chess.Move]:
    return chess.Board(), chess.Move.from_uci("e2e4")


def _exd5() -> tuple[chess.Board, chess.Move]:
    board = chess.Board()
    board.push_san("e4")
    board.push_san("d5")
    return board, board.parse_san("exd5")


def test_blunder_is_judged_from_scores():
    board, move = _e4()
    line = _session(PRO).move_line(board, move, "player", 0, -300, None, "white", None)
    assert "blunder" in line and "e4" in line


def test_no_scores_means_no_judgement():
    board, move = _e4()
    assert _session(PRO).move_line(board, move, "player", None, None, None, "white", None) is None


def test_one_score_missing_means_no_judgement():
    board, move = _e4()
    assert _session(PRO).move_line(board, move, "player", 0, None, None, "white", None) is None


def test_black_mover_uses_black_point_of_view():
    # Black to move. White's score rises by 300: that is a blunder BY BLACK, not by White.
    board = chess.Board()
    board.push_san("e4")
    line = _session(PRO).move_line(board, chess.Move.from_uci("a7a6"), "player", 0, 300, None, "black", None)
    assert "blunder" in line


def test_capture_line_comes_from_the_board():
    board, move = _exd5()
    line = _session(PRO).move_line(board, move, "player", None, None, None, "white", None)
    assert line == "exd5 captures a pawn."


def test_checkmate_line_and_result():
    board = chess.Board()
    for san in ("f3", "e5", "g4"):
        board.push_san(san)
    line = _session(PRO).move_line(
        board, chess.Move.from_uci("d8h4"), "stockfih", None, None, "0-1", "white", None
    )
    assert line == "Qh4#. Checkmate. Black wins."


def test_silent_mode_says_nothing():
    board, move = _exd5()
    session = _session(replace(PRO, mode="silent"))
    assert session.move_line(board, move, "player", None, None, None, "white", None) is None


def test_configure_changes_mode():
    session = _session(PRO)
    board, move = _exd5()
    session.configure(replace(PRO, mode="silent"))
    assert session.move_line(board, move, "player", None, None, None, "white", None) is None


def test_alien_mode_keeps_the_real_move_only():
    board, move = _exd5()
    session = _session(replace(TOXIC, alien=True))
    line = session.move_line(board, move, "player", None, None, None, "white", None)
    assert line is not None and ". exd5. " in line
    assert "took" not in line  # none of the normal words


def test_ego_moves_on_measured_facts():
    session = _session(PRO)
    session.reset(chess.BLACK)
    board, move = _e4()
    start = session.ego.value
    session.move_line(board, move, "player", 0, -300, None, "white", None)
    assert session.ego.value > start


def test_identity_joke_uses_settings_only():
    session = _session(replace(TOXIC, cultural=True, country="VN", origin="japanese"))
    line = session.start_line(None, None, None)
    assert "Vietnam" in line and "Japanese" in line


def test_no_identity_no_history_no_start_line():
    assert _session(TOXIC).start_line(None, None, None) is None


def test_habit_start_line():
    line = _session(TOXIC).start_line(Habit("e4", 5, 7), None, None)
    assert "e4" in line and "5" in line
