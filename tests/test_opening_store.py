import sqlite3

import pytest

from stockfih.profiles import player
from stockfih.profiles.player import SCHEMA_VERSION, ProfileStore

E4 = '[Event "x"]\n[Result "*"]\n\n1. e4 e5 2. Nf3 Nc6 *\n'
D4 = '[Event "x"]\n[Result "*"]\n\n1. d4 d5 *\n'
C5_REPLY = '[Event "x"]\n[Result "*"]\n\n1. e4 c5 *\n'
ONE_MOVE = '[Event "x"]\n[Result "*"]\n\n1. e4 *\n'


def version(store: ProfileStore) -> int:
    return store._db.execute("PRAGMA user_version").fetchone()[0]


def add(store, profile, pgn, color):
    store.add_game(profile.id, pgn, "*", "A", "B", color)


@pytest.fixture
def store():
    s = ProfileStore(":memory:")
    yield s
    s.close()


# --- counting ---


def test_no_history_gives_no_counts(store):
    p = store.create("Ann")
    assert store.opening_counts(p.id, "white") == []
    assert store.opening_counts(p.id, "black") == []


def test_counts_are_grouped_and_most_played_first(store):
    p = store.create("Ann")
    for pgn in (D4, E4, E4, E4, D4):
        add(store, p, pgn, "white")
    assert store.opening_counts(p.id, "white") == [("e4", 3), ("d4", 2)]


def test_ties_are_ordered_by_move_so_the_result_is_stable(store):
    p = store.create("Ann")
    add(store, p, E4, "white")
    add(store, p, D4, "white")
    assert store.opening_counts(p.id, "white") == [("d4", 1), ("e4", 1)]


def test_black_counts_the_reply_and_stays_apart_from_white(store):
    p = store.create("Ann")
    add(store, p, E4, "white")
    add(store, p, C5_REPLY, "black")
    add(store, p, C5_REPLY, "black")
    assert store.opening_counts(p.id, "white") == [("e4", 1)]
    assert store.opening_counts(p.id, "black") == [("c5", 2)]


def test_profiles_do_not_share_history(store):
    ann, bob = store.create("Ann"), store.create("Bob")
    add(store, ann, E4, "white")
    add(store, bob, D4, "white")
    assert store.opening_counts(ann.id, "white") == [("e4", 1)]
    assert store.opening_counts(bob.id, "white") == [("d4", 1)]


def test_a_game_with_unknown_colour_is_saved_but_not_counted(store):
    p = store.create("Ann")
    add(store, p, E4, "")
    assert len(store.games(p.id)) == 1
    assert store.opening_counts(p.id, "white") == []
    assert store.opening_counts(p.id, "black") == []


def test_a_game_too_short_for_black_is_saved_but_not_counted(store):
    p = store.create("Ann")
    add(store, p, ONE_MOVE, "black")
    assert len(store.games(p.id)) == 1
    assert store.opening_counts(p.id, "black") == []


# --- one transaction ---


def test_if_indexing_fails_the_game_is_not_saved_either(store, monkeypatch):
    p = store.create("Ann")

    def boom(pgn, color):
        raise RuntimeError("index failed")

    monkeypatch.setattr(player, "first_move", boom)
    with pytest.raises(RuntimeError):
        add(store, p, E4, "white")
    assert store.games(p.id) == []


# --- migration ---

OLD_V3 = """
CREATE TABLE profiles (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE);
CREATE TABLE prefs (profile_id INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
    PRIMARY KEY (profile_id, key));
CREATE TABLE games (id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL, played TEXT NOT NULL,
    white TEXT NOT NULL, black TEXT NOT NULL, result TEXT NOT NULL, pgn TEXT NOT NULL,
    color TEXT NOT NULL DEFAULT '');
CREATE TABLE ratings (id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL, played TEXT NOT NULL,
    opponent REAL NOT NULL, score REAL NOT NULL, rating_before REAL NOT NULL,
    rating_after REAL NOT NULL);
PRAGMA user_version = 3;
"""


def make_old_database(path):
    db = sqlite3.connect(path)
    db.executescript(OLD_V3)
    db.execute("INSERT INTO profiles (id, username) VALUES (1, 'Ann')")
    for pgn, color in ((E4, "white"), (E4, "white"), (C5_REPLY, "black"), (D4, "")):
        db.execute(
            "INSERT INTO games (profile_id, played, white, black, result, pgn, color) "
            "VALUES (1, '2026-01-01 10:00', 'A', 'B', '*', ?, ?)",
            (pgn, color),
        )
    db.commit()
    db.close()


def test_an_old_database_is_upgraded_and_its_games_are_indexed(tmp_path):
    path = tmp_path / "old.db"
    make_old_database(path)
    store = ProfileStore(path)
    try:
        assert version(store) == SCHEMA_VERSION
        assert store.opening_counts(1, "white") == [("e4", 2)]
        assert store.opening_counts(1, "black") == [("c5", 1)]
        assert len(store.games(1)) == 4  # nothing was lost
    finally:
        store.close()


def test_reopening_does_not_index_twice(tmp_path):
    path = tmp_path / "old.db"
    make_old_database(path)
    ProfileStore(path).close()
    store = ProfileStore(path)
    try:
        assert store.opening_counts(1, "white") == [("e4", 2)]
        assert version(store) == SCHEMA_VERSION
    finally:
        store.close()


def test_a_new_database_starts_at_the_current_version(store):
    assert version(store) == SCHEMA_VERSION == 4
