"""collect_demonstrations.py with random moves balanced by piece type, king left out.

    COLLECT=/repro/collect_balanced.py SEED=1000000 repro/run.sh collect r4b 2500 -

Upstream MoveSampler draws a sparse position and then any executable move. With only
2 to 8 extra pieces the king has the most moves, so 55% of r4 moved the king. Here
episode i must move PIECES[i % 5]; positions are redrawn until that piece type has an
executable move. Everything else (layout, looks, expert, recorder) is upstream code.
The patch sits at module level so the spawned collection workers, which re-import
this file as __mp_main__, get it too.
"""
import sys

import chess
from chess_sim.tasks import MoveSampler, MoveTask

PIECES = (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
_upstream = MoveSampler.sample


def balanced(self, env, rng, index=0):
    if self.moves:
        return _upstream(self, env, rng, index)
    want = PIECES[index % len(PIECES)]
    while True:
        board = self.position.sample(rng)
        env.reset(board.board_fen(), rng=rng if self.randomize_layout else None)
        candidates = [m for m in env.executable_moves()
                      if env.position.piece_type_at(m.from_square) == want]
        if candidates:
            return MoveTask.from_move(rng.choice(candidates))


MoveSampler.sample = balanced

if __name__ == "__main__":
    sys.path.insert(0, "examples")
    import collect_demonstrations
    collect_demonstrations.main()
