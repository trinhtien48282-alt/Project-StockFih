import chess

DOUBLED_CP = 15  # per extra pawn on a file
ISOLATED_CP = 15  # per pawn with no friendly pawn on a neighboring file
# Passed-pawn bonus by rank counted from the pawn's own side: index 1 = 2nd rank, 6 = 7th rank.
PASSED_CP = (0, 5, 10, 20, 40, 70, 120, 0)
# All values are starting points to tune in Phase 14.

# Masks built once (Phase 14.6). Same meaning as the old per-pawn loops:
#   _NEIGHBORS[file]  the two files beside it
#   _AHEAD[color][sq] squares on the pawn's own file and the two beside it, strictly in front
#                     of it (higher ranks for White, lower for Black). An enemy pawn on one of
#                     them blocks it; an enemy pawn on the same rank does not.
_FILES = chess.BB_FILES
_NEIGHBORS = tuple(
    (_FILES[f - 1] if f > 0 else 0) | (_FILES[f + 1] if f < 7 else 0) for f in range(8)
)


def _ahead(color: chess.Color) -> tuple[int, ...]:
    masks = []
    for sq in chess.SQUARES:
        file, rank = chess.square_file(sq), chess.square_rank(sq)
        if color == chess.WHITE:
            ranks = chess.BB_ALL & ~((1 << (8 * (rank + 1))) - 1)
        else:
            ranks = (1 << (8 * rank)) - 1
        masks.append((_FILES[file] | _NEIGHBORS[file]) & ranks)
    return tuple(masks)


_AHEAD = {chess.WHITE: _ahead(chess.WHITE), chess.BLACK: _ahead(chess.BLACK)}


def _side(
    board: chess.Board,
    color: chess.Color,
    doubled_cp: int = DOUBLED_CP,
    isolated_cp: int = ISOLATED_CP,
    passed_cp: tuple[int, ...] = PASSED_CP,
) -> int:
    pawns = board.pawns & board.occupied_co[color]
    enemy = board.pawns & board.occupied_co[not color]
    score = 0
    for file_mask in _FILES:
        extra = (pawns & file_mask).bit_count() - 1
        if extra > 0:
            score -= doubled_cp * extra
    ahead = _AHEAD[color]
    white = color == chess.WHITE
    bb = pawns
    while bb:
        low = bb & -bb
        bb ^= low
        sq = low.bit_length() - 1
        if not pawns & _NEIGHBORS[sq & 7]:
            score -= isolated_cp
        # Passed: no enemy pawn in front of it on its own file or a neighboring one.
        if not enemy & ahead[sq]:
            rank = sq >> 3
            score += passed_cp[rank if white else 7 - rank]
    return score


def pawn_structure(
    board: chess.Board,
    doubled_cp: int = DOUBLED_CP,
    isolated_cp: int = ISOLATED_CP,
    passed_cp: tuple[int, ...] = PASSED_CP,
) -> int:
    # White minus Black, in centipawns: doubled and isolated pawns cost, passed pawns pay.
    # shortcut: no backward, connected or protected-passer terms.
    return _side(board, chess.WHITE, doubled_cp, isolated_cp, passed_cp) - _side(
        board, chess.BLACK, doubled_cp, isolated_cp, passed_cp
    )
