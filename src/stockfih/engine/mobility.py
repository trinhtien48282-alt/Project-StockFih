import chess

MOVE_CP = 2  # centipawns per extra legal-looking move. Small on purpose: tune in Phase 14.

_PROMOTION_RANKS = chess.BB_RANK_1 | chess.BB_RANK_8


def _count(board: chess.Board, color: chess.Color) -> int:
    # Number of pseudo-legal moves `color` would have if it were to move: the same number as
    # python-chess generates, counted with bit operations instead of Move objects (Phase 14.6).
    # shortcut: pseudo-legal moves (no check or pin filtering), so a pinned piece still counts.
    # Castling and en passant use python-chess's own generators, with the turn set to `color`
    # for the moment; the turn is always put back, so the caller's board ends up unchanged.
    ours = board.occupied_co[color]
    theirs = board.occupied_co[not color]
    free = ~ours  # squares not held by our own pieces
    count = 0

    # Knights and the king: fixed attack tables, no occupancy needed.
    bb = board.knights & ours
    while bb:
        low = bb & -bb
        bb ^= low
        count += (chess.BB_KNIGHT_ATTACKS[low.bit_length() - 1] & free).bit_count()
    bb = board.kings & ours
    while bb:
        low = bb & -bb
        bb ^= low
        count += (chess.BB_KING_ATTACKS[low.bit_length() - 1] & free).bit_count()
    # Bishops, rooks, queens: python-chess works out the blocked rays.
    bb = ours & ~(board.pawns | board.knights | board.kings)
    while bb:
        low = bb & -bb
        bb ^= low
        count += (board.attacks_mask(low.bit_length() - 1) & free).bit_count()

    pawns = board.pawns & ours
    if pawns:
        # Captures; a capture that reaches the last rank is 4 moves (one per promotion piece).
        attacks = chess.BB_PAWN_ATTACKS[color]
        bb = pawns
        while bb:
            low = bb & -bb
            bb ^= low
            targets = attacks[low.bit_length() - 1] & theirs
            count += targets.bit_count() + 3 * (targets & _PROMOTION_RANKS).bit_count()
        # Pushes: same formulas as python-chess's generator.
        empty = ~board.occupied
        if color == chess.WHITE:
            single = (pawns << 8) & empty & chess.BB_ALL
            double = (single << 8) & empty & (chess.BB_RANK_3 | chess.BB_RANK_4)
        else:
            single = (pawns >> 8) & empty
            double = (single >> 8) & empty & (chess.BB_RANK_6 | chess.BB_RANK_5)
        count += single.bit_count() + 3 * (single & _PROMOTION_RANKS).bit_count()
        count += double.bit_count()

    # Castling moves need a castling right on this side's back rank (python-chess only keeps
    # a subset of the raw rights), so no right there means nothing to generate.
    backrank = chess.BB_RANK_1 if color == chess.WHITE else chess.BB_RANK_8
    castling = board.castling_rights & backrank and board.kings
    if castling or board.ep_square:
        saved = board.turn
        board.turn = color
        try:
            if castling:
                count += sum(1 for _ in board.generate_castling_moves())
            if board.ep_square:
                count += sum(1 for _ in board.generate_pseudo_legal_ep())
        finally:
            board.turn = saved
    return count


def mobility(board: chess.Board, move_cp: int = MOVE_CP) -> int:
    # White minus Black, in centipawns, from how many moves each side could play.
    return move_cp * (_count(board, chess.WHITE) - _count(board, chess.BLACK))
