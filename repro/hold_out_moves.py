"""Move a fixed ~10% of move instructions out of a recorded dataset before export.

    python repro/hold_out_moves.py embryo_lab_chess_so101/datasets/r4

An episode is held out when md5 of its UCI move (meta.json "move") falls in the held-out
tenth. The rule depends only on the move string, so it is the same for any collection and
any seed, and the evaluator can be pointed at held-out moves with --only-moves. Held-out
episodes go to <dataset>_heldout/ with the same relative paths; the training export never
sees them. Every square still appears in training (as part of other moves), so this tests
unseen *combinations* of square names, not unseen squares.
"""
import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path


def held_out(move: str) -> bool:
    return int(hashlib.md5(move.encode()).hexdigest(), 16) % 10 == 0


def main(root: Path):
    dest = root.with_name(root.name + "_heldout")
    kept, out = Counter(), Counter()
    for meta in sorted(root.rglob("meta.json")):
        move = json.loads(meta.read_text())["move"]
        if held_out(move):
            target = dest / meta.parent.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(meta.parent), target)
            out[move] += 1
        else:
            kept[move] += 1
    print(f"kept {sum(kept.values())} episodes / {len(kept)} moves; "
          f"held out {sum(out.values())} episodes / {len(out)} moves -> {dest}")
    assert not set(kept) & set(out)


if __name__ == "__main__":
    assert held_out("e2e4") in (True, False)
    main(Path(sys.argv[1]))
