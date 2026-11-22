import pytest

from stockfih.profiles.memory import MIN_REPEATS, Habit, first_move, habit

E4_GAME = '[Event "x"]\n[Result "*"]\n\n1. e4 e5 2. Nf3 Nc6 *\n'
KNIGHT_GAME = '[Event "x"]\n[Result "*"]\n\n1. Nf3 d5 *\n'
ONE_MOVE = '[Event "x"]\n[Result "*"]\n\n1. e4 *\n'
CUSTOM_START = (
    '[Event "x"]\n[SetUp "1"]\n[FEN "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"]\n[Result "*"]\n\n1. e4 Kd7 *\n'
)


# --- first_move ---


def test_white_first_move():
    assert first_move(E4_GAME, "white") == "e4"
    assert first_move(KNIGHT_GAME, "white") == "Nf3"


def test_black_first_move_is_the_reply():
    assert first_move(E4_GAME, "black") == "e5"
    assert first_move(KNIGHT_GAME, "black") == "d5"


@pytest.mark.parametrize("color", ["", "red", "White", None])
def test_unknown_colour_gives_nothing(color):
    assert first_move(E4_GAME, color) is None


def test_game_too_short_for_black_gives_nothing():
    assert first_move(ONE_MOVE, "white") == "e4"
    assert first_move(ONE_MOVE, "black") is None


def test_custom_starting_position_is_not_an_opening():
    assert first_move(CUSTOM_START, "white") is None
    assert first_move(CUSTOM_START, "black") is None


@pytest.mark.parametrize("text", ["", "   ", "not a pgn at all", '[Event "x"]\n\n*\n'])
def test_unreadable_or_empty_pgn_gives_nothing(text):
    assert first_move(text, "white") is None


def test_unsupported_variant_gives_nothing():
    pgn = '[Event "x"]\n[Variant "Made Up Chess"]\n\n1. e4 e5 *\n'
    assert first_move(pgn, "white") is None


# --- habit ---


def test_no_history_is_no_habit():
    assert habit([]) is None


def test_too_few_games_is_no_habit():
    assert habit([("e4", MIN_REPEATS - 1)]) is None


def test_a_repeated_majority_is_a_habit():
    assert habit([("e4", 5), ("d4", 1)]) == Habit("e4", 5, 6)


def test_exactly_the_minimum_counts():
    assert habit([("e4", MIN_REPEATS)]) == Habit("e4", MIN_REPEATS, MIN_REPEATS)


def test_half_is_not_a_majority():
    assert habit([("e4", 3), ("d4", 3)]) is None
    assert habit([("e4", 4), ("d4", 4)]) is None


def test_a_spread_of_openings_is_no_habit():
    assert habit([("e4", 4), ("d4", 3), ("c4", 3)]) is None


def test_the_habit_is_the_most_played_move_whatever_the_order():
    assert habit([("d4", 1), ("e4", 6)]).move == "e4"
