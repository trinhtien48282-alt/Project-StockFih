# Finds where StockFih spends its time. Run from the project root:
#   uv run python scripts\profile_engine.py --depth 2 --games 2 --top 25
# Pass 1 is a plain timed run (true nodes/s). Pass 2 repeats the SAME games under cProfile
# (slower: profiler overhead inflates every number, but the ranking of functions is what matters).
# Games are seeded, so both passes search the same positions. Measures speed only, not strength.
import argparse
import cProfile
import io
import pstats
import sys
import time

from stockfih.engine.match import OPENINGS, _opening_board, play_game
from stockfih.engine.stockfih import StockFihEngine


class Counting:
    # Wraps an engine and adds up the nodes of every move it chooses.
    def __init__(self, engine: StockFihEngine) -> None:
        self.engine = engine
        self.nodes = 0
        self.moves = 0

    def choose_move(self, board):
        move = self.engine.choose_move(board)
        self.nodes += self.engine.stats.nodes
        self.moves += 1
        return move


def play(depth: int, games: int, max_plies: int) -> tuple[int, int, int]:
    # Returns (nodes, moves, plies) over `games` games, one opening each.
    nodes = moves = plies = 0
    for i in range(games):
        white = Counting(StockFihEngine(depth=depth, seed=2 * i))
        black = Counting(StockFihEngine(depth=depth, seed=2 * i + 1))
        _result, n, _adj = play_game(white, black, _opening_board(OPENINGS[i % len(OPENINGS)]), max_plies)
        nodes += white.nodes + black.nodes
        moves += white.moves + black.moves
        plies += n
    return nodes, moves, plies


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Profile StockFih self-play.")
    parser.add_argument("--depth", type=int, default=2)
    parser.add_argument("--games", type=int, default=2)
    parser.add_argument("--max-plies", type=int, default=60)
    parser.add_argument("--top", type=int, default=25, help="rows of the profile to print")
    args = parser.parse_args(argv)
    if args.depth < 1 or args.games < 1 or args.max_plies < 1 or args.top < 1:
        parser.error("all values must be at least 1")

    start = time.perf_counter()
    nodes, moves, plies = play(args.depth, args.games, args.max_plies)
    seconds = time.perf_counter() - start
    print(f"Plain run: {args.games} game(s), {plies} plies, {moves} searches")
    print(f"  {seconds:.2f} s   {nodes} nodes   {nodes / seconds:.0f} nodes/s   {args.games / seconds:.3f} games/s\n")

    profiler = cProfile.Profile()
    profiler.enable()
    play(args.depth, args.games, args.max_plies)
    profiler.disable()
    for key in ("tottime", "cumulative"):
        out = io.StringIO()
        pstats.Stats(profiler, stream=out).strip_dirs().sort_stats(key).print_stats(args.top)
        print(f"--- profile sorted by {key} ---")
        print(out.getvalue())
    return 0


if __name__ == "__main__":
    sys.exit(main())
