import random

import chess

from stockfih.personality.alien_language import alien_for_events, alien_line, alien_mode_on
from stockfih.personality.commentary import Commentator
from stockfih.personality.cultural_rules import identity_event
from stockfih.personality.ego import Ego
from stockfih.personality.elo_personality import Tier, tier_for
from stockfih.personality.events import events_for_move
from stockfih.personality.frequency import Pacer
from stockfih.personality.game_events import major_swing, result_for_player
from stockfih.personality.game_phase import game_phase
from stockfih.personality.judgement import judgement_event
from stockfih.personality.memory_events import memory_events
from stockfih.personality.settings import PersonalitySettings
from stockfih.profiles.memory import Habit, Streak

# Joins the personality parts for ONE game (Phase 15.4): events, judgement, ego, rating tier,
# game phase, pacing, alien mode. It decides what to SAY and never touches a move. No engine
# and no GUI imports: the caller measures the scores and passes plain numbers in, so a
# judgement is only made when both scores exist.
# Scores are centipawns from White's point of view, from the SAME search depth (the caller
# checks that). Without both, the move is described but not judged.


class CommentarySession:
    def __init__(self, settings: PersonalitySettings | None = None, rng: random.Random | None = None) -> None:
        self.settings = settings or PersonalitySettings()
        self._rng = rng or random.Random()
        self.commentator = Commentator(
            mode=self.settings.mode, rng=self._rng, profanity=self.settings.profanity
        )
        self.pacer = Pacer(self.commentator, self.settings.frequency, rng=self._rng)
        self.ego = Ego()

    def configure(self, settings: PersonalitySettings) -> None:
        # ValueError if a dialogue file cannot be loaded; the old lines stay then.
        if self.commentator.profanity != settings.profanity:
            self.commentator.set_profanity(settings.profanity)
        self.commentator.set_mode(settings.mode)
        self.pacer.set_level(settings.frequency)
        self.settings = settings

    def reset(self, stockfih_color: chess.Color) -> None:
        # A new game: the ego, the cooldown and the recent-lines history belong to one game.
        self.ego.reset(stockfih_color)
        self.pacer.reset()

    def set_stockfih_color(self, color: chess.Color) -> None:
        self.ego.stockfih_color = color  # the player changed sides: keep the ego value

    def _context(self, board: chess.Board, player_elo: float | None) -> None:
        tier: Tier | None = None
        if self.settings.elo_personality:
            try:
                tier = tier_for(player_elo, self.settings.stockfih_elo)
            except ValueError:  # an impossible rating: use the neutral lines
                tier = None
        self.commentator.set_context(tier, self.ego.mood, game_phase(board))

    def _speak(self, events: list, ply: int) -> str | None:
        line = self.pacer.comment(events, ply)
        if line is None:
            return None
        s = self.settings
        if s.mode == "toxic_comedian" and alien_mode_on(s.alien, s.to_cultural()):
            # Same pacing as a real line, but the words are harmless nonsense.
            return alien_for_events(events, self._rng) or alien_line(self._rng)
        return line

    def start_line(
        self, habit: Habit | None, streak: Streak | None, player_elo: float | None
    ) -> str | None:
        # Opt-in identity joke and remembered habits, before the first move. None when there
        # is nothing true to say.
        events = []
        identity = identity_event(self.settings.to_cultural())
        if identity is not None:
            events.append(identity)
        events += memory_events(habit, streak)
        if not events:
            return None
        self._context(chess.Board(), player_elo)
        return self._speak(events, 0)

    def move_line(
        self,
        before: chess.Board,
        move: chess.Move,
        by: str,
        white_before: int | None,
        white_after: int | None,
        result: str | None,
        player_color: str,
        player_elo: float | None,
    ) -> str | None:
        # `before` is the position BEFORE the move and is left unchanged. `by` is "player" or
        # "stockfih". white_before / white_after: evaluations of the position before and after
        # the move (None = unknown, so no judgement). `result` is the game result when this
        # move ended the game, else None. ValueError for an illegal move or an unknown `by`.
        events = events_for_move(before, move, by)
        after = before.copy()
        after.push(move)
        if white_before is not None and white_after is not None:
            sign = 1 if before.turn == chess.WHITE else -1  # the mover's point of view
            extra = [
                judgement_event(before, move, by, sign * white_before, sign * white_after),
                major_swing(white_before, white_after),
            ]
            for event in extra:
                if event is not None:
                    events.append(event)
                    self.ego.update(event)
        if result is not None:
            fact = result_for_player(result, player_color)
            if fact is not None:
                events.append(fact)
        self._context(after, player_elo)
        return self._speak(events, after.ply())
