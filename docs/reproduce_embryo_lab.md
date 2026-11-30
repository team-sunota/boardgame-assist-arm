# embryo_lab 학습 재현 계획

목표는 두 가지. embryo_lab 결과를 우리 손으로 다시 내 보는 것, 그리고 같은 파이프라인에서 SmolVLA 전체 학습이 되는지 확인하는 것.

전체 데이터(6,095개, 70,000스텝)를 바로 돌리기보다 실험 기록의 **작은 실험(rung)**부터 재현한다. 시간이 적게 들고, 기록에 숫자가 남아 있어서 맞게 됐는지 비교하기 쉽다.

| 단계 | 내용 | 기록된 결과 (MolmoAct2) |
|---|---|---|
| R0 | 환경 세팅, 시뮬레이터와 스크립트 전문가 동작 확인 | 전문가 성공률 거의 100% |
| R1 | 한 가지 수(e2→e4) 300개로 MolmoAct2 학습 | 12,000스텝, **16/16** (보간 실행) |
| R2 | 같은 데이터로 SmolVLA 전체 학습 | 아직 아무도 안 해 봄 |
| R3 | 네 가지 수 800개로 두 모델 비교 | MolmoAct2 8,000스텝, **13/16** |
| R4 | 우리 판·카메라 값으로 바꿔서 R1~R3 반복 | - |

## 필요한 것

- Linux + NVIDIA GPU. MolmoAct2는 batch 8에 약 30GB라 **24GB 이상**(작으면 batch를 줄이고 `GRAD_ACCUM`을 올림). SmolVLA는 약 12GB
- Docker (embryo_lab의 `training/Dockerfile`이 버전을 다 고정해 둠)

## R0. 환경

```bash
git clone https://github.com/qalby-tech/embryo_lab_chess_so101.git
cd embryo_lab_chess_so101 && git checkout bd972d2
docker build -t chess-train:cu128 -f training/Dockerfile .
docker run --gpus all -it -v $PWD:/workspace chess-train:cu128 bash
```

컨테이너 안에서:

```bash
training/preflight.sh                              # GPU, 드라이버 확인
python examples/play_expert.py --episodes 5        # 전문가가 5번 다 성공하는지
```

## R1. 한 가지 수, MolmoAct2

```bash
# 데이터: e2e4 300개 (기록상 시간당 약 900개)
python examples/collect_demonstrations.py --episodes 300 --workers 4 --randomize \
    --moves e2e4 --out datasets/rung0
# LeRobot 형식, 30fps -> 10Hz
python examples/export_dataset.py --in datasets/rung0 \
    --repo-id local/rung0 --root datasets/lerobot/rung0 --stride 3
# 학습 + 3,000스텝마다 시뮬레이션 평가 (16번, e2e4만)
python examples/train_policy.py --policy molmoact2 \
    --root datasets/lerobot/rung0 --repo-id local/rung0 --out outputs/r1_molmoact2 \
    --total-steps 12000 --block 3000 --batch-size 8 \
    --eval-episodes 16 --eval-captures 0 --moves e2e4
```

맞게 됐다고 보는 기준: 12,000스텝에서 16번 중 14번 이상.

## R2. 같은 데이터, SmolVLA 전체 학습

embryo_lab의 `--policy-flags`는 `--`로 시작하는 값을 받지 못해서(argparse 제약) 그대로는 전체 학습 설정을 넘길 수 없다. embryo_lab의 `settings.smolvla_full.env`도 같은 이유로 실행되지 않았을 것이다. 한 줄 고쳐서 쓴다.

```bash
# --policy-flags를 여러 번 받을 수 있게
sed -i 's/ap.add_argument("--policy-flags", nargs="\*", default=\[\],/ap.add_argument("--policy-flags", action="append", default=[],/' examples/train_policy.py

python examples/train_policy.py --policy smolvla \
    --root datasets/lerobot/rung0 --repo-id local/rung0 --out outputs/r2_smolvla_full \
    --total-steps 12000 --block 3000 --batch-size 32 \
    --eval-episodes 16 --eval-captures 0 --moves e2e4 \
    --policy-flags=--policy.train_expert_only=false \
    --policy-flags=--policy.freeze_vision_encoder=false
```

비교용으로 기본 설정(위 `--policy-flags` 없이)도 한 번 돌린다. 기록대로라면 기본 설정은 칸을 못 찾는다.

## R3. 네 가지 수

```bash
python examples/collect_demonstrations.py --episodes 800 --workers 4 --randomize \
    --moves e2e4,g2g3,a7a6,d7d5 --out datasets/rung1
python examples/export_dataset.py --in datasets/rung1 \
    --repo-id local/rung1 --root datasets/lerobot/rung1 --stride 3
```

R1, R2와 같은 학습 명령에서 `rung0`을 `rung1`로, `--moves e2e4`를 `--moves e2e4,g2g3,a7a6,d7d5`로, 스텝을 8,000으로 바꾼다.

## 기록할 것

실험마다 아래를 남긴다. 나중에 보고서 표가 된다.

- 데이터: 에피소드 수, 수 종류, 생성 옵션
- 학습: 모델, 학습한 부분, 스텝, batch, GPU, 걸린 시간
- 결과: 체크포인트별 성공 수, 평균 오차, 넘어뜨림·옆 기물 건드림 횟수

## 주의

- 설정값은 실험 기록과 현재 코드에서 가져왔다. rung 실험 당시의 정확한 생성 옵션은 기록에 없어서 `--randomize`는 추정이다. 결과가 기록과 크게 다르면 여기부터 의심한다
- 평가 16번은 오차가 크다. 최종 비교는 96번 이상으로 다시 돌린다
- 실행할 때는 목표 사이를 보간한다(기본값). 끄면 기물이 넘어진다
