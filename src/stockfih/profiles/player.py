import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from stockfih.profiles.memory import first_move
from stockfih.profiles.rating import START, RatingChange, update

SCHEMA_VERSION = 4  # PRAGMA user_version: v1 no games.color, v3 + ratings, v4 + game_openings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS prefs (
    profile_id INTEGER NOT NULL REFERENCES profiles(id),
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (profile_id, key)
);
CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES profiles(id),
    played TEXT NOT NULL,
    white TEXT NOT NULL,
    black TEXT NOT NULL,
    result TEXT NOT NULL,
    pgn TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY,
    profile_id INTEGER NOT NULL REFERENCES profiles(id),
    played TEXT NOT NULL,
    opponent REAL NOT NULL,
    score REAL NOT NULL,
    rating_before REAL NOT NULL,
    rating_after REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS game_openings (
    game_id INTEGER PRIMARY KEY REFERENCES games(id),
    profile_id INTEGER NOT NULL REFERENCES profiles(id),
    color TEXT NOT NULL,
    first_move TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS openings_by_profile ON game_openings (profile_id, color, first_move);
"""


@dataclass(frozen=True)
class Profile:
    id: int
    username: str


@dataclass(frozen=True)
class GameRecord:
    id: int
    played: str
    white: str
    black: str
    result: str
    pgn: str
    color: str  # side the profile played: "white", "black", or "" if unknown


def _username(value: str) -> str:
    name = " ".join(value.split())
    if not 1 <= len(name) <= 24:
        raise ValueError("Username must be 1 to 24 characters.")
    return name


class ProfileStore:
    # Profiles, per-profile preferences and finished-game history in one SQLite file.
    # Pass ":memory:" for a throwaway database (tests).
    # shortcut: SQLite does not enforce REFERENCES unless PRAGMA foreign_keys = ON is set on
    # every connection. It is not set here, so the references document intent only.
    def __init__(self, path: Path | str) -> None:
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:  # v1 had no color column on games
            self._db.execute("ALTER TABLE games ADD COLUMN color TEXT NOT NULL DEFAULT ''")
        self._db.executescript(_SCHEMA)  # every statement is IF NOT EXISTS, so it is safe to rerun
        if version < SCHEMA_VERSION:
            self._backfill_openings()
        # The version is raised LAST: if the backfill failed, the next start tries it again.
        self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def close(self) -> None:
        self._db.close()

    def profiles(self) -> list[Profile]:
        rows = self._db.execute("SELECT id, username FROM profiles ORDER BY id")
        return [Profile(*row) for row in rows]

    def create(self, username: str) -> Profile:
        # Raises ValueError if the name is invalid or already taken (ignoring case).
        name = _username(username)
        try:
            with self._db:
                cursor = self._db.execute("INSERT INTO profiles (username) VALUES (?)", (name,))
        except sqlite3.IntegrityError:
            raise ValueError(f'Username "{name}" is already taken.') from None
        return Profile(cursor.lastrowid, name)

    def rename(self, profile_id: int, username: str) -> Profile:
        # Raises ValueError and changes nothing if the name is invalid or taken.
        name = _username(username)
        try:
            with self._db:
                self._db.execute("UPDATE profiles SET username = ? WHERE id = ?", (name, profile_id))
        except sqlite3.IntegrityError:
            raise ValueError(f'Username "{name}" is already taken.') from None
        return Profile(profile_id, name)

    def pref(self, profile_id: int, key: str, default: str = "") -> str:
        row = self._db.execute(
            "SELECT value FROM prefs WHERE profile_id = ? AND key = ?", (profile_id, key)
        ).fetchone()
        return row[0] if row else default

    def set_pref(self, profile_id: int, key: str, value: str) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO prefs (profile_id, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT (profile_id, key) DO UPDATE SET value = excluded.value",
                (profile_id, key, value),
            )

    def add_game(
        self, profile_id: int, pgn: str, result: str, white: str, black: str, color: str = ""
    ) -> None:
        played = datetime.now().strftime("%Y-%m-%d %H:%M")
        # One transaction: the game and its opening row are saved together or not at all.
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO games (profile_id, played, white, black, result, pgn, color) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (profile_id, played, white, black, result, pgn, color),
            )
            self._index_opening(cursor.lastrowid, profile_id, color, pgn)

    def _index_opening(self, game_id: int, profile_id: int, color: str, pgn: str) -> None:
        # Runs inside the caller's transaction. A game whose first move cannot be told is
        # simply not indexed. INSERT OR IGNORE makes a repeat harmless (game_id is the key).
        move = first_move(pgn, color)
        if move is not None:
            self._db.execute(
                "INSERT OR IGNORE INTO game_openings (game_id, profile_id, color, first_move) "
                "VALUES (?, ?, ?, ?)",
                (game_id, profile_id, color, move),
            )

    def _backfill_openings(self) -> None:
        # Migration to v4: index the games saved before game_openings existed.
        rows = self._db.execute("SELECT id, profile_id, color, pgn FROM games").fetchall()
        with self._db:
            for row in rows:
                self._index_opening(*row)

    def opening_counts(self, profile_id: int, color: str) -> list[tuple[str, int]]:
        # (first move, games) for one side, most played first. Only games whose first move is
        # known are counted. Empty when there is no history: nothing is made up.
        rows = self._db.execute(
            "SELECT first_move, COUNT(*) AS games FROM game_openings "
            "WHERE profile_id = ? AND color = ? "
            "GROUP BY first_move ORDER BY games DESC, first_move",
            (profile_id, color),
        )
        return [(move, games) for move, games in rows]

    def recent_results(self, profile_id: int, limit: int = 100) -> list[tuple[str, str]]:
        # (result, color) of the latest finished games, newest first. Leaves out the PGN text,
        # so it stays cheap. shortcut: a streak longer than `limit` is counted as `limit`.
        rows = self._db.execute(
            "SELECT result, color FROM games WHERE profile_id = ? ORDER BY id DESC LIMIT ?",
            (profile_id, limit),
        )
        return [(result, color) for result, color in rows]

    def games(self, profile_id: int) -> list[GameRecord]:
        # Newest first.
        rows = self._db.execute(
            "SELECT id, played, white, black, result, pgn, color FROM games "
            "WHERE profile_id = ? ORDER BY id DESC",
            (profile_id,),
        )
        return [GameRecord(*row) for row in rows]

    def rating_history(self, profile_id: int) -> list[RatingChange]:
        # Oldest first. Every rated game is one entry.
        rows = self._db.execute(
            "SELECT id, played, opponent, score, rating_before, rating_after FROM ratings "
            "WHERE profile_id = ? ORDER BY id",
            (profile_id,),
        )
        return [RatingChange(*row) for row in rows]

    def add_rated_result(self, profile_id: int, opponent: float, score: float) -> RatingChange:
        # score: 1 win, 0.5 draw, 0 loss. Raises ValueError on anything else.
        if score not in (0.0, 0.5, 1.0):
            raise ValueError("Score must be 0, 0.5 or 1.")
        if opponent <= 0:
            raise ValueError("Opponent rating must be positive.")
        history = self.rating_history(profile_id)
        before = history[-1].after if history else START
        after = update(before, opponent, score, len(history))
        played = datetime.now().strftime("%Y-%m-%d %H:%M")
        with self._db:
            cursor = self._db.execute(
                "INSERT INTO ratings (profile_id, played, opponent, score, rating_before, rating_after) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (profile_id, played, opponent, score, before, after),
            )
        return RatingChange(cursor.lastrowid, played, opponent, score, before, after)
