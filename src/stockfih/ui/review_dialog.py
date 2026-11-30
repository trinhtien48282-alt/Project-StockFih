import logging
import threading

import chess
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from stockfih.review.game_review import REVIEW_DEPTH, ReviewCancelled, format_report, review_game

# Game review window (Phase 16.1). The search runs on one background thread, so the window
# never freezes. No search logic here: it hands the game to review_game and shows its report.
# Closing the window asks the worker to stop; it stops between positions.
# shortcut: a search in progress cannot be interrupted, so closing can take a few seconds.
WAIT_MS = 15000


class _Signals(QObject):
    progress = Signal(int, int)  # (positions done, total)
    done = Signal(object)  # list[MoveReview]
    failed = Signal(str)


class _Worker(QRunnable):
    def __init__(self, board: chess.Board, moves: list[chess.Move], signals: _Signals, stop: threading.Event) -> None:
        super().__init__()
        self.board = board
        self.moves = moves
        self.signals = signals
        self.stop = stop

    def run(self) -> None:
        try:
            reviews = review_game(
                self.board,
                self.moves,
                on_progress=lambda done, total: self._send(self.signals.progress, done, total),
                should_stop=self.stop.is_set,
            )
        except ReviewCancelled:
            return
        except Exception as error:  # a worker thread must never die silently
            logging.getLogger(__name__).exception("Game review failed")
            self._send(self.signals.failed, str(error))
            return
        self._send(self.signals.done, reviews)

    def _send(self, signal, *args) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:  # the dialog was closed while the review was running
            pass


class ReviewDialog(QDialog):
    def __init__(self, parent: QWidget, board: chess.Board, moves: list[chess.Move]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Game review")
        self.resize(540, 600)
        self.status = QLabel(f"Analyzing... 0 / {len(moves) + 1} positions")
        self.bar = QProgressBar()
        self.bar.setRange(0, len(moves) + 1)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.button = QPushButton("Cancel")
        self.button.setAutoDefault(False)
        row = QHBoxLayout()
        row.addWidget(self.status, 1)
        row.addWidget(self.button)
        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(self.bar)
        layout.addWidget(self.output, 1)
        self.button.clicked.connect(self.reject)
        self._stop = threading.Event()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        signals = _Signals(self)
        signals.progress.connect(self._progress)  # bound methods keep the slots on the GUI thread
        signals.done.connect(self._done)
        signals.failed.connect(self._failed)
        self._pool.start(_Worker(board.copy(), list(moves), signals, self._stop))

    def _progress(self, done: int, total: int) -> None:
        self.bar.setValue(done)
        self.status.setText(f"Analyzing... {done} / {total} positions")

    def _done(self, reviews: list) -> None:
        self.bar.setValue(self.bar.maximum())
        self.status.setText("Done.")
        self.output.setPlainText(format_report(reviews, REVIEW_DEPTH))  # plain text: names/moves are data
        self.button.setText("Close")

    def _failed(self, message: str) -> None:
        self.status.setText(f"Review failed: {message}")
        self.button.setText("Close")

    def reject(self) -> None:
        self._stop.set()
        self._pool.waitForDone(WAIT_MS)
        super().reject()
