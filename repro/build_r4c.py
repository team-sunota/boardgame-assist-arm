"""R4 training set without the king glut: r4 with most king moves dropped, plus r4b.

    python /repro/build_r4c.py datasets --keep-kings 500     # in the image, cwd /workspace

r4 drew any executable move and 55% of it moved the king; r4b (collect_balanced.py) has
no king moves and equal pawn/knight/bishop/rook/queen. Steps:
1. map LeRobot r4 episodes back to their raw recordings: export_dataset.py walks the
   episode dirs in sorted order and skips failures, so the k-th exported episode is the
   k-th successful dir (checked against every episode's instruction)
2. keep --keep-kings random king episodes of r4, delete the rest (r4_trim)
   episodes whose video came out short (audit_dataset.video_mismatch) go too, from
   r4 and from r4b: their tail images belong to the next episode
3. merge r4_trim + r4b into r4c and recompute the numeric stats from the frames: merging
   averages per-dataset quantiles, and pi0.5 normalizes state/action by q01/q99
"""
import argparse
import json
import os
import random
from collections import Counter

import chess
from audit_dataset import video_mismatch
from lerobot.datasets.compute_stats import aggregate_stats  # noqa: F401  (import check)
from lerobot.datasets.dataset_tools import delete_episodes, merge_datasets, recompute_stats
from lerobot.datasets.io_utils import write_stats
from lerobot.datasets.lerobot_dataset import LeRobotDataset


def successful_dirs(root):
    dirs = sorted(base for base, _, files in os.walk(root) if "meta.json" in files and "data.npz" in files)
    metas = [json.load(open(os.path.join(d, "meta.json"))) for d in dirs]
    return [m for m in metas if m.get("success")]


def piece(meta):
    return chess.Board(meta["fen"]).piece_at(chess.parse_square(meta["move"][:2])).symbol().upper()


def composition(metas):
    c = Counter(piece(m) for m in metas)
    return {k: f"{v} ({v / len(metas):.0%})" for k, v in c.most_common()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets")
    ap.add_argument("--keep-kings", type=int, default=500)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    D, L = a.datasets, os.path.join(a.datasets, "lerobot")

    r4 = LeRobotDataset("local/r4", root=f"{L}/r4")
    metas = successful_dirs(f"{D}/r4")
    tasks = [r4.meta.episodes[i]["tasks"][0] for i in range(r4.meta.total_episodes)]
    assert len(metas) == len(tasks), (len(metas), len(tasks))
    assert all(m["instruction"] == t for m, t in zip(metas, tasks)), "export order mismatch"

    bad4 = set(video_mismatch(r4.root, r4.meta.info))
    kings = [i for i, m in enumerate(metas) if piece(m) == "K" and i not in bad4]
    keep = set(random.Random(a.seed).sample(kings, a.keep_kings))
    drop = sorted((set(kings) - keep) | bad4)
    print(f"r4 {len(metas)} episodes, {len(kings)} good king; dropping {len(drop)} ({len(bad4)} short video)")
    trim = delete_episodes(r4, drop, output_dir=f"{L}/r4_trim", repo_id="local/r4_trim")

    r4b = LeRobotDataset("local/r4b", root=f"{L}/r4b")
    metas_b = successful_dirs(f"{D}/r4b")
    assert len(metas_b) == r4b.meta.total_episodes, (len(metas_b), r4b.meta.total_episodes)
    bad_b = video_mismatch(r4b.root, r4b.meta.info)
    print(f"r4b {len(metas_b)} episodes; dropping {len(bad_b)} short video")
    if bad_b:
        r4b = delete_episodes(r4b, bad_b, output_dir=f"{L}/r4b_trim", repo_id="local/r4b_trim")
    merged = merge_datasets([trim, r4b], "local/r4c", output_dir=f"{L}/r4c")
    merged = recompute_stats(merged)
    write_stats(merged.meta.stats, merged.meta.root)

    kept = ([m for i, m in enumerate(metas) if i not in set(drop)]
            + [m for i, m in enumerate(metas_b) if i not in set(bad_b)])
    assert not video_mismatch(merged.root, merged.meta.info), "short video left in r4c"
    assert len(kept) == merged.meta.total_episodes, (len(kept), merged.meta.total_episodes)
    print(f"r4c {merged.meta.total_episodes} episodes, {merged.meta.total_frames} frames, "
          f"{len({m['move'] for m in kept})} distinct moves")
    print("pieces", composition(kept))
    s = merged.meta.stats
    for k in ("observation.state", "action"):
        print(k, "q01", [round(float(x), 1) for x in s[k]["q01"]], "q99", [round(float(x), 1) for x in s[k]["q99"]])
