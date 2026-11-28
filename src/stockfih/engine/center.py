import chess

CENTER = (chess.D4, chess.D5, chess.E4, chess.E5)
ATTACK_CP = 5  # centipawns per attacker on a central square. Tune in Phase 14.


def _attacks(board: chess.Board, color: chess.Color) -> int:
    # attackers_mask is the bitboard behind board.attackers(); counting its bits gives the
    # same number without building a SquareSet (Phase 14.6). The four squares are written out
    # (the CENTER tuple above) to skip the generator overhead.
    attackers = board.attackers_mask
    return (
        attackers(color, chess.D4).bit_count()
        + attackers(color, chess.D5).bit_count()
        + attackers(color, chess.E4).bit_count()
        + attackers(color, chess.E5).bit_count()
    )


def center_control(board: chess.Board, attack_cp: int = ATTACK_CP) -> int:
    # White minus Black, in centipawns, from how many pieces and pawns hit d4, d5, e4, e5.
    # shortcut: attacks only. Occupying the center is not rewarded yet.
    return attack_cp * (_attacks(board, chess.WHITE) - _attacks(board, chess.BLACK))
