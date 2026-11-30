import logging
from dataclasses import dataclass, replace
from pathlib import Path

import chess
from PySide6.QtCore import QByteArray, QSettings, QStandardPaths, Qt, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDockWidget,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from stockfih.chess import pgn as pgn_io
from stockfih.chess.game import Game
from stockfih.engine.analysis import Analysis, bar_fraction, describe, format_eval
from stockfih.personality.session import CommentarySession
from stockfih.personality.settings import PersonalitySettings
from stockfih.profiles import rating
from stockfih.profiles.player import Profile, ProfileStore
from stockfih.profiles.recall import recall
from stockfih.profiles.statistics import compute, outcome_for
from stockfih.ui.analysis_panel import AnalysisPanel, EvalBar
from stockfih.ui.analyzer import Analyzer
from stockfih.ui.app_theme import apply_theme
from stockfih.ui.avatar import load_avatar, save_avatar
from stockfih.ui.chesscom_dialog import ChessComDialog
from stockfih.ui.engine_player import (
    DEFAULT_DIFFICULTY,
    DEFAULT_MIN_THINK,
    DIFFICULTY_NAMES,
    EnginePlayer,
)
from stockfih.ui.leaderboard_dialog import LeaderboardDialog
from stockfih.ui.review_dialog import ReviewDialog
from stockfih.ui.chessboard import BoardWidget
from stockfih.ui.games_dialog import ask_chesscom_pgn
from stockfih.ui.help_dialog import show_shortcuts
from stockfih.ui.dialogs import (
    ask_fen,
    ask_game_info,
    ask_history,
    ask_open_pgn,
    ask_profile,
    ask_save_pgn,
    show_stats,
)
from stockfih.ui.settings_window import ask_settings
from stockfih.ui.sidebar import Sidebar
from stockfih.ui.sounds import Sounds
from stockfih.ui.themes import PIECE_THEMES, SQUARE_THEMES

DEFAULT_VS_ENGINE = False  # StockFih as the opponent, until a profile chooses otherwise
DEFAULT_SHOW_ANALYSIS = False  # eval bar and search info, until a profile chooses otherwise

# StockFih menu choices: (label, stored text). The stored text is what the profile keeps; a
# stored value that is not in the list falls back to the default (stored data is external).
_DIFFICULTY_OPTIONS = tuple((name, name) for name in DIFFICULTY_NAMES)
_MIN_THINK_OPTIONS = (("Instant", "0"), ("1 second", "1"), ("2 seconds", "2"), ("3 seconds", "3"))
_MAX_THINK_OPTIONS = (
    ("Preset default", ""),
    ("1 second", "1"),
    ("2 seconds", "2"),
    ("5 seconds", "5"),
    ("10 seconds", "10"),
)
_CHOICE_DEFAULTS = {
    "difficulty": DEFAULT_DIFFICULTY,
    "think_min": str(int(DEFAULT_MIN_THINK)),
    "think_max": "",
}
MAX_PENDING = 4  # moves waiting for their evaluation; older ones are dropped


@dataclass
class _Pending:
    # A move StockFih may comment on, waiting until the analyzer has measured the position
    # before and after it (Phase 15.4).
    board_ref: chess.Board  # the Game's board object when the move was made
    stack: list[chess.Move]  # the game's moves up to and including this one
    before: chess.Board
    before_fen: str
    after_fen: str
    move: chess.Move
    by: str  # "player" or "stockfih"
    over: bool  # this move ended the game: nothing to analyse after it
    result: str | None
    player_color: str
    player_elo: float | None


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("StockFih")
        self.settings = QSettings("StockFih", "StockFih")
        self.data_dir = Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
        )
        self.store = ProfileStore(self.data_dir / "stockfih.db")
        self.profile = self._start_profile()
        self.choice = {
            "square": next(iter(SQUARE_THEMES)),
            "piece": next(iter(PIECE_THEMES)),
        }
        self.personality = PersonalitySettings()
        self.vs_engine = DEFAULT_VS_ENGINE
        self.show_analysis = DEFAULT_SHOW_ANALYSIS
        self._tracked_board: chess.Board | None = None  # the board object of the current game
        self._greeted = False
        self._pending: list[_Pending] = []
        try:
            self.session: CommentarySession | None = CommentarySession()
        except ValueError:  # a dialogue file is broken: the app still works, silently
            logging.getLogger(__name__).exception("Commentary could not start")
            self.session = None
        self._color_actions: dict[str, QAction] = {}
        self._engine_choices: dict[str, list[tuple[QAction, str]]] = {}
        self._last_saved: str | None = None  # PGN of the last game written to history
        self.game = Game()
        self.board = BoardWidget(self.game)
        self.sounds = Sounds(self)
        self.sounds.set_volume(self.settings.value("volume", 60, type=int))
        self.sidebar = Sidebar()
        self.sidebar.setFixedWidth(240)
        self.engine_player = EnginePlayer(self)
        self.analyzer = Analyzer(self)
        self.eval_bar = EvalBar()
        self.analysis_panel = AnalysisPanel()
        self.commentary_view = QPlainTextEdit()
        self.commentary_view.setReadOnly(True)
        self.commentary_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keep Left/Right for Undo/Redo
        self.commentary_view.setPlaceholderText("StockFih comments here while you play against it.")
        self._mute_box = QCheckBox("Mute commentary")
        self._mute_box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._mute_box.clicked.connect(self._set_muted)
        panel = QWidget()
        panel_layout = QVBoxLayout(panel)
        panel_layout.addWidget(self._mute_box)
        panel_layout.addWidget(self.commentary_view, 1)
        self.commentary_dock = QDockWidget("Commentary", self)
        self.commentary_dock.setObjectName("commentary")  # needed to save and restore its place
        self.commentary_dock.setWidget(panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.commentary_dock)
        self.board.changed.connect(self._refresh)
        self.board.moved.connect(self._play_move_sound)
        self.board.moved.connect(self._record_game)
        self.board.moved.connect(self._on_player_moved)
        self.engine_player.move_ready.connect(self._play_engine_move)
        self.engine_player.failed.connect(self._engine_failed)
        self.engine_player.thinking_changed.connect(self._show_info)
        self.analyzer.result_ready.connect(self._show_analysis)
        self.analyzer.failed.connect(self._analysis_failed)
        self.analyzer.evaluated.connect(self._on_evaluated)
        self.analyzer.analysis_lost.connect(self._on_analysis_lost)

        file_menu = self.menuBar().addMenu("File")
        for label, key, slot in (
            ("Open PGN...", "Ctrl+O", self._open_pgn),
            ("Save PGN...", "Ctrl+S", self._save_pgn),
            ("Load FEN...", "Ctrl+L", self._load_fen),
            ("Copy FEN", "Ctrl+Shift+C", self._copy_fen),
            ("Game info...", "Ctrl+I", self._game_info),
        ):
            action = file_menu.addAction(label)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(slot)

        profile_menu = self.menuBar().addMenu("Profile")
        profile_menu.addAction("New profile...").triggered.connect(self._new_profile)
        profile_menu.addAction("Edit profile...").triggered.connect(self._edit_profile)
        self._switch_menu = profile_menu.addMenu("Switch profile")
        color_menu = profile_menu.addMenu("Play as")
        color_group = QActionGroup(self)
        for color in ("white", "black"):
            action = QAction(color.capitalize(), self)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, c=color: self._set_color(c))
            color_group.addAction(action)
            color_menu.addAction(action)
            self._color_actions[color] = action
        profile_menu.addAction("Game history...").triggered.connect(self._show_history)
        profile_menu.addAction("Statistics...").triggered.connect(self._show_stats)
        profile_menu.aboutToShow.connect(self._fill_switch_menu)
        self._fill_switch_menu()

        stockfih_menu = self.menuBar().addMenu("StockFih")
        self._engine_action = stockfih_menu.addAction("Play against StockFih")
        self._engine_action.setCheckable(True)
        self._engine_action.setShortcut(QKeySequence("Ctrl+E"))
        self._engine_action.triggered.connect(self._toggle_engine)
        self._analysis_action = stockfih_menu.addAction("Show analysis")
        self._analysis_action.setCheckable(True)
        self._analysis_action.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self._analysis_action.triggered.connect(self._toggle_analysis)
        self._mute_action = stockfih_menu.addAction("Mute commentary")
        self._mute_action.setCheckable(True)
        self._mute_action.setShortcut(QKeySequence("Ctrl+M"))
        self._mute_action.triggered.connect(self._set_muted)
        review_action = stockfih_menu.addAction("Review game...")
        review_action.setShortcut(QKeySequence("Ctrl+Shift+R"))
        review_action.triggered.connect(self._review_game)
        stockfih_menu.addSeparator()
        self._add_choices(stockfih_menu, "Difficulty", "difficulty", _DIFFICULTY_OPTIONS)
        self._add_choices(stockfih_menu, "Think at least", "think_min", _MIN_THINK_OPTIONS)
        self._add_choices(stockfih_menu, "Think at most", "think_max", _MAX_THINK_OPTIONS)

        chesscom_menu = self.menuBar().addMenu("Chess.com")
        chesscom_menu.addAction("Look up player...").triggered.connect(self._chesscom_lookup)
        chesscom_menu.addAction("Leaderboards...").triggered.connect(self._chesscom_leaderboards)
        chesscom_menu.addAction("Browse games...").triggered.connect(self._chesscom_games)

        view = self.menuBar().addMenu("View")
        settings_action = view.addAction("Settings...")
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.triggered.connect(self._open_settings)
        view.addAction(self.commentary_dock.toggleViewAction())

        help_menu = self.menuBar().addMenu("Help")
        help_action = help_menu.addAction("Keyboard shortcuts")
        help_action.setShortcut(QKeySequence("F1"))
        help_action.triggered.connect(lambda: show_shortcuts(self))
        help_menu.addAction("Open log folder").triggered.connect(self._open_logs)

        side = QVBoxLayout()
        side.addWidget(self.sidebar, 1)
        side.addWidget(self.analysis_panel)
        controls = (
            ("New game", ("Ctrl+N",), self._act(self.game.new_game)),
            ("Restart", ("Ctrl+R",), self._act(self.game.restart)),
            ("Undo", ("Ctrl+Z", "Left"), self._act(self.game.undo)),
            ("Redo", ("Ctrl+Y", "Right"), self._act(self.game.redo, forward=True)),
            ("Flip board", ("F",), self._flip),
        )
        for label, keys, slot in controls:
            button = QPushButton(f"{label} ({keys[0]})")
            button.clicked.connect(slot)
            side.addWidget(button)
            for key in keys:
                QShortcut(QKeySequence(key), self, activated=slot)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.addWidget(self.eval_bar)
        layout.addWidget(self.board, 1)
        layout.addLayout(side)
        self.setCentralWidget(root)
        saved = self.settings.value("geometry")
        if not (
            isinstance(saved, (QByteArray, bytes)) and self.restoreGeometry(QByteArray(saved))
        ):
            self.resize(1260, 760)
        state = self.settings.value("state")
        if isinstance(state, (QByteArray, bytes)):
            self.restoreState(QByteArray(state))
        self._apply_prefs()
        self._show_profile()
        self._refresh()

    def closeEvent(self, event) -> None:
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("state", self.saveState())
        self.engine_player.shutdown()  # wait for a search in progress, so no thread outlives us
        self.analyzer.shutdown()
        self.store.close()
        super().closeEvent(event)

    # --- profiles ---

    def _start_profile(self) -> Profile:
        profiles = self.store.profiles()
        if not profiles:
            return self.store.create("Player")  # rename it via Profile > Edit profile
        saved = self.settings.value("profile", 0, type=int)
        return next((p for p in profiles if p.id == saved), profiles[0])

    def _avatar_file(self, profile: Profile) -> Path:
        return self.data_dir / "avatars" / f"{profile.id}.png"

    def _show_profile(self) -> None:
        self.sidebar.set_profile(self.profile.username, load_avatar(self._avatar_file(self.profile)))

    def _set_avatar(self, profile: Profile, image: Path | None) -> None:
        if image is None:
            return
        try:
            save_avatar(image, self._avatar_file(profile))
        except ValueError as error:
            QMessageBox.warning(self, "Avatar", str(error))

    def _switch(self, profile: Profile) -> None:
        self.profile = profile
        self.settings.setValue("profile", profile.id)
        self._apply_prefs()
        self._show_profile()
        self._sync_engine()  # this profile may play against StockFih, or as the other colour
        self._sync_analysis()  # and may have the analysis on or off
        self._sync_commentary()

    def _fill_switch_menu(self) -> None:
        self._switch_menu.clear()
        group = QActionGroup(self._switch_menu)
        for profile in self.store.profiles():
            # "&" would turn the next letter into a menu shortcut, so double it.
            action = self._switch_menu.addAction(profile.username.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(profile.id == self.profile.id)
            group.addAction(action)
            action.triggered.connect(lambda _=False, p=profile: self._switch(p))

    def _new_profile(self) -> None:
        result = ask_profile(self, "New profile")
        if result is None:
            return
        name, image = result
        try:
            profile = self.store.create(name)
        except ValueError as error:
            QMessageBox.warning(self, "New profile", str(error))
            return
        self._set_avatar(profile, image)
        self._switch(profile)

    def _edit_profile(self) -> None:
        result = ask_profile(self, "Edit profile", self.profile.username)
        if result is None:
            return
        name, image = result
        try:
            self.profile = self.store.rename(self.profile.id, name)
        except ValueError as error:
            QMessageBox.warning(self, "Edit profile", str(error))
            return
        self._set_avatar(self.profile, image)
        self._show_profile()

    def _show_history(self) -> None:
        pgn = ask_history(self, self.store.games(self.profile.id))
        if pgn is None:
            return
        try:
            self.game.load_pgn(pgn)
        except ValueError as error:
            QMessageBox.warning(self, "Game history", str(error))
            return
        self.board.refresh()

    def _record_game(self) -> None:
        # Runs after a move on the board (the player's, or StockFih's reply). Only games finished
        # by a move are recorded: stepping to the end of an imported game with Redo is not a
        # played game.
        if self.game.outcome() is None:
            return
        pgn = self.game.export_pgn()
        if pgn == self._last_saved:  # same finish reached again after Undo
            return
        self._last_saved = pgn
        info = self.game.info()
        self.store.add_game(
            self.profile.id, pgn, self.game.result(), info["White"], info["Black"], self._color()
        )
        # A game against StockFih also moves the player's StockFih rating. The opponent's
        # number is the personality setting "StockFih assumed rating": it is set by the user,
        # not measured, so without it no rated result is stored.
        elo = self.personality.stockfih_elo
        if self.vs_engine and elo:
            score = rating.SCORES.get(outcome_for(self.game.result(), self._color()))
            if score is not None:
                self.store.add_rated_result(self.profile.id, float(elo), score)

    def _chesscom_lookup(self) -> None:
        ChessComDialog(self).exec()

    def _chesscom_leaderboards(self) -> None:
        LeaderboardDialog(self).exec()

    def _chesscom_games(self) -> None:
        pgn = ask_chesscom_pgn(self)
        if pgn is None:
            return
        try:
            self.game.load_pgn(pgn)
        except ValueError as error:
            QMessageBox.warning(self, "Chess.com games", str(error))
            return
        self.board.refresh()

    def _open_logs(self) -> None:
        folder = self.data_dir / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # --- settings and per-profile preferences ---

    def _open_settings(self) -> None:
        values = {
            "theme": self.settings.value("theme", "System", type=str),
            "square": self.choice["square"],
            "piece": self.choice["piece"],
            "animate": self.board.animate,
            "sound": self.sounds.enabled,
            "volume": self.sounds.volume,
            "personality": self.personality
        }
        new = ask_settings(self, values)
        if new is None:
            return
        # App-wide settings: stored in QSettings, not per profile.
        self.settings.setValue("theme", new["theme"])
        apply_theme(new["theme"])
        self.settings.setValue("volume", new["volume"])
        self.sounds.set_volume(new["volume"])
        # Per-profile settings: stored in the profile database.
        self._choose("square", new["square"])
        self._choose("piece", new["piece"])
        self._flag("animate", self.board, "animate", new["animate"])
        self._flag("sound", self.sounds, "enabled", new["sound"])
        self.personality = new["personality"]
        self.store.set_pref(self.profile.id, "personality", self.personality.to_json())
        self._apply_personality()

    def _flag(self, key: str, target, attr: str, on: bool) -> None:
        setattr(target, attr, on)
        self.store.set_pref(self.profile.id, key, "1" if on else "0")

    def _apply_prefs(self) -> None:
        # Load the active profile's settings. Stored values are external data: unknown -> default.
        for key, themes in (("square", SQUARE_THEMES), ("piece", PIECE_THEMES)):
            name = self.store.pref(self.profile.id, key)
            self.choice[key] = name if name in themes else next(iter(themes))
        self.board.animate = self.store.pref(self.profile.id, "animate", "1") == "1"
        self.sounds.enabled = self.store.pref(self.profile.id, "sound", "1") == "1"
        self.vs_engine = (
            self.store.pref(self.profile.id, "vs_engine", "1" if DEFAULT_VS_ENGINE else "0") == "1"
        )
        self._engine_action.setChecked(self.vs_engine)
        self.show_analysis = (
            self.store.pref(self.profile.id, "analysis", "1" if DEFAULT_SHOW_ANALYSIS else "0") == "1"
        )
        self._analysis_action.setChecked(self.show_analysis)
        for key, entries in self._engine_choices.items():
            current = self._engine_choice(key)
            for action, text in entries:
                action.setChecked(text == current)
        self._configure_engine()
        self.personality = PersonalitySettings.from_json(self.store.pref(self.profile.id, "personality"))
        self._apply_personality()
        self._color_actions[self._color()].setChecked(True)
        self._apply_themes()

    def _color(self) -> str:
        color = self.store.pref(self.profile.id, "color", "white")
        return color if color in self._color_actions else "white"

    def _set_color(self, color: str) -> None:
        self.store.set_pref(self.profile.id, "color", color)
        self._sync_engine()  # StockFih now plays the other side
        self._sync_analysis()
        self._sync_commentary()

    def _show_stats(self) -> None:
        games = self.store.games(self.profile.id)
        show_stats(self, compute(games), games[:10], self.store.rating_history(self.profile.id))

    def _choose(self, key: str, name: str) -> None:
        self.choice[key] = name
        self.store.set_pref(self.profile.id, key, name)
        self._apply_themes()

    def _apply_themes(self) -> None:
        self.board.set_themes(
            SQUARE_THEMES[self.choice["square"]], PIECE_THEMES[self.choice["piece"]]
        )

    # --- StockFih as the opponent ---

    def _add_choices(
        self, menu: QMenu, title: str, key: str, options: tuple[tuple[str, str], ...]
    ) -> None:
        # A submenu of radio items. Each item stores its text in the profile under `key`.
        submenu = menu.addMenu(title)
        group = QActionGroup(self)
        entries = []
        for label, text in options:
            action = QAction(label, self)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, k=key, t=text: self._set_engine_choice(k, t))
            group.addAction(action)
            submenu.addAction(action)
            entries.append((action, text))
        self._engine_choices[key] = entries

    def _engine_choice(self, key: str) -> str:
        value = self.store.pref(self.profile.id, key, _CHOICE_DEFAULTS[key])
        allowed = {text for _action, text in self._engine_choices[key]}
        return value if value in allowed else _CHOICE_DEFAULTS[key]

    def _set_engine_choice(self, key: str, text: str) -> None:
        self.store.set_pref(self.profile.id, key, text)
        self._configure_engine()

    def _configure_engine(self) -> None:
        # Takes effect from the engine's next search; one in progress is left alone.
        longest = self._engine_choice("think_max")
        self.engine_player.configure(
            self._engine_choice("difficulty"),
            float(self._engine_choice("think_min")),
            float(longest) if longest else None,
        )

    def _human_color(self) -> chess.Color:
        return chess.WHITE if self._color() == "white" else chess.BLACK

    def _engine_due(self) -> bool:
        # StockFih moves when it is on, the game is not over, it is its side's turn, and the
        # player is not stepping through moves: after Undo, Redo is available and StockFih waits,
        # so Undo goes back instead of the engine instantly moving again.
        # shortcut: reads Game._redo. Add Game.can_redo if more of the UI needs it.
        return (
            self.vs_engine
            and not self.game._redo
            and self.game.outcome() is None
            and self.game.board.turn != self._human_color()
        )

    def _sync_engine(self) -> None:
        # Call after anything that can change whose move it is. Asks the engine for a move, or
        # cancels the request, and locks the board while StockFih is to move.
        due = self._engine_due()
        self.board.setEnabled(not due)
        if due:
            self.engine_player.request(self.game.board)
        else:
            self.engine_player.cancel()

    def _toggle_engine(self, on: bool) -> None:
        self._flag("vs_engine", self, "vs_engine", on)
        self._sync_engine()
        self._sync_analysis()
        self._sync_commentary()

    def _play_engine_move(self, move: chess.Move) -> None:
        # The position may have changed while the engine thought; never play a stale move.
        if not self._engine_due() or move not in self.game.board.legal_moves:
            return
        self.game.move(move.from_square, move.to_square, move.promotion)
        self.board.refresh(animate=True)
        self._play_move_sound()
        self._record_game()
        self._commentary_move("stockfih")

    def _engine_failed(self, message: str) -> None:
        # Switch StockFih off so the board is never left locked on its turn.
        self._engine_action.setChecked(False)
        self._flag("vs_engine", self, "vs_engine", False)
        self._sync_engine()
        QMessageBox.warning(self, "StockFih", f"The engine failed, so it was switched off.\n{message}")

    # --- analysis: eval bar, best move, search info (Phase 15.3) ---

    def _toggle_analysis(self, on: bool) -> None:
        self._flag("analysis", self, "show_analysis", on)
        self._sync_analysis()

    def _flip(self) -> None:
        self.board.flip()
        self.eval_bar.set_flipped(self.board.flipped)

    def _sync_analysis(self) -> None:
        # Call after anything that can change the position. Analysis runs only while the player
        # may move: while StockFih is to move its own search has the CPU, and a finished game
        # has nothing to analyse.
        on = self.show_analysis
        self.eval_bar.setVisible(on)
        self.analysis_panel.setVisible(on)
        if not on:
            self.analyzer.cancel()
            return
        if self.game.outcome() is not None or self._engine_due():
            self.analyzer.cancel()
            self.analysis_panel.setText(
                "Game over." if self.game.outcome() is not None else "StockFih is to move."
            )
            return
        if self.analyzer.request(self.game.board):
            self.analysis_panel.setText("Analyzing...")  # the bar keeps its value until the new one lands

    def _show_analysis(self, result: Analysis) -> None:
        if result.fen != self.game.board.fen():
            return  # the position changed after this was asked for
        self.eval_bar.set_value(
            bar_fraction(result.white_cp), format_eval(result.white_cp), animate=self.board.animate
        )
        self.analysis_panel.setText(describe(result))

    def _analysis_failed(self, message: str) -> None:
        self.analysis_panel.setText(f"Analysis failed: {message}")

    # --- commentary (Phase 15.4) ---
    # StockFih comments only while you play against it. A move is described at once from the
    # board; it is JUDGED (blunder, mistake...) only when the analyzer has measured the position
    # before and after it at the same depth. No measurement, no judgement.

    def _commentary_active(self) -> bool:
        return self.session is not None and self.vs_engine and not self.personality.muted

    def _apply_personality(self) -> None:
        self._mute_action.setChecked(self.personality.muted)
        self._mute_box.setChecked(self.personality.muted)
        if self.session is None:
            return
        try:
            self.session.configure(self.personality)
        except ValueError:
            logging.getLogger(__name__).exception("Commentary settings could not be applied")

    def _set_muted(self, on: bool) -> None:
        self.personality = replace(self.personality, muted=on)
        self.store.set_pref(self.profile.id, "personality", self.personality.to_json())
        self._apply_personality()

    def _say(self, text: str, ply: int | None = None) -> None:
        self.commentary_view.appendPlainText(f"[{ply}] {text}" if ply else text)

    def _player_elo(self) -> float | None:
        return rating.current(self.store.rating_history(self.profile.id))

    def _sync_commentary(self) -> None:
        # Call after anything that can start a new game or change the sides. A new game is a new
        # board object (new game, restart, FEN, PGN); Undo and Redo keep the same one.
        board = self.game.board
        if board is not self._tracked_board:
            self._tracked_board = board
            self._pending.clear()
            self._greeted = False
            if self.session is not None:
                self.session.reset(not self._human_color())
            if self.commentary_view.toPlainText():
                self._say("--- new game ---")
        if self.session is None:
            return
        self.session.set_stockfih_color(not self._human_color())
        if (
            not self._greeted
            and self._commentary_active()
            and not board.move_stack
            and not self.game._redo
            and self.game.outcome() is None
        ):
            self._greeted = True
            habit, streak = recall(self.store, self.profile.id, self._color())
            line = self.session.start_line(habit, streak, self._player_elo())
            if line:
                self._say(line)

    def _on_player_moved(self) -> None:
        self._commentary_move("player")

    def _commentary_move(self, by: str) -> None:
        if not self._commentary_active():
            return
        board = self.game.board
        if not board.move_stack:
            return
        before = board.copy()
        move = before.pop()
        over = self.game.outcome() is not None
        self._pending.append(
            _Pending(
                board_ref=board,
                stack=list(board.move_stack),
                before=before,
                before_fen=before.fen(),
                after_fen=board.fen(),
                move=move,
                by=by,
                over=over,
                result=self.game.result() if over else None,
                player_color=self._color(),
                player_elo=self._player_elo(),
            )
        )
        del self._pending[:-MAX_PENDING]
        self.analyzer.ensure(before)
        if not over:  # a finished game has no position left to analyse
            self.analyzer.ensure(board)
        self._resolve_pending()

    def _on_evaluated(self, _result=None) -> None:
        self._resolve_pending()

    def _on_analysis_lost(self, _fen: str = "") -> None:
        self._resolve_pending()

    def _still_in_game(self, item: _Pending) -> bool:
        board = self.game.board
        return board is item.board_ref and board.move_stack[: len(item.stack)] == item.stack

    def _resolve_pending(self) -> None:
        # Oldest first, so lines come out in game order.
        while self._pending:
            item = self._pending[0]
            a = self.analyzer.cached(item.before_fen)
            b = None if item.over else self.analyzer.cached(item.after_fen)
            if a is None and not self.analyzer.is_lost(item.before_fen):
                return
            if not item.over and b is None and not self.analyzer.is_lost(item.after_fen):
                return
            self._pending.pop(0)
            if self.session is None or not self._commentary_active() or not self._still_in_game(item):
                continue
            # A judgement needs both scores from the same depth: otherwise say nothing about quality.
            comparable = a is not None and b is not None and a.depth == b.depth
            try:
                line = self.session.move_line(
                    item.before,
                    item.move,
                    item.by,
                    a.white_cp if comparable else None,
                    b.white_cp if comparable else None,
                    item.result,
                    item.player_color,
                    item.player_elo,
                )
            except ValueError:
                logging.getLogger(__name__).exception("Commentary failed")
                continue
            if line:
                self._say(line, len(item.stack))

    # --- game review (Phase 16.1) ---

    def _review_game(self) -> None:
        # Reviews the whole game, including moves that Undo stepped back over.
        try:
            board, moves, _headers = pgn_io.import_pgn(self.game.export_pgn())
        except ValueError as error:
            QMessageBox.warning(self, "Game review", str(error))
            return
        if not moves:
            QMessageBox.information(self, "Game review", "There are no moves to review yet.")
            return
        ReviewDialog(self, board, moves).exec()

    # --- game ---

    def _act(self, change, forward: bool = False):
        # forward=True: stepping ahead in the game (redo), so slide the piece and play a sound.
        def run() -> None:
            done = change()
            self.board.refresh(animate=forward and bool(done))
            if forward and done:
                self._play_move_sound()

        return run

    def _play_move_sound(self) -> None:
        if self.game.outcome() is not None:
            self.sounds.play("end")
        elif self.game.last_capture:
            self.sounds.play("capture")
        else:
            self.sounds.play("move")

    def _open_pgn(self) -> None:
        path = ask_open_pgn(self)
        if path is None:
            return
        try:
            self.game.load_pgn(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Open PGN", str(error))
            return
        self.board.refresh()

    def _save_pgn(self) -> None:
        path = ask_save_pgn(self)
        if path is None:
            return
        try:
            path.write_text(self.game.export_pgn(), encoding="utf-8")
        except OSError as error:
            QMessageBox.warning(self, "Save PGN", str(error))

    def _load_fen(self) -> None:
        fen = ask_fen(self)
        if fen is None:
            return
        try:
            self.game.load_fen(fen)
        except ValueError as error:
            QMessageBox.warning(self, "Load FEN", str(error))
            return
        self.board.refresh()

    def _copy_fen(self) -> None:
        QApplication.clipboard().setText(self.game.board.fen())
        self.statusBar().showMessage("FEN copied to clipboard", 3000)

    def _game_info(self) -> None:
        values = ask_game_info(self, self.game.info(), self.game.extra_info())
        if values is None:
            return
        try:
            self.game.set_info(values)
        except ValueError as error:
            QMessageBox.warning(self, "Game info", str(error))
            return
        self._refresh()

    def _show_info(self, _thinking: bool = False) -> None:
        status = self.game.status()
        if self.engine_player.thinking:
            status += "\nStockFih is thinking..."
        self.sidebar.set_info(status, self.game.history_text())

    def _refresh(self) -> None:
        if not self.game.board.move_stack:
            self._last_saved = None  # fresh game: its finish is a new record
        self.setWindowTitle(self.game.title())
        self._show_info()
        self._sync_engine()
        self._sync_analysis()
        self._sync_commentary()
