from stockfih.personality.events import EventKind
from stockfih.personality.game_events import FactEvent
from stockfih.profiles.memory import Habit, Streak

# Facts from the player's history, for the commentary. Like the rest of the personality package
# it imports no engine and no GUI, never touches a move, and never invents a value: no habit
# and no streak means no events. The caller gets the habit and streak from profiles/recall.py.


def memory_events(habit: Habit | None, streak: Streak | None) -> list[FactEvent]:
    events = []
    if habit is not None:
        events.append(FactEvent(EventKind.REPEATED_OPENING, text=habit.move, count=habit.count))
    if streak is not None:
        kind = EventKind.WIN_STREAK if streak.kind == "win" else EventKind.LOSS_STREAK
        events.append(FactEvent(kind, count=streak.count))
    return events
