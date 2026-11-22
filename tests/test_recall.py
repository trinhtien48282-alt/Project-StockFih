import random

import pytest

from stockfih.personality.commentary import Commentator, load_dialogue
from stockfih.personality.events import EventKind as K
from stockfih.personality.game_events import FactEvent
from stockfih.personality.memory_events import memory_events
from stockfih.profiles.memory import MIN_STREAK, Habit, Streak, streak
from stockfih.profiles.player import ProfileStore
from stockfih.profiles.recall import recall

E4 = '[Event "x"]\n[Result "*"]\n\n1. e4 e5 2. Nf3 Nc6 *\n'
D4 = '[Event "x"]\n[Result "*"]\n\n1. d4 d5 *\n'


@pytest.fixture
def store():
    s = ProfileStore(":memory:")
    yield s
    s.close()


def add(store, profile, result, color="white", pgn=E4):
    store.add_game(profile.id, pgn, result, "A", "B", color)


# --- streak rule ---


def test_no_games_no_streak():
    assert streak([]) is None


def test_a_short_run_is_no_streak():
    assert streak(["loss"] * (MIN_STREAK - 1)) is None


@pytest.mark.parametrize("kind", ["win", "loss"])
def test_a_run_from_the_latest_game_is_a_streak(kind):
    assert streak([kind] * 4 + ["draw"]) == Streak(kind, 4)


def test_the_run_must_include_the_latest_game():
    assert streak(["win", "loss", "loss", "loss"]) is None


def test_a_draw_or_unknown_result_breaks_the_run():
    assert streak(["loss", "loss", "draw", "loss", "loss"]) is None
    assert streak(["win", "win", None, "win", "win"]) is None


def test_latest_draw_or_unknown_is_no_streak():
    assert streak(["draw", "loss", "loss", "loss"]) is None
    assert streak([None, "win", "win", "win"]) is None


def test_the_minimum_counts():
    assert streak(["win"] * MIN_STREAK) == Streak("win", MIN_STREAK)


# --- store query ---


def test_recent_results_are_newest_first_and_limited(store):
    p = store.create("Ann")
    add(store, p, "1-0")
    add(store, p, "0-1")
    add(store, p, "1/2-1/2", color="black")
    assert store.recent_results(p.id) == [("1/2-1/2", "black"), ("0-1", "white"), ("1-0", "white")]
    assert store.recent_results(p.id, limit=2) == [("1/2-1/2", "black"), ("0-1", "white")]


def test_recent_results_are_per_profile(store):
    ann, bob = store.create("Ann"), store.create("Bob")
    add(store, ann, "1-0")
    assert store.recent_results(bob.id) == []


# --- recall ---


def test_no_history_recalls_nothing(store):
    p = store.create("Ann")
    assert recall(store, p.id, "white") == (None, None)


def test_a_repeated_first_move_and_a_loss_streak_are_recalled(store):
    p = store.create("Ann")
    for _ in range(3):
        add(store, p, "0-1")  # played White and lost
    assert recall(store, p.id, "white") == (Habit("e4", 3, 3), Streak("loss", 3))


def test_the_habit_is_per_side(store):
    p = store.create("Ann")
    for _ in range(3):
        add(store, p, "1-0")
    habit_as_black, _ = recall(store, p.id, "black")
    assert habit_as_black is None  # no games as Black


def test_unknown_colour_gives_no_habit_but_streak_still_works(store):
    p = store.create("Ann")
    for _ in range(3):
        add(store, p, "1-0")
    habit_, streak_ = recall(store, p.id, "")
    assert habit_ is None
    assert streak_ == Streak("win", 3)


def test_results_with_no_recorded_colour_make_no_streak(store):
    p = store.create("Ann")
    for _ in range(3):
        add(store, p, "1-0", color="")  # decisive, but we cannot tell who won
    assert recall(store, p.id, "white")[1] is None


def test_mixed_openings_are_no_habit(store):
    p = store.create("Ann")
    for pgn in (E4, D4, E4, D4):
        add(store, p, "1/2-1/2", pgn=pgn)
    assert recall(store, p.id, "white") == (None, None)


# --- events ---


def test_no_memory_no_events():
    assert memory_events(None, None) == []


def test_events_carry_the_measured_numbers():
    events = memory_events(Habit("e4", 5, 6), Streak("loss", 3))
    assert [e.kind for e in events] == [K.REPEATED_OPENING, K.LOSS_STREAK]
    assert (events[0].text, events[0].count) == ("e4", 5)
    assert events[1].count == 3


def test_a_win_streak_makes_a_win_streak_event():
    assert memory_events(None, Streak("win", 4))[0].kind is K.WIN_STREAK


# --- commentary ---


@pytest.mark.parametrize("seed", range(10))
def test_toxic_lines_name_the_move_and_the_count(seed):
    c = Commentator("toxic_comedian", rng=random.Random(seed))
    line = c.comment([FactEvent(K.REPEATED_OPENING, text="e4", count=47)])
    assert "e4" in line and "47" in line and "{" not in line
    for kind in (K.LOSS_STREAK, K.WIN_STREAK):
        line = c.comment([FactEvent(kind, count=5)])
        assert "5" in line and "{" not in line


def test_professional_lines_are_plain_and_exact():
    c = Commentator("professional")
    assert c.comment([FactEvent(K.REPEATED_OPENING, text="e4", count=47)]) == (
        "Your most played first move is e4: 47 games on file."
    )
    assert c.comment([FactEvent(K.LOSS_STREAK, count=3)]) == "You have lost 3 games in a row."
    assert c.comment([FactEvent(K.WIN_STREAK, count=4)]) == "You have won 4 games in a row."


def test_without_a_count_there_is_no_line():
    c = Commentator("toxic_comedian")
    assert c.comment([FactEvent(K.REPEATED_OPENING, text="e4")]) is None
    assert c.comment([FactEvent(K.LOSS_STREAK)]) is None


def test_silent_says_nothing():
    assert Commentator("silent").comment([FactEvent(K.LOSS_STREAK, count=3)]) is None


def test_every_level_ships_the_memory_lines():
    for level in ("clean", "mild", "spicy"):
        data = load_dialogue(profanity=level)
        for mode in ("toxic_comedian", "professional"):
            for kind in ("repeated_opening", "loss_streak", "win_streak"):
                assert data[mode]["game"][kind]
