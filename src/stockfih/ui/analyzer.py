import logging
from collections import OrderedDict

import chess
from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from stockfih.engine.analysis import Analysis, analyze
from stockfih.engine.stockfih import StockFihEngine

# Runs engine.analysis.analyze on ONE background thread (Phases 15.3 and 15.4). No search
# logic here. Own engine and own transposition table: it never shares state with EnginePlayer.
# Two kinds of work share the thread and one cache of finished results (fen -> Analysis):
#   request(board)  for the eval bar: only the newest request matters, a stale answer is dropped
#   ensure(board)   for the commentary judge: every position is searched, in order, none dropped
# A position that is already in the cache is never searched twice.
# Fixed depth, deliberately shallow: a judgement compares two searches and is only fair when
# both reached the SAME depth. The time cap is a safety net; a search it cuts short is
# reported with its smaller depth and the judge then skips that move.
# shortcut: a running search cannot be stopped, so it finishes (at most ANALYSIS_SECONDS plus
# one depth-1 pass) and a stale answer is dropped. Upgrade if that slows StockFih's own replies.

ANALYSIS_DEPTH = 3
ANALYSIS_SECONDS = 4.0
CACHE_SIZE = 256
SHUTDOWN_WAIT_MS = 5000


class _Signals(QObject):
    done = Signal(str, object)  # (FEN asked for, Analysis)
    failed = Signal(str, str)  # (FEN asked for, message)


class _Job(QRunnable):
    def __init__(self, engine: StockFihEngine, key: str, board: chess.Board, signals: _Signals) -> None:
        super().__init__()
        self.engine = engine
        self.key = key
        self.board = board  # a private copy
        self.signals = signals

    def run(self) -> None:
        try:
            result = analyze(self.engine, self.board)
        except Exception as error:  # a worker thread must never die silently
            logging.getLogger(__name__).exception("Analysis failed")
            self._send(self.signals.failed, self.key, str(error))
            return
        self._send(self.signals.done, self.key, result)

    def _send(self, signal, *args) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:  # the window was closed while the search was running
            pass


class Analyzer(QObject):
    result_ready = Signal(object)  # Analysis of the position last passed to request()
    failed = Signal(str)  # request() position could not be analysed
    evaluated = Signal(object)  # every finished Analysis, whoever asked for it
    analysis_lost = Signal(str)  # FEN of any position whose analysis failed

    def __init__(
        self,
        parent: QObject | None = None,
        depth: int = ANALYSIS_DEPTH,
        seconds: float | None = ANALYSIS_SECONDS,
    ) -> None:
        super().__init__(parent)
        self._engine = StockFihEngine(depth=depth, time_limit=seconds)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._signals = _Signals(self)
        self._signals.done.connect(self._on_done)  # bound methods keep the slots on the GUI thread
        self._signals.failed.connect(self._on_failed)
        self._cache: OrderedDict[str, Analysis] = OrderedDict()
        self._lost: set[str] = set()
        self._queue: list[tuple[str, chess.Board]] = []  # ensure() work, in order
        self._queued: set[str] = set()
        self._running = False
        self._running_key: str | None = None
        self._key: str | None = None  # position whose analysis the bar wants
        self._wanted: tuple[str, chess.Board] | None = None  # asked for, not started yet

    # --- reading ---

    def cached(self, fen: str) -> Analysis | None:
        return self._cache.get(fen)

    def is_lost(self, fen: str) -> bool:
        return fen in self._lost

    # --- asking ---

    def request(self, board: chess.Board) -> bool:
        # For the eval bar. True when a new analysis was asked for, False when this position is
        # already the one asked for (cancel() forgets it, so a later request runs again).
        key = board.fen()
        if key == self._key:
            return False
        self._key = key
        self._wanted = None
        if key in self._cache:
            # Answer on the next event-loop turn, so the caller can finish what it is doing.
            QTimer.singleShot(0, lambda: self._emit_cached(key))
            return True
        self._wanted = (key, board.copy())
        self._pump()
        return True

    def ensure(self, board: chess.Board) -> None:
        # For the judge: make sure this position gets searched. `evaluated` fires when it is
        # done (or `analysis_lost` if it failed). Nothing happens if it is already known.
        key = board.fen()
        if (
            key in self._cache
            or key in self._queued
            or key == self._running_key
            or key in self._lost
        ):
            return
        self._queue.append((key, board.copy()))
        self._queued.add(key)
        self._pump()

    def cancel(self) -> None:
        # Bar only. A search already running finishes; the bar's answer is dropped.
        self._key = None
        self._wanted = None

    def shutdown(self) -> None:
        self.cancel()
        self._queue.clear()
        self._queued.clear()
        self._pool.waitForDone(SHUTDOWN_WAIT_MS)

    # --- inside ---

    def _emit_cached(self, key: str) -> None:
        if key == self._key and key in self._cache:
            self.result_ready.emit(self._cache[key])

    def _next_job(self) -> tuple[str, chess.Board] | None:
        while self._queue:
            key, board = self._queue.pop(0)
            self._queued.discard(key)
            if key not in self._cache:
                return key, board
        if self._wanted is not None:
            key, board = self._wanted
            self._wanted = None
            if key not in self._cache:
                return key, board
        return None

    def _pump(self) -> None:
        if self._running:
            return
        job = self._next_job()
        if job is None:
            return
        key, board = job
        self._running = True
        self._running_key = key
        self._pool.start(_Job(self._engine, key, board, self._signals))

    def _store(self, key: str, result: Analysis) -> None:
        self._cache[key] = result
        self._cache.move_to_end(key)
        while len(self._cache) > CACHE_SIZE:
            self._cache.popitem(last=False)

    def _on_done(self, key: str, result: object) -> None:
        self._running = False
        self._running_key = None
        self._store(key, result)
        self.evaluated.emit(result)
        if key == self._key:
            self._wanted = None  # this answer is the one the bar wanted
            self.result_ready.emit(result)
        self._pump()

    def _on_failed(self, key: str, message: str) -> None:
        self._running = False
        self._running_key = None
        self._lost.add(key)
        self.analysis_lost.emit(key)
        if key == self._key:
            self._wanted = None
            self.failed.emit(message)
        self._pump()
