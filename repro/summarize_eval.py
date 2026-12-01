"""One markdown table row per group of embryo_lab evaluate_policy.py reports.

    python repro/summarize_eval.py outputs/r1_pi05/eval_012000_n16.json
    python repro/summarize_eval.py "012000 n96" outputs/r1_pi05/eval_012000_n24_s*.json   # label, then shards
    BY_MOVE=1 python repro/summarize_eval.py ...    # also one row per move (multi-move runs)

Merges the episodes of every report given (seed shards of one evaluation) and prints
| label | successes/N | median error mm | toppled | neighbour knocked | right piece picked |
Right piece is the language check: with several moves, picking the piece the instruction
names is what shows the policy read it.
"""
import json
import os
import statistics
import sys
from pathlib import Path


def row(label: str, rs: list[dict]) -> str:
    ok = sum(r["success"] for r in rs)
    err = statistics.median(r["placement_error"] for r in rs) * 1000
    toppled = sum(not r["upright"] for r in rs)
    knocked = sum(bool(r["disturbed"]) for r in rs)
    right = sum(bool(r["right_piece"]) for r in rs)
    return f"| {label} | {ok}/{len(rs)} | {err:.1f} | {toppled} | {knocked} | {right}/{len(rs)} |"


def rows(label: str, paths: list[str]) -> list[str]:
    rs = [r for p in paths for r in json.loads(Path(p).read_text())["results"]]
    out = [row(label, rs)]
    if os.environ.get("BY_MOVE"):
        moves = sorted({r["task"]["from_square"] + r["task"]["to_square"] for r in rs})
        for m in moves:
            out.append(row(f"{label} {m}", [r for r in rs
                                            if r["task"]["from_square"] + r["task"]["to_square"] == m]))
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    groups = [(args[0], args[1:])] if args and not args[0].endswith(".json") \
        else [(Path(p).stem, [p]) for p in args]
    for label, paths in groups:
        print("\n".join(rows(label, paths)))
