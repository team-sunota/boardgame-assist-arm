#!/usr/bin/env bash
# Stage runner for the embryo_lab reproduction on a Linux + NVIDIA Docker host.
# See docs/reproduce_embryo_lab.md. One GPU by default (GPU=0); the server is shared.
#
#   repro/run.sh setup                       # clone embryo_lab, build images, check pi0.5 imports
#   repro/run.sh check                       # preflight + scripted expert, 5 episodes
#   repro/run.sh data  rung0 300 e2e4        # collect N episodes of these moves, export at 10 Hz
#   repro/run.sh collect r4 5000 -           # collect only (random moves); then: repro/run.sh export r4
#   COLLECT=/repro/collect_balanced.py SEED=1000000 repro/run.sh collect r4b 2500 -   # piece-balanced, no king
#   repro/run.sh train r1_pi05 rung0 12000 pi05 [extra lerobot-train flags]
#   repro/run.sh eval  r1_pi05 rung0 012000 e2e4 16
#   repro/run.sh dagger r4_pi05 070000 r4c r4d_1 200     # then KEEP_FAILURES=1 repro/run.sh export r4d_1
set -euo pipefail

WORK=${WORK:-$HOME/so101_repro}
GPU=${GPU:-0}
EMBRYO_REV=bd972d2f7db450813f50f451e8edacc108841737
IMAGE=chess-train-pi:cu128
EMBRYO=$WORK/embryo_lab_chess_so101
HF_CACHE=${HF_CACHE:-$HOME/.cache/huggingface}
REPRO=$(cd "$(dirname "$0")" && pwd)   # this folder, mounted at /repro

in_docker() {
  # as us, not root: files written to the mounts stay ours; passwd so the prompt has our name
  docker run --rm --gpus "\"device=$GPU\"" --shm-size=32g --ipc=host \
    --user "$(id -u):$(id -g)" -v /etc/passwd:/etc/passwd:ro -v /etc/group:/etc/group:ro -e HOME=/tmp \
    -e MUJOCO_GL=egl -e HF_HOME=/hf \
    -v "$EMBRYO":/workspace -v "$HF_CACHE":/hf -v "$REPRO":/repro:ro -w /workspace \
    "$IMAGE" bash -lc "$1"
}

stage=${1:?stage: setup|check|data|collect|export|train|eval|dagger}; shift || true
mkdir -p "$WORK"

case "$stage" in
setup)
  [ -d "$EMBRYO" ] || git clone https://github.com/qalby-tech/embryo_lab_chess_so101.git "$EMBRYO"
  git -C "$EMBRYO" fetch -q origin && git -C "$EMBRYO" checkout -q "$EMBRYO_REV"
  # The shared daemon's default builder fails every RUN ("stat .../buildkit/
  # containerd-overlayfs/cachemounts: no such file"), so build with our own one.
  docker buildx inspect so101-builder >/dev/null 2>&1 \
    || docker buildx create --name so101-builder --driver docker-container
  docker buildx build --builder so101-builder --load -t "$IMAGE" "$(dirname "$0")"
  docker buildx prune --builder so101-builder -af   # /home is nearly full; --load already copied it
  in_docker 'python -c "
import torch, torchcodec, transformers, mujoco
from lerobot.policies.pi05.modeling_pi05 import PI05Policy
from lerobot.policies.pi0.modeling_pi0 import PI0Policy
assert torch.cuda.is_available(), \"torch cannot see the GPU\"
r = mujoco.Renderer(mujoco.MjModel.from_xml_string(\"<mujoco/>\")); r.close()
from OpenGL import GL
print(\"pi ok\", torch.__version__, transformers.__version__, GL.glGetString(GL.GL_RENDERER).decode())
"'
  ;;
check)
  in_docker 'training/preflight.sh; python examples/play_expert.py --episodes 5'
  ;;
data)
  # MOVES "-" draws a random executable move each episode instead of a fixed repertoire
  bash "$0" collect "$@" && bash "$0" export "$1"
  ;;
collect)
  name=$1 n=$2 moves=$3
  [ "$moves" = - ] && moves=""
  # --fixed-camera rig: at bd972d2 --randomize also moves the workspace camera (tripod, boom),
  # which embryo_lab's rung 0 predates (EXPERIMENTS.md §4.3 vs §4.12), and the evaluator
  # scores on the rig camera
  # COLLECT swaps the collector (e.g. /repro/collect_balanced.py); SEED keeps a second
  # collection's random streams apart from the first
  in_docker "python ${COLLECT:-examples/collect_demonstrations.py} --episodes $n --workers ${WORKERS:-8} --randomize \
      --fixed-camera rig ${moves:+--moves $moves} ${SEED:+--seed $SEED} --out datasets/$name"
  ;;
export)
  # KEEP_FAILURES=1 for DAgger rounds: every frame carries the planner's label, failed episode or not
  name=$1
  in_docker "python examples/export_dataset.py --in datasets/$name \
      --repo-id local/$name --root datasets/lerobot/$name --stride 3 ${KEEP_FAILURES:+--keep-failures}"
  ;;
dagger)
  # one DAgger round (collect_dagger.py): the policy drives, the planner labels every step
  run=$1 step=$2 data=$3 name=$4 n=$5; shift 5
  in_docker "python /repro/collect_dagger.py --checkpoint outputs/$run/checkpoints/$step/pretrained_model \
      --dataset-root datasets/lerobot/$data --episodes $n --out datasets/$name $*"
  ;;
train)
  run=$1 data=$2 steps=$3 policy=$4; shift 4
  # full fine-tune; LR decay sized to the run (see docs/reproduce_embryo_lab.md).
  # Normalization stays at each policy's default: pi0.5 bins the state into its prompt
  # over [-1, 1], which needs QUANTILES (MEAN_STD pushed 9-49% of values off the ends).
  # Image augmentation on, as embryo_lab's rung 0 trained.
  # NPROC=2 GPU=3,4: data-parallel on 2 GPUs; BATCH is per GPU, so BATCH=4 keeps 8 per step.
  # dp_replicate (plain DDP, no sharding) keeps checkpoints as one safetensors file for eval.
  launch=lerobot-train
  [ "${NPROC:-1}" -gt 1 ] && launch="torchrun --nproc-per-node=$NPROC \$(which lerobot-train) \
      --parallelism.dp_replicate=$NPROC --parallelism.dp_shard=1"
  in_docker "$launch \
      --dataset.repo_id=local/$data --dataset.root=datasets/lerobot/$data \
      --dataset.image_transforms.enable=true \
      --policy.type=$policy --policy.pretrained_path=lerobot/${policy}_base \
      --policy.chunk_size=30 --policy.n_action_steps=30 \
      --policy.freeze_vision_encoder=false --policy.train_expert_only=false \
      --policy.gradient_checkpointing=true --policy.dtype=bfloat16 --policy.device=cuda \
      --policy.scheduler_decay_steps=$steps --policy.push_to_hub=false \
      --batch_size=${BATCH:-32} --steps=$steps --save_freq=${SAVE:-3000} \
      --output_dir=outputs/$run --job_name=$run $*"
  ;;
eval)
  # extra flags pass through, e.g. --nominal-layout (rung 0's eval had no board shift or
  # arm jitter); TAG names the report
  run=$1 data=$2 step=$3 moves=$4 n=$5; shift 5
  in_docker "python examples/evaluate_policy.py \
      --checkpoint outputs/$run/checkpoints/$step/pretrained_model \
      --dataset-root datasets/lerobot/$data --only-moves $moves --moves $n --captures 0 \
      --report outputs/$run/eval_${step}_n$n${TAG:+_$TAG}.json $*"
  ;;
*) echo "unknown stage: $stage"; exit 1 ;;
esac
