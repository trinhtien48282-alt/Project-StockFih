from dataclasses import dataclass

import chess

from stockfih.engine.stockfih import MATE, MATE_BOUND, StockFihEngine

# Analysis of one position (Phase 15.3): runs ONE search with the engine it is given and
# reports the engine's own numbers. Nothing is estimated or made up. No GUI imports.
# The score is StockFih's evaluation at the depth it reached. It is NOT a rating and not
# Chess.com's or any other engine's evaluation.
CLAMP_CP = 1000  # the eval bar is full at this many centipawns; a forced mate fills it


@dataclass(frozen=True)
class Analysis:
    fen: str  # the position that was analysed
    white_cp: int  # centipawns from White's point of view; beyond MATE_BOUND = forced mate
    best_san: str  # best move for the side to move
    depth: int  # deepest pass that finished
    nodes: int
    seconds: float
    nps: float | None  # None when no time was measured

    @property
    def mate_moves(self) -> int | None:
        # Moves until mate: positive when White mates, negative when Black does. None if no mate.
        if abs(self.white_cp) < MATE_BOUND:
            return None
        moves = (MATE - abs(self.white_cp) + 1) // 2
        return moves if self.white_cp > 0 else -moves


def analyze(engine: StockFihEngine, board: chess.Board) -> Analysis:
    # `board` is left unchanged. ValueError when there is no legal move (game over).
    # Use an engine without an opening book: a book move carries no score.
    move = engine.choose_move(board)
    if engine.score is None:
        raise ValueError("The engine gave no score (opening book move).")
    san = board.san(move)
    stats = engine.stats
    return Analysis(
        fen=board.fen(),
        white_cp=engine.score if board.turn == chess.WHITE else -engine.score,
        best_san=san,
        depth=engine.reached_depth,
        nodes=stats.nodes,
        seconds=stats.seconds,
        nps=stats.nps,
    )


def format_eval(white_cp: int) -> str:
    # "+0.35", "-1.20", "M3" (White mates in 3), "-M3" (Black mates in 3).
    if abs(white_cp) >= MATE_BOUND:
        moves = (MATE - abs(white_cp) + 1) // 2
        return f"M{moves}" if white_cp > 0 else f"-M{moves}"
    return f"{white_cp / 100:+.2f}"


def bar_fraction(white_cp: int) -> float:
    # Share of the eval bar that belongs to White, 0 to 1. Linear up to +-CLAMP_CP.
    if white_cp >= MATE_BOUND:
        return 1.0
    if white_cp <= -MATE_BOUND:
        return 0.0
    return 0.5 + max(-CLAMP_CP, min(CLAMP_CP, white_cp)) / (2 * CLAMP_CP)


def describe(a: Analysis) -> str:
    lines = [
        f"Eval: {format_eval(a.white_cp)} (White's view)",
        f"Best move: {a.best_san}",
        f"Depth: {a.depth}",
        f"Nodes: {a.nodes:,}",
        f"Time: {a.seconds:.2f} s",
    ]
    if a.nps is not None:
        lines.append(f"Speed: {a.nps:,.0f} nodes/s")
    lines.append("StockFih's own search. Not a rating.")
    return "\n".join(lines)
