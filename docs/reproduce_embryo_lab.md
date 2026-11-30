# embryo_lab 학습 재현 계획

목표는 embryo_lab 시뮬레이터와 데이터로 **π0.5가 칸 이름을 보고 기물을 옮기는지** 확인하는 것. 비교 기준으로 embryo_lab이 기록한 MolmoAct2 결과를 쓴다.

전체 데이터(6,095개)부터 돌리지 않고 실험 기록의 **작은 실험(rung)**부터 한다. 시간이 적게 들고, 기록된 숫자와 바로 비교할 수 있다.

| 단계 | 내용 | 비교 기준 (embryo_lab 기록, MolmoAct2) |
|---|---|---|
| R0 | 환경, 시뮬레이터, 스크립트 전문가 확인 | 전문가 성공률 거의 100% |
| R1 | 한 가지 수(e2→e4) 300개로 **π0.5** 학습 | 12,000스텝 **16/16** |
| R2 | 같은 데이터로 **π0** | 〃 |
| R3 | 네 가지 수 800개로 π0.5 / π0 | 8,000스텝 **13/16** |
| R4 | 우리 판·카메라 값으로 R1~R3 반복 | - |
| (선택) | MolmoAct2로 R1 재현 | 기록이 맞는지 확인용 |

## 환경

- **A100 80GB 한 장** 기준. LeRobot 문서의 π0.5 전체 학습 예시가 80GB 한 장에 맞춰져 있다(bf16, gradient checkpointing, batch 64). 40GB면 batch를 줄이거나 비전 인코더를 얼린다
- Linux + Docker. 시뮬레이터 렌더링은 `MUJOCO_GL=egl`
- π0/π0.5는 [google/paligemma-3b-pt-224](https://huggingface.co/google/paligemma-3b-pt-224) 토크나이저를 쓴다. Hugging Face에서 라이선스에 동의하고 `hf auth login` 해 둔다

## R0. 환경

```bash
git clone https://github.com/qalby-tech/embryo_lab_chess_so101.git
cd embryo_lab_chess_so101 && git checkout bd972d2
docker build -t chess-train:cu128 -f training/Dockerfile .
docker run --gpus all -it -v $PWD:/workspace -v ~/.cache/huggingface:/root/.cache/huggingface chess-train:cu128 bash
```

컨테이너 안에서:

```bash
pip install -e "/opt/lerobot[pi]"       # embryo_lab 이미지에는 MolmoAct2용 패키지만 있음
python -c "from lerobot.policies.pi05.modeling_pi05 import PI05Policy; print('pi05 ok')"
training/preflight.sh                   # GPU, 드라이버 확인
python examples/play_expert.py --episodes 5
```

`[pi]` 설치가 이미지의 고정 버전(transformers 등)과 충돌하면 여기서 멈추고 버전을 맞춘다.

## 데이터 (R1, R3 공통)

```bash
# 한 가지 수 300개 (기록상 시간당 약 900개)
python examples/collect_demonstrations.py --episodes 300 --workers 4 --randomize \
    --moves e2e4 --out datasets/rung0
python examples/export_dataset.py --in datasets/rung0 \
    --repo-id local/rung0 --root datasets/lerobot/rung0 --stride 3      # 30fps -> 10Hz

# 네 가지 수 800개
python examples/collect_demonstrations.py --episodes 800 --workers 4 --randomize \
    --moves e2e4,g2g3,a7a6,d7d5 --out datasets/rung1
python examples/export_dataset.py --in datasets/rung1 \
    --repo-id local/rung1 --root datasets/lerobot/rung1 --stride 3
```

## R1. π0.5 학습

embryo_lab 학습 스크립트에는 π0.5 설정이 없어서 LeRobot으로 직접 학습한다.

```bash
lerobot-train \
    --dataset.repo_id=local/rung0 --dataset.root=datasets/lerobot/rung0 \
    --policy.type=pi05 --policy.pretrained_path=lerobot/pi05_base \
    --dataset.image_transforms.enable=true \
    --policy.chunk_size=30 --policy.n_action_steps=30 \
    --policy.freeze_vision_encoder=false --policy.train_expert_only=false \
    --policy.gradient_checkpointing=true --policy.dtype=bfloat16 --policy.device=cuda \
    --policy.scheduler_decay_steps=12000 --policy.push_to_hub=false \
    --batch_size=32 --steps=12000 --save_freq=3000 \
    --output_dir=outputs/r1_pi05 --job_name=r1_pi05
```

설정 이유:

- **전체 학습**(언어·비전까지): SmolVLA처럼 얼리면 칸을 못 찾았다는 기록이 있고, vla-chess도 π0.5 언어 모델 일부를 같이 학습했다
- **chunk 30**: embryo_lab과 같은 3초 분량(10Hz × 30)
- **학습률 감소를 스텝 수에 맞춤**: 기본값(30,000)이 더 길면 끝까지 학습률이 안 떨어진다. vla-chess는 마지막 쿨다운만으로 성공률이 최대 31%p 올랐다고 했고, embryo_lab도 같은 문제를 겪었다
- **정규화는 π0.5 기본값(quantile) 그대로**: π0.5는 관절 상태를 [-1, 1] 구간 256칸으로 나눠 프롬프트 글자로 넣는다. MEAN_STD로 바꾸면 관절마다 9~49%의 값이 구간 밖으로 나가 양 끝 칸에 몰린다. embryo_lab이 내보낸 stats.json에 q01/q99가 이미 있다
- **이미지 증강 켬**: embryo_lab rung 0이 켜고 학습했다

## 평가

체크포인트마다 embryo_lab 시뮬레이터에서 돌린다.

```bash
python examples/evaluate_policy.py --checkpoint outputs/r1_pi05/checkpoints/012000/pretrained_model \
    --dataset-root datasets/lerobot/rung0 --only-moves e2e4 --moves 16 --captures 0 \
    --report outputs/r1_pi05/eval_012000.json
```

맞게 됐다고 보는 기준: 12,000스텝에서 16번 중 14번 이상. embryo_lab의 평가 어댑터는 π0도 불러오게 되어 있지만 실제로 써 본 건 MolmoAct2뿐이다. 여기서 오류가 나면 어댑터부터 본다.

## R2, R3

- **R2 (π0)**: R1 명령에서 `--policy.type=pi0 --policy.pretrained_path=lerobot/pi0_base`, 출력 폴더만 바꾼다
- **R3**: 데이터를 `rung1`로, 스텝과 `scheduler_decay_steps`를 8,000으로, 평가를 `--only-moves e2e4,g2g3,a7a6,d7d5`로 바꾼다

## 기록할 것

실험마다 남긴다. 나중에 보고서 표가 된다.

- 데이터: 에피소드 수, 수 종류, 생성 옵션
- 학습: 모델, 학습한 부분, 스텝, batch, GPU, 걸린 시간, 최대 메모리
- 결과: 체크포인트별 성공 수, 평균 오차, 넘어뜨림·옆 기물 건드림 횟수

## 주의

- **rung 0과 다른 점** (R1 결과를 16/16과 비교할 때): embryo_lab rung 0(2026-09-10)은 판 위치·팔 시작 자세가 고정이었고 카메라는 마스트 고정, 외형 무작위화는 기물 크기·색·조명뿐이었다. bd972d2의 `--randomize`는 판 ±10 mm 이동, 관절 ±0.1 rad 시작 자세, 판 재질·좌표 표기·테이블·광원 색까지 바꾼다. 카메라는 `--fixed-camera rig`로 고정했다. 평가는 기본(무작위 배치)과 `--nominal-layout`(rung 0 조건) 둘 다 기록한다. batch 32 × 12,000스텝은 약 17.7 epoch로, rung 0(batch 8, 4.44 epoch)의 4배다

- 데이터 생성 옵션 중 `--randomize`는 추정이다. rung 실험 당시 옵션은 기록에 없다
- 평가 16번은 오차가 크다. 최종 비교는 96번 이상으로
- 실행할 때는 목표 사이를 보간한다(평가 스크립트 기본값). 끄면 기물이 넘어진다
- SmolVLA를 다시 시험할 일이 있으면: embryo_lab의 `--policy-flags`는 `--`로 시작하는 값을 못 받는다. `examples/train_policy.py`에서 `nargs="*"`를 `action="append"`로 바꾸고 `--policy-flags=--policy.train_expert_only=false`처럼 하나씩 넘긴다
