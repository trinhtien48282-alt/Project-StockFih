import logging
import time

import chess
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from stockfih.engine.stockfih import DIFFICULTIES, StockFihEngine

# Runs StockFih's search on a background thread so the window never freezes (Phase 15.1).
# No search logic lives here: it only hands a position to the engine and reports the move.
# Results are matched to the position they were asked for (its FEN), so an answer that arrives
# after Undo, New game or a colour change is thrown away instead of being played.
# Phase 15.2 adds three settings, applied when a search STARTS (never to one in progress):
#   difficulty  a StockFihEngine.DIFFICULTIES preset (search settings, not a rating claim)
#   min_think   seconds the reply is held back so StockFih does not answer instantly. It is
#               cosmetic: it does not change what the engine plays.
#   time_limit  seconds per move that overrides the preset's own limit; None keeps the preset
# shortcut: a thread shares Python's GIL with the window, so the board can stutter a little
# while the engine thinks. Upgrade to a worker process if that shows up in play.

DIFFICULTY_NAMES = tuple(DIFFICULTIES)
DEFAULT_DIFFICULTY = "Easy"
DEFAULT_MIN_THINK = 1.0
SHUTDOWN_WAIT_MS = 5000


class _Signals(QObject):
    done = Signal(str, object)  # (FEN asked for, chess.Move)
    failed = Signal(str, str)  # (FEN asked for, message)


class _Search(QRunnable):
    def __init__(self, engine: StockFihEngine, key: str, board: chess.Board, signals: _Signals) -> None:
        super().__init__()
        self.engine = engine
        self.key = key
        self.board = board  # a private copy: the window keeps changing its own
        self.signals = signals

    def run(self) -> None:
        try:
            move = self.engine.choose_move(self.board)
        except Exception as error:  # a worker thread must never die silently
            logging.getLogger(__name__).exception("Engine search failed")
            self._send(self.signals.failed, self.key, str(error))
            return
        self._send(self.signals.done, self.key, move)

    def _send(self, signal, *args) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:  # the window was closed while the engine was thinking
            pass


class EnginePlayer(QObject):
    move_ready = Signal(object)  # chess.Move for the position last asked for
    failed = Signal(str)
    thinking_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._engine = StockFihEngine()
        self._difficulty = DEFAULT_DIFFICULTY
        self._min_think = DEFAULT_MIN_THINK
        self._time_limit: float | None = None
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)  # the engine is used by one search at a time
        self._signals = _Signals(self)
        # Bound methods of this object: that keeps the slots on the GUI thread.
        self._signals.done.connect(self._on_done)
        self._signals.failed.connect(self._on_failed)
        self._delay = QTimer(self)  # holds a finished move back until min_think has passed
        self._delay.setSingleShot(True)
        self._delay.timeout.connect(self._on_delay)
        self._ready: tuple[str, chess.Move] | None = None  # finished, waiting for the delay
        self._running = False  # a search is on the pool thread right now
        self._wanted: tuple[str, chess.Board] | None = None  # asked for, not started yet
        self._key: str | None = None  # the position whose move we are waiting for
        self._asked_at = 0.0  # perf_counter() when the current position was asked for
        self._thinking = False

    @property
    def thinking(self) -> bool:
        return self._thinking

    def configure(self, difficulty: str, min_think: float, time_limit: float | None) -> None:
        # ValueError for a bad value; nothing changes then. Takes effect from the next search.
        if difficulty not in DIFFICULTIES:
            raise ValueError(f"Unknown difficulty: {difficulty}.")
        if min_think < 0:
            raise ValueError("Minimum thinking time cannot be negative.")
        if time_limit is not None and time_limit <= 0:
            raise ValueError("Time limit must be positive.")
        self._difficulty = difficulty
        self._min_think = min_think
        self._time_limit = time_limit

    def request(self, board: chess.Board) -> None:
        # Ask for a move in this position. Asking again for the same position changes nothing;
        # a different position replaces the earlier request.
        key = board.fen()
        if key == self._key:
            return
        self._key = key
        self._asked_at = time.perf_counter()
        self._ready = None
        self._delay.stop()
        self._wanted = (key, board.copy())
        self._pump()
        self._update_thinking()

    def cancel(self) -> None:
        # Forget the request. A search already running finishes, but its move is dropped.
        self._key = None
        self._wanted = None
        self._ready = None
        self._delay.stop()
        self._update_thinking()

    def shutdown(self) -> None:
        # For closing the window: wait for the running search so no thread outlives the app.
        self.cancel()
        self._pool.waitForDone(SHUTDOWN_WAIT_MS)

    def _pump(self) -> None:
        if self._running or self._wanted is None:
            return
        key, board = self._wanted
        self._wanted = None
        self._running = True
        # No search is running here, so changing the engine's settings is safe.
        self._engine.set_difficulty(self._difficulty)
        if self._time_limit is not None:
            self._engine.time_limit = self._time_limit
        self._pool.start(_Search(self._engine, key, board, self._signals))

    def _update_thinking(self) -> None:
        thinking = self._key is not None
        if thinking != self._thinking:
            self._thinking = thinking
            self.thinking_changed.emit(thinking)

    def _deliver(self, key: str, move: chess.Move) -> None:
        if key != self._key:
            return  # the position changed while the move waited
        self._key = None
        self._wanted = None
        self._update_thinking()
        self.move_ready.emit(move)

    def _on_done(self, key: str, move: object) -> None:
        self._running = False
        if key != self._key:
            self._pump()  # a newer request may be waiting
            return
        wait_ms = int((self._min_think - (time.perf_counter() - self._asked_at)) * 1000)
        if wait_ms > 0:
            self._ready = (key, move)
            self._delay.start(wait_ms)
        else:
            self._deliver(key, move)

    def _on_delay(self) -> None:
        if self._ready is None:
            return
        key, move = self._ready
        self._ready = None
        self._deliver(key, move)

    def _on_failed(self, key: str, message: str) -> None:
        self._running = False
        if key == self._key:
            self._key = None
            self._wanted = None
            self._update_thinking()
            self.failed.emit(message)
        else:
            self._pump()
