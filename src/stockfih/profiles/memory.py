import io
from dataclasses import dataclass

import chess
import chess.pgn

# Opponent memory, the pure part (Phase 13): what to remember from a finished game and when a
# pattern counts as a habit. No SQLite, no GUI, no personality imports; player.py stores the
# results and the commentary (13.2) reads them.
#
# Nothing is invented: a game whose first move cannot be told is not counted, and a habit
# needs several games, so a player with no history is never "recognised".

MIN_REPEATS = 3  # a habit needs at least this many games with the same first move
# ...and that move must be MORE than half of the games with a known first move on that side.


@dataclass(frozen=True)
class Habit:
    move: str  # SAN of the first move
    count: int  # games that started with it
    total: int  # games on this side with a known first move


def first_move(pgn: str, color: str) -> str | None:
    # SAN of the profile's own first move in this game ("e4", "Nf3", or the reply as Black).
    # None when it cannot be told: unknown colour, a game from a custom starting position (its
    # first move is not an opening), an unreadable PGN, or a game too short to have that move.
    if color not in ("white", "black"):
        return None
    try:
        game = chess.pgn.read_game(io.StringIO(pgn))
        if game is None or "FEN" in game.headers:
            return None
        board = game.board()  # ValueError for an unsupported variant
    except ValueError:
        return None
    own = 0 if color == "white" else 1  # index of the profile's first move
    for index, move in enumerate(game.mainline_moves()):
        if index == own:
            return board.san(move)
        board.push(move)
    return None


def habit(counts: list[tuple[str, int]]) -> Habit | None:
    # `counts` is (first move, games) per move, as ProfileStore.opening_counts returns it.
    # None unless one move is repeated at least MIN_REPEATS times AND is more than half of all
    # the games counted, so two equally common moves are not a habit.
    total = sum(n for _move, n in counts)
    if total == 0:
        return None
    move, n = max(counts, key=lambda c: c[1])
    if n < MIN_REPEATS or n * 2 <= total:
        return None
    return Habit(move, n, total)


MIN_STREAK = 3  # fewest wins or losses in a row worth mentioning


@dataclass(frozen=True)
class Streak:
    kind: str  # "win" or "loss"
    count: int  # how many in a row, counted from the latest game


def streak(outcomes: list[str | None]) -> Streak | None:
    # `outcomes` is newest first: "win", "loss", "draw", or None when a game's result cannot be
    # told for this profile. Only an unbroken run of wins or of losses that includes the latest
    # game counts; a draw or an unknown result ends it, because "in a row" cannot be claimed
    # across a game we cannot score.
    if not outcomes or outcomes[0] not in ("win", "loss"):
        return None
    kind = outcomes[0]
    count = 0
    for outcome in outcomes:
        if outcome != kind:
            break
        count += 1
    return Streak(kind, count) if count >= MIN_STREAK else None
