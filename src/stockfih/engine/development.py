import chess

HOME_CP = 10  # per knight or bishop still on its starting square. Tune in Phase 14.
EARLY_QUEEN_CP = 15  # queen already left d1/d8 while 2 or more minor pieces are still at home.


def _undeveloped(board: chess.Board, color: chess.Color) -> int:
    rank = 0 if color == chess.WHITE else 7
    count = 0
    for piece, files in ((chess.KNIGHT, (1, 6)), (chess.BISHOP, (2, 5))):
        pieces = board.pieces(piece, color)
        count += sum(chess.square(f, rank) in pieces for f in files)
    return count


def _side(
    board: chess.Board,
    color: chess.Color,
    home_cp: int = HOME_CP,
    early_queen_cp: int = EARLY_QUEEN_CP,
) -> int:
    home = chess.square(3, 0 if color == chess.WHITE else 7)  # d1 or d8
    queens = board.pieces(chess.QUEEN, color)
    count = _undeveloped(board, color)
    score = -home_cp * count
    if queens and home not in queens and count >= 2:
        score -= early_queen_cp
    return score


def development(
    board: chess.Board, home_cp: int = HOME_CP, early_queen_cp: int = EARLY_QUEEN_CP
) -> int:
    # White minus Black, in centipawns. Opening only: off once queens are gone (same
    # middlegame test as pst.py and king_safety.py).
    # shortcut: judged from piece squares, not move number, so a position loaded from a
    # FEN with pieces at home counts as undeveloped. Rooks and castling are not scored here.
    if not board.queens:
        return 0
    return _side(board, chess.WHITE, home_cp, early_queen_cp) - _side(
        board, chess.BLACK, home_cp, early_queen_cp
    )
