"""One markdown table row per group of embryo_lab evaluate_policy.py reports.

    python repro/summarize_eval.py outputs/r1_pi05/eval_012000_n16.json
    python repro/summarize_eval.py "012000 n96" outputs/r1_pi05/eval_012000_n24_s*.json   # label, then shards

Merges the episodes of every report given (seed shards of one evaluation) and prints
| label | successes/N | median error mm | toppled | neighbour knocked |
"""
import json
import statistics
import sys
from pathlib import Path


def row(label: str, paths: list[str]) -> str:
    rs = [r for p in paths for r in json.loads(Path(p).read_text())["results"]]
    ok = sum(r["success"] for r in rs)
    err = statistics.median(r["placement_error"] for r in rs) * 1000
    toppled = sum(not r["upright"] for r in rs)
    knocked = sum(bool(r["disturbed"]) for r in rs)
    return f"| {label} | {ok}/{len(rs)} | {err:.1f} | {toppled} | {knocked} |"


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and not args[0].endswith(".json"):
        print(row(args[0], args[1:]))
    else:
        for p in args:
            print(row(Path(p).stem, [p]))
