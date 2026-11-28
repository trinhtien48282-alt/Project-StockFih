import random
from functools import cache

import chess
import pytest

from stockfih.engine import center, development, king_safety, mobility, pawn_structure, pst, stockfih

# Phase 14.6: the evaluation functions were rewritten with bit operations for speed. This file
# keeps the ORIGINAL implementations as references and checks the new ones return exactly the
# same numbers on thousands of positions. If one differs, the rewrite is wrong, not the test.

FENS = (
    chess.STARTING_FEN,
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
    "r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1",
    "r3k2r/8/8/8/8/8/8/R3K2R w Kq - 0 1",
    "r3k2r/8/8/8/8/8/8/4K3 w kq - 0 1",
    "4k3/8/8/8/8/8/8/R3K2R b KQ - 0 1",
    "r3k2r/8/8/8/8/8/8/4K3 b kq - 0 1",
    "8/2k5/4p3/3P4/6K1/8/8/8 w - - 0 1",
    "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
    "rnbqkbnr/pppp1ppp/8/8/3Pp3/8/PPP1PPPP/RNBQKBNR b KQkq d3 0 3",
    "1n2k3/P1P5/8/8/8/8/p1p5/1N2K3 w - - 0 1",
    "1n2k3/P1P5/8/8/8/8/p1p5/1N2K3 b - - 0 1",
    "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1",
    "4k3/4p3/8/8/8/8/8/4K3 b - - 0 1",
    "r2q1rk1/ppp2ppp/2n1bn2/3p4/3P4/2NBPN2/PP3PPP/R1BQ1RK1 w - - 0 9",
    "8/1p3k2/8/3P4/8/8/P1P5/4K3 w - - 0 1",
    "4k3/pp3p2/p7/8/8/1P1P4/PP1P4/4K3 w - - 0 1",
)


@cache
def positions() -> tuple[chess.Board, ...]:
    rng = random.Random(1234)
    found = [chess.Board(fen) for fen in FENS]
    for _ in range(40):  # random games: captures, promotions, en passant show up on their own
        board = chess.Board()
        for _ in range(100):
            moves = list(board.legal_moves)
            if not moves or board.is_game_over():
                break
            board.push(rng.choice(moves))
            found.append(board.copy(stack=False))
    return tuple(found)


# --- the original implementations, copied unchanged ---


def old_count(board, color):
    probe = board.copy(stack=False)
    probe.turn = color
    return probe.pseudo_legal_moves.count()


def old_side(board, color, doubled_cp, isolated_cp, passed_cp):
    pawns = list(board.pieces(chess.PAWN, color))
    enemy = list(board.pieces(chess.PAWN, not color))
    per_file = [0] * 8
    for square in pawns:
        per_file[chess.square_file(square)] += 1
    score = 0
    for count in per_file:
        if count > 1:
            score -= doubled_cp * (count - 1)
    for square in pawns:
        file, rank = chess.square_file(square), chess.square_rank(square)
        has_neighbor = (file > 0 and per_file[file - 1] > 0) or (file < 7 and per_file[file + 1] > 0)
        if not has_neighbor:
            score -= isolated_cp
        blocked = any(
            abs(chess.square_file(e) - file) <= 1
            and (chess.square_rank(e) > rank if color == chess.WHITE else chess.square_rank(e) < rank)
            for e in enemy
        )
        if not blocked:
            score += passed_cp[rank if color == chess.WHITE else 7 - rank]
    return score


def old_positional(board):
    endgame = not board.queens
    total = 0
    for square, piece in board.piece_map().items():
        if piece.piece_type == chess.KING:
            table = pst.KING_ENDGAME if endgame else pst.KING_MIDDLEGAME
        else:
            table = pst.TABLES[piece.piece_type]
        if piece.color == chess.WHITE:
            total += table[square ^ 56]
        else:
            total -= table[square]
    return total


def old_attacks(board, color):
    return sum(len(board.attackers(color, square)) for square in center.CENTER)


def old_shield(board, color, shield_cp):
    king = board.king(color)
    if king is None:
        return 0
    file, rank = chess.square_file(king), chess.square_rank(king)
    step = 1 if color == chess.WHITE else -1
    pawns = board.pieces(chess.PAWN, color)
    count = 0
    for r in (rank + step, rank + 2 * step):
        if not 0 <= r <= 7:
            continue
        for f in (file - 1, file, file + 1):
            if 0 <= f <= 7 and chess.square(f, r) in pawns:
                count += 1
    return shield_cp * count


# --- the checks ---


def test_there_are_plenty_of_positions():
    assert len(positions()) > 1000


def test_mobility_count_matches_and_board_is_untouched():
    for board in positions():
        before = (board.fen(), board.turn)
        for color in (chess.WHITE, chess.BLACK):
            assert mobility._count(board, color) == old_count(board, color), board.fen()
        assert (board.fen(), board.turn) == before


def test_mobility_score_matches():
    for board in positions():
        for move_cp in (1, mobility.MOVE_CP):
            expected = move_cp * (old_count(board, chess.WHITE) - old_count(board, chess.BLACK))
            assert mobility.mobility(board, move_cp) == expected, board.fen()


@pytest.mark.parametrize(
    "weights",
    [
        (pawn_structure.DOUBLED_CP, pawn_structure.ISOLATED_CP, pawn_structure.PASSED_CP),
        (7, 3, (1, 2, 3, 4, 5, 6, 7, 8)),
    ],
)
def test_pawn_structure_matches(weights):
    doubled, isolated, passed = weights
    for board in positions():
        for color in (chess.WHITE, chess.BLACK):
            assert pawn_structure._side(board, color, doubled, isolated, passed) == old_side(
                board, color, doubled, isolated, passed
            ), board.fen()
        expected = old_side(board, chess.WHITE, doubled, isolated, passed) - old_side(
            board, chess.BLACK, doubled, isolated, passed
        )
        assert pawn_structure.pawn_structure(board, doubled, isolated, passed) == expected


def test_positional_matches():
    for board in positions():
        assert pst.positional(board) == old_positional(board), board.fen()


def test_center_control_matches():
    for board in positions():
        for color in (chess.WHITE, chess.BLACK):
            assert center._attacks(board, color) == old_attacks(board, color), board.fen()
        expected = 3 * (old_attacks(board, chess.WHITE) - old_attacks(board, chess.BLACK))
        assert center.center_control(board, 3) == expected


def test_king_safety_matches():
    for board in positions():
        for color in (chess.WHITE, chess.BLACK):
            for shield_cp in (king_safety.SHIELD_CP, 4):
                assert king_safety._shield(board, color, shield_cp) == old_shield(
                    board, color, shield_cp
                ), board.fen()


# --- 14.6b: material and development ---


def old_material(board):
    return sum(
        value * (len(board.pieces(piece, chess.WHITE)) - len(board.pieces(piece, chess.BLACK)))
        for piece, value in stockfih.VALUES.items()
    )


def old_undeveloped(board, color):
    rank = 0 if color == chess.WHITE else 7
    count = 0
    for piece, files in ((chess.KNIGHT, (1, 6)), (chess.BISHOP, (2, 5))):
        pieces = board.pieces(piece, color)
        count += sum(chess.square(f, rank) in pieces for f in files)
    return count


def old_dev_side(board, color, home_cp, early_queen_cp):
    home = chess.square(3, 0 if color == chess.WHITE else 7)
    queens = board.pieces(chess.QUEEN, color)
    count = old_undeveloped(board, color)
    score = -home_cp * count
    if queens and home not in queens and count >= 2:
        score -= early_queen_cp
    return score


def old_development(board, home_cp, early_queen_cp):
    if not board.queens:
        return 0
    return old_dev_side(board, chess.WHITE, home_cp, early_queen_cp) - old_dev_side(
        board, chess.BLACK, home_cp, early_queen_cp
    )


def test_material_matches():
    for board in positions():
        assert stockfih.material(board) == old_material(board), board.fen()


def test_development_matches():
    for board in positions():
        for color in (chess.WHITE, chess.BLACK):
            assert development._undeveloped(board, color) == old_undeveloped(board, color), board.fen()
        for home_cp, queen_cp in (
            (development.HOME_CP, development.EARLY_QUEEN_CP),
            (3, 4),
        ):
            assert development.development(board, home_cp, queen_cp) == old_development(
                board, home_cp, queen_cp
            ), board.fen()
