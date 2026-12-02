"""Sanity-check a LeRobot v3 dataset before training on it.

    python repro/audit_dataset.py datasets/lerobot/rung0          # local dataset root
    python repro/audit_dataset.py Kripi/so101-chess-king-moves-real   # Hub repo (data + meta only)

Reads the parquet tables only (no video): episode counts and lengths, task strings,
action/state ranges, the starting pose, how far each action is from the next
state, and whether each episode's video span matches its frame count. Prints PASS/WARN per check; exits 1 if any check FAILs.
"""
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SQUARE = re.compile(r"\b[a-h][1-8]\b")


def load(src: str) -> Path:
    p = Path(src)
    if p.exists():
        return p
    from huggingface_hub import snapshot_download

    return Path(snapshot_download(src, repo_type="dataset", allow_patterns=["meta/*", "meta/**", "data/**"]))


def video_mismatch(root: Path, info: dict) -> list[int]:
    """Episodes whose video span differs from their frame count. LeRobot's streaming
    encoder drops a frame when its queue stays full (video_utils.feed_frame), so the
    mp4 comes out short; training decodes from_timestamp + t/fps without a bound, so
    later images shift early and the tail reads the next episode's frames."""
    eps = pd.concat([pd.read_parquet(f) for f in sorted((root / "meta/episodes").rglob("*.parquet"))], ignore_index=True)
    bad = set()
    for key in [k for k, f in info["features"].items() if f["dtype"] == "video"]:
        span = (eps[f"videos/{key}/to_timestamp"] - eps[f"videos/{key}/from_timestamp"]) * info["fps"]
        bad |= set(eps.loc[(span - eps["length"]).abs() > 0.5, "episode_index"].astype(int))
    return sorted(bad)


def main(src: str) -> int:
    root = load(src)
    info = json.loads((root / "meta/info.json").read_text())
    data = pd.concat([pd.read_parquet(f) for f in sorted((root / "data").rglob("*.parquet"))], ignore_index=True)
    tasks = pd.read_parquet(root / "meta/tasks.parquet").reset_index()
    task_col = "task" if "task" in tasks.columns else tasks.columns[0]
    task_of = dict(zip(tasks["task_index"], tasks[task_col]))
    failed = False

    def report(level: str, msg: str):
        nonlocal failed
        failed |= level == "FAIL"
        print(f"[{level}] {msg}")

    # counts
    n_eps, n_frames = data["episode_index"].nunique(), len(data)
    ok = n_eps == info["total_episodes"] and n_frames == info["total_frames"]
    report("PASS" if ok else "FAIL",
           f"episodes {n_eps} (info {info['total_episodes']}), frames {n_frames} (info {info['total_frames']}), fps {info['fps']}")

    # episode lengths
    lengths = data.groupby("episode_index").size()
    q1, q3 = lengths.quantile([0.25, 0.75])
    lo, hi = q1 - 3 * (q3 - q1), q3 + 3 * (q3 - q1)
    outliers = lengths[(lengths < lo) | (lengths > hi)]
    report("PASS" if outliers.empty else "WARN",
           f"length min/median/max {lengths.min()}/{int(lengths.median())}/{lengths.max()} frames"
           + (f"; outliers {dict(outliers.head(10))}" if not outliers.empty else ""))

    # tasks name squares
    per_ep_task = data.groupby("episode_index")["task_index"].first().map(task_of)
    no_square = per_ep_task[per_ep_task.map(lambda t: len(SQUARE.findall(str(t))) < 2)]
    report("PASS" if no_square.empty else "WARN",
           f"{per_ep_task.nunique()} distinct instructions, e.g. {per_ep_task.iloc[0]!r}"
           + (f"; {len(no_square)} episodes without two squares, e.g. {no_square.iloc[0]!r}" if not no_square.empty else ""))

    # numeric sanity
    act = np.stack(data["action"].to_numpy())
    state = np.stack(data["observation.state"].to_numpy())
    bad = ~np.isfinite(act).all() or ~np.isfinite(state).all()
    report("FAIL" if bad else "PASS", f"action/state shape {act.shape[1]}/{state.shape[1]}, finite: {not bad}")
    names = info["features"]["action"].get("names") or [f"j{i}" for i in range(act.shape[1])]
    rng = ", ".join(f"{n.split('.')[0]} {a:.0f}..{b:.0f}" for n, a, b in zip(names, act.min(0), act.max(0)))
    body_out = (np.abs(act[:, :-1]) > 200).any()
    report("WARN" if body_out else "PASS", f"action range (deg expected): {rng}")

    # starting pose
    first = data.groupby("episode_index").head(1)
    start_std = np.stack(first["observation.state"].to_numpy()).std(0)
    report("PASS", f"start pose std per joint: {np.round(start_std.astype(float), 2).tolist()} (0 = identical start every episode)")

    # action vs next state (copy shortcut, see embryo_lab EXPERIMENTS 5.1)
    nxt = data.groupby("episode_index")["observation.state"].shift(-1).dropna()
    a = np.stack(data.loc[nxt.index, "action"].to_numpy())
    gap_next = np.abs(a - np.stack(nxt.to_numpy())).mean(0)
    gap_now = np.abs(act - state).mean(0)
    report("PASS", f"|action-state| {np.round(gap_now.astype(float), 2).tolist()} vs |action-next state| {np.round(gap_next.astype(float), 2).tolist()}")

    # video span vs frames
    if any(f["dtype"] == "video" for f in info["features"].values()):
        bad_video = video_mismatch(root, info)
        report("FAIL" if bad_video else "PASS",
               f"video span != frame count in {len(bad_video)} episodes: {bad_video[:20]}" if bad_video
               else "video span = frame count in every episode")

    # per-episode outcomes, if the dataset ships them (Kripi does)
    outcomes = root / "meta/outcomes.json"
    if outcomes.exists():
        o = json.loads(outcomes.read_text())
        while isinstance(o, dict) and len(o) == 1 and isinstance(next(iter(o.values())), dict):
            o = next(iter(o.values()))      # unwrap {"grades": {episode: grade}}
        vals = o.values() if isinstance(o, dict) else o
        grades = pd.Series([v.get("grade", v) if isinstance(v, dict) else v for v in vals]).astype(str).value_counts()
        report("PASS", f"outcomes.json grades: {grades.to_dict()}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
