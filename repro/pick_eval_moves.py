"""Fixed evaluation move lists for R4: trained moves and held-out moves.

    python repro/pick_eval_moves.py embryo_lab_chess_so101/datasets out.json

trained: distinct moves in r4c's instructions ("pick up the piece on a4 and place it
on b2"); held-out: distinct successful moves under r4_heldout/ and r4b_heldout/. Draws
96 of each with random.Random(0), so the per-checkpoint evals (first 16) and the final
96-episode evals (4 slices of 24) score the same moves every time.
"""
import json
import random
import re
import sys
from pathlib import Path

import pandas as pd

D, out = Path(sys.argv[1]), Path(sys.argv[2])
tasks = pd.read_parquet(D / "lerobot/r4c/meta/tasks.parquet").reset_index()
col = "task" if "task" in tasks.columns else tasks.columns[0]
trained = sorted({"".join(re.findall(r"\b[a-h][1-8]\b", t)[:2]) for t in tasks[col]})
held = sorted({json.loads(m.read_text())["move"] for name in ("r4_heldout", "r4b_heldout")
               for m in (D / name).rglob("meta.json") if json.loads(m.read_text()).get("success")})
assert not set(trained) & set(held), "held-out move found in r4c"
rng = random.Random(0)
lists = {"trained": rng.sample(trained, 96), "heldout": rng.sample(held, 96)}
out.write_text(json.dumps(lists, indent=1))
print(f"trained {len(trained)} distinct, held-out {len(held)} distinct -> {out}")
