"""Which piece each evaluated episode asked the arm to move, and success by piece type.

    python repro/piece_types.py outputs/r3_pi05/eval_008000_n24_nominal_s*.json ...

evaluate_policy.py reports the move but not the piece. The task draw uses only
random.Random(seed) (rollout.evaluate), never the policy, so replaying the sampler
with the report's seed and layout flag rebuilds every episode's board. Each replayed
move is checked against the report. Writes <report>.pieces.json (one symbol per
episode) and prints success / toppled / right piece per piece type.
Seed comes from the _sNNN suffix (default 100); "nominal" in the name means --nominal-layout.
"""
import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

import chess
from chess_sim import ChessSimEnv, EnvConfig, MoveSampler

NAMES = {"P": "pawn", "N": "knight", "B": "bishop", "R": "rook", "Q": "queen"}


def replay(path: Path, env) -> list[str]:
    rs = json.loads(path.read_text())["results"]
    moves = []
    for r in rs:
        m = r["task"]["from_square"] + r["task"]["to_square"]
        if m in moves:
            break
        moves.append(m)
    seed = int(re.search(r"_s(\d+)", path.name).group(1)) if re.search(r"_s(\d+)", path.name) else 100
    sampler = MoveSampler(moves=tuple(moves), randomize_layout="nominal" not in path.name)
    rng = random.Random(seed)
    pieces = []
    for i, r in enumerate(rs):
        task = sampler.sample(env, rng, i)
        assert (task.from_square, task.to_square) == (r["task"]["from_square"], r["task"]["to_square"]), (path, i)
        pieces.append(env.position.piece_at(chess.parse_square(r["task"]["from_square"])).symbol())
    return pieces


if __name__ == "__main__":
    env = ChessSimEnv(EnvConfig())
    table = defaultdict(lambda: [0, 0, 0, 0])   # n, success, toppled, right piece
    for p in map(Path, sys.argv[1:]):
        pieces = replay(p, env)
        p.with_suffix(".pieces.json").write_text(json.dumps(pieces))
        for piece, r in zip(pieces, json.loads(p.read_text())["results"]):
            t = table[piece]
            t[0] += 1; t[1] += r["success"]; t[2] += not r["upright"]; t[3] += r["picked"] == r["task"]["from_square"]
    print("| piece | n | success | toppled | right piece |")
    for piece, (n, ok, top, right) in sorted(table.items(), key=lambda kv: -kv[1][0]):
        print(f"| {NAMES[piece]} | {n} | {ok}/{n} ({ok / n:.0%}) | {top} | {right} |")
