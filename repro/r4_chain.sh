#!/usr/bin/env bash
# R4: pi0.5 on r4c (random moves, king downsampled, piece-balanced extra) for 70k steps on GPUs 3,4
# (data-parallel, 4 per GPU = 8 per step; user OK'd 2 GPUs to win back the 7 h lost to try 1).
# Waits for r4c, fixes the eval move lists, trains, scores every 10k checkpoint on 16 trained +
# 16 held-out moves, picks one, then 96 episodes each: trained moves, held-out moves, and R3's
# four moves on the nominal board (comparable to R3-long's 70/96).
set -uo pipefail
cd ~/so101_repro
R=boardgame-assist-arm/repro/run.sh; S=boardgame-assist-arm/repro/summarize_eval.py
RUN=r4_pi05; O=embryo_lab_chess_so101/outputs/$RUN; R3MOVES=e2e4,g2g3,a7a6,d7d5
# move lists live outside $O: lerobot train refuses an existing output dir (try 1 crashed on this)
M=embryo_lab_chess_so101/outputs/r4_eval_moves.json
STEPS="010000 020000 030000 040000 050000 060000 070000"; export GPU=3,4 NPROC=2
until grep -q "== r4c done" logs/r4c_build.log; do grep -qE "build failed|audit FAIL, stop" logs/r4c_build.log && { echo "r4c failed"; exit 1; }; sleep 60; done
grep -q FAIL logs/r4c_audit.log && { echo "r4c audit FAIL"; exit 1; }
# shared server: GPUs 3,4 were free when this was written; if someone took one since, use two free ones
used=$(nvidia-smi -i $GPU --query-gpu=memory.used --format=csv,noheader,nounits | sort -n | tail -1)
if [ "$used" -gt 1000 ]; then
  GPU=$(nvidia-smi --query-gpu=index,memory.used --format=csv,noheader,nounits | awk -F', ' '$2<1000{print $1}' | head -2 | paste -sd,)
  [ "$(echo $GPU | tr , ' ' | wc -w)" -eq 2 ] || { echo "no two free GPUs"; exit 1; }; export GPU
fi
G1=${GPU%,*} G2=${GPU#*,}   # evals use one GPU each
echo "== GPU $GPU"
[ -f $M ] || docker run --rm --user $(id -u):$(id -g) -v $PWD:/w -w /w chess-train-pi:cu128 \
  python boardgame-assist-arm/repro/pick_eval_moves.py embryo_lab_chess_so101/datasets $M || exit 1
ml() { python3 -c "import json,sys;print(','.join(json.load(open('$M'))['$1'][$2:$3]))"; }

echo "== train $(date)"
(BATCH=4 SAVE=10000 /usr/bin/time -f "train wall %e s" bash $R train $RUN r4c 70000 pi05 > logs/$RUN.log 2>&1) &
TRAIN=$!
for step in $STEPS; do
  until grep -q "saved to outputs/$RUN/checkpoints/$step/pretrained_model" logs/$RUN.log; do
    grep -q Traceback logs/$RUN.log && { echo "training crashed"; exit 1; }; sleep 60; done
  echo "== eval $step $(date)"
  TAG=trained GPU=$G1 bash $R eval $RUN r4c $step $(ml trained 0 16) 16 > logs/${RUN}_eval_${step}_trained.log 2>&1 & A=$!
  TAG=heldout GPU=$G2 bash $R eval $RUN r4c $step $(ml heldout 0 16) 16 > logs/${RUN}_eval_${step}_heldout.log 2>&1 & B=$!
  wait $A $B
  python3 $S $O/eval_${step}_n16_trained.json $O/eval_${step}_n16_heldout.json
done
wait $TRAIN
for s in $STEPS; do for c in trained heldout; do
  [ -f $O/eval_${s}_n16_$c.json ] || { echo "missing eval_${s}_n16_$c.json"; exit 1; }
done; done
best=$(python3 - <<'PY'
import json
O = "embryo_lab_chess_so101/outputs/r4_pi05"
steps = ["010000", "020000", "030000", "040000", "050000", "060000", "070000"]
ok = {s: sum(r["success"] for c in ("trained", "heldout")
             for r in json.load(open(f"{O}/eval_{s}_n16_{c}.json"))["results"]) for s in steps}
top = max(steps, key=ok.get)
# same rule as R3: under 5/32 apart is a tie, ties go to the full-length step
print("070000" if ok[top] - ok["070000"] < 5 else top)
PY
)
echo "== best $best (32-episode rule), 96 eps $(date)"
run96() {  # tag list(trained|heldout|-) extra...
  local tag=$1 list=$2 P="" i=0 moves; shift 2
  for seed in 100 200 300 400; do
    if [ "$list" = - ]; then moves=$R3MOVES; else moves=$(ml $list $((i*24)) $((i*24+24))); fi
    TAG=${tag}_s$seed GPU=$([ $((i%2)) = 0 ] && echo $G1 || echo $G2) bash $R eval $RUN r4c $best $moves 24 --seed $seed "$@" > logs/${RUN}_eval_${best}_n96_${tag}_s$seed.log 2>&1 &
    P="$P $!"; i=$((i+1))
  done
  wait $P
  for seed in 100 200 300 400; do [ -f $O/eval_${best}_n24_${tag}_s$seed.json ] || { echo "missing ${tag}_s$seed"; exit 1; }; done
  python3 $S "$best n96 $tag" $O/eval_${best}_n24_${tag}_s*.json
}
run96 trained trained
run96 heldout heldout
run96 r3moves_nominal - --nominal-layout
TAG=vid_trained GPU=$G1 bash $R eval $RUN r4c $best $(ml trained 0 8) 8 --video outputs/$RUN/vid_${best}_trained.mp4 \
  --video-cameras external > logs/${RUN}_vid_trained.log 2>&1 & A=$!
TAG=vid_heldout GPU=$G2 bash $R eval $RUN r4c $best $(ml heldout 0 8) 8 --video outputs/$RUN/vid_${best}_heldout.mp4 \
  --video-cameras external > logs/${RUN}_vid_heldout.log 2>&1 & B=$!
wait $A $B
echo "== r4 done $(date)"
