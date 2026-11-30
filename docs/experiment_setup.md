# 데이터 명세와 실험 환경

## 우리 데이터 규칙

모든 데이터(실제 녹화, 시뮬레이션 생성, 공개 데이터 변환)는 아래에 맞춘다.

| 항목 | 값 |
|---|---|
| 형식 | LeRobot v3.0 |
| 녹화 fps | 30 (학습은 10Hz, 3프레임마다 하나) |
| 관절 | 6개 `shoulder_pan, shoulder_lift, elbow_flex, wrist_flex, wrist_roll, gripper` |
| 단위 | 관절은 도(degree), gripper는 0~100 |
| 카메라 | `top`(상단 D405), `wrist`(손목) |
| 해상도 | 640×360 (손목 카메라 기본 비율 16:9) |
| 명령 | `pick up the piece on {src} and place it on {dst}` (embryo_lab 형식) |

명령 문장은 embryo_lab 공개 데이터와 같은 형식으로 정했다. 기물 이름 없이 칸만 말한다. "내 퀸을 e5로" 같은 말은 python-chess가 출발 칸을 채워서 이 형식으로 바꾼다.

## 공개 데이터

| 데이터셋 | 실제/시뮬 | 에피소드 | fps | 명령 | 쓰임 |
|---|---|---|---|---|---|
| [XvKuoMing/so101_chess](https://huggingface.co/datasets/XvKuoMing/so101_chess) | 시뮬 (MuJoCo) | 6,095 | 10 | 칸 이름, 이동 + 잡기 | **재현 대상.** 공개 모델이 이걸로 학습됨 |
| [XvKuoMing/so101_chess_corrections](https://huggingface.co/datasets/XvKuoMing/so101_chess_corrections) | 시뮬 | 1,000 | 10 | 잡기 교정 | 추가 학습용 |
| [XvKuoMing/so101_chess_wide](https://huggingface.co/datasets/XvKuoMing/so101_chess_wide) | 시뮬 | 7,732 | 10 | 판·카메라·기물 랜덤 | 보류 (아래 "배운 것" 참고) |
| [Kripi/so101-chess-king-moves-real](https://huggingface.co/datasets/Kripi/so101-chess-king-moves-real) | 실제 | 261 | 30 | `Move the king from h4 to a3` | 실제 데이터 사전학습 |

나머지 후보(REBELDOT, dopaul, Cornito 등)는 목표를 색으로 주거나, 명령이 없거나, 단위·fps가 달라서 일단 제외했다.

## 실험 환경

| 항목 | 내용 |
|---|---|
| 시뮬레이터 | MuJoCo 3.12 + [embryo_lab_chess_so101](https://github.com/qalby-tech/embryo_lab_chess_so101) (commit `bd972d2`) |
| 학습 | LeRobot `lerobot-train` (embryo_lab의 `train_policy.py`가 감싸서 중간 평가까지) |
| 모델 후보 | MolmoAct2 (5.6B, LoRA), SmolVLA (450M, **전체 학습**), π0.5 (vla-chess 레시피) |
| GPU | embryo_lab 기준 RTX 5090 32GB. MolmoAct2 batch 8이 약 30GB |
| Isaac Sim | 이번 학기는 쓰지 않음 |

## 기존 프로젝트에서 배운 것

embryo_lab [실험 기록](https://github.com/qalby-tech/embryo_lab_chess_so101/blob/main/docs/EXPERIMENTS.md)에서 우리 계획에 바로 영향을 주는 것들.

- **SmolVLA 기본 설정은 칸을 못 찾는다.** 기본값은 비전·언어 부분을 얼리고 동작 부분만 학습하는데, 이렇게 하니 팔은 맞는 쪽으로 가지만 정확한 칸을 못 잡았다(48번 중 0~2번 성공). 전체를 학습하는 설정은 아직 아무도 안 해 봤다. vla-chess도 π0.5의 언어 모델 일부를 같이 학습했다
- **MolmoAct2는 한 가지 환경에서 잘 된다.** 6,095개, 70,000스텝으로 이동 84%, 잡기 78%
- **작게 시작하면 빨리 된다.** 한 가지 수(e2→e4) 300개로 16/16, 네 가지 수 800개로 13/16
- **랜덤화를 너무 넓게 하면 학습이 안 됐다.** wide 데이터로 8만 스텝 학습해도 48번 중 2~5번. 우리 판에 맞춘 데이터를 따로 만드는 게 낫다
- **10Hz로 학습하고, 실행할 때는 목표 사이를 보간한다.** 목표를 그대로 두면 기물이 넘어진다(12/16 → 보간하면 16/16)
- **처음 30프레임에서 손목 회전 방향이 정해진다.** 시작 자세가 늘 같으면 모델이 영상과 명령만 보고 판단해야 한다
- **48번 평가는 오차가 크다.** 체크포인트 비교는 96번 이상으로
