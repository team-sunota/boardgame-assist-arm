"""Tile one recorded episode per (condition, move) into a grid video.

    python repro/grid_video.py OUT.mp4 ROW1.mp4 ROW1.json ROW2.mp4 ROW2.json ...

Each ROW is one evaluate_policy.py run with --video and --report (one episode per move);
its episodes become one row, cut by each result's `steps` (one frame per control step).
Shorter episodes hold their last frame until the longest ends.
"""
import json
import subprocess
import sys

TILE_W = 480


def frames(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
                          "-show_entries", "stream=nb_read_frames,r_frame_rate", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    return int(s["nb_read_frames"]), s["r_frame_rate"]


def main(out, rows):
    inputs, tiles = [], []
    for i, (mp4, rep) in enumerate(rows):
        results = json.load(open(rep))["results"]
        n, fps = frames(mp4)
        steps = [r["steps"] for r in results]
        assert n == sum(steps), f"{mp4}: {n} frames but episodes sum to {sum(steps)} steps"
        tag = rep.rsplit("_", 1)[-1].removesuffix(".json")
        start = 0
        for j, (r, k) in enumerate(zip(results, steps)):
            t = r["task"]
            label = (f"{tag} {t['from_square']}{t['to_square']} "
                     f"{'OK' if r['success'] else 'FAIL'} {r['placement_error'] * 1000:.0f}mm")
            tiles.append((i, start, start + k, label))
            start += k
        inputs += ["-i", mp4]
    longest = max(e - s for _, s, e, _ in tiles)
    graph = []
    for n, (i, s, e, label) in enumerate(tiles):
        graph.append(f"[{i}:v]trim=start_frame={s}:end_frame={e},setpts=PTS-STARTPTS,"
                     f"scale={TILE_W}:-2,tpad=stop_mode=clone:stop={longest - (e - s)},"
                     f"drawtext=text='{label}':x=8:y=8:fontsize=20:fontcolor=white:"
                     f"box=1:boxcolor=black@0.6:boxborderw=4[t{n}]")
    cols = len(tiles) // len(rows)
    layout = "|".join(f"{'+'.join(['w0'] * c) or 0}_{'+'.join(['h0'] * r) or 0}"
                      for r in range(len(rows)) for c in range(cols))
    graph.append("".join(f"[t{n}]" for n in range(len(tiles)))
                 + f"xstack=inputs={len(tiles)}:layout={layout}[v]")
    subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(graph),
                    "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "26", out],
                   check=True)
    print("wrote", out, f"({longest} frames at {fps})")


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], list(zip(a[1::2], a[2::2])))
