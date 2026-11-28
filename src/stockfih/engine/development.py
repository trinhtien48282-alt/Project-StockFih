import chess

HOME_CP = 10  # per knight or bishop still on its starting square. Tune in Phase 14.
EARLY_QUEEN_CP = 15  # queen already left d1/d8 while 2 or more minor pieces are still at home.

# Starting squares as bitboards (Phase 14.6): (knights, bishops) and the queen, per side.
_HOME_MINORS = {
    chess.WHITE: (chess.BB_B1 | chess.BB_G1, chess.BB_C1 | chess.BB_F1),
    chess.BLACK: (chess.BB_B8 | chess.BB_G8, chess.BB_C8 | chess.BB_F8),
}
_QUEEN_HOME = {chess.WHITE: chess.BB_D1, chess.BLACK: chess.BB_D8}


def _undeveloped(board: chess.Board, color: chess.Color) -> int:
    knights, bishops = _HOME_MINORS[color]
    mine = board.occupied_co[color]
    return (board.knights & mine & knights).bit_count() + (board.bishops & mine & bishops).bit_count()


def _side(
    board: chess.Board,
    color: chess.Color,
    home_cp: int = HOME_CP,
    early_queen_cp: int = EARLY_QUEEN_CP,
) -> int:
    queens = board.queens & board.occupied_co[color]
    count = _undeveloped(board, color)
    score = -home_cp * count
    if queens and not queens & _QUEEN_HOME[color] and count >= 2:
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
