from stockfih.profiles.memory import Habit, Streak, habit, streak
from stockfih.profiles.player import ProfileStore
from stockfih.profiles.statistics import outcome_for

# What StockFih remembers about a profile right now. A thin bridge: the store holds the data,
# memory.py holds the rules, and this joins them. No GUI and no personality imports.


def recall(store: ProfileStore, profile_id: int, color: str) -> tuple[Habit | None, Streak | None]:
    # `color` is the side the profile is about to play ("white" or "black"). An unknown colour
    # gives no habit. Either part is None when there is not enough history to claim it.
    repeated = habit(store.opening_counts(profile_id, color)) if color in ("white", "black") else None
    outcomes = [outcome_for(result, side) for result, side in store.recent_results(profile_id)]
    return repeated, streak(outcomes)
