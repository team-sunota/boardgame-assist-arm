# 로드맵

학기 마감(12/27)까지 약 4주. 목표는 "음성으로 말하면 로봇이 기물을 옮기는" 데모를 확실히 만들고, 그 과정에서 VLA가 칸 이름만으로 얼마나 잘 움직이는지 실험하는 것.

## 지금까지

- SO-101 조립, 칼리브레이션, 텔레오퍼레이션 완료
- 손목 카메라 연결 완료 (640×360, 30fps)
- 상단 카메라(D405) 거치대는 아직
- 체스판은 바꿔야 함. 39cm 판은 팔이 먼 줄까지 안 닿아서, 한 칸 3cm 안팎(판 전체 30cm 이하)으로 교체

## 참고한 것들

**모델**

- **π0.5 / π0**: 메인 모델. vla-chess가 π0.5로 칸 이름 이동을 해냄. A100 80GB에서 전체 학습
- **MolmoAct2**: embryo_lab이 시뮬레이션에서 이동 84%를 낸 모델. 우리 결과의 비교 기준
- SmolVLA: 기본 설정(비전·언어 고정)으로는 칸을 못 찾았다는 기록이 있어서 후순위
- ACT: 언어 입력이 없어서 집기·놓기 기준선 정도로만

자세한 건 [experiment_setup.md](experiment_setup.md), 재현 계획은 [reproduce_embryo_lab.md](reproduce_embryo_lab.md).

**체스 프로젝트**

- [vla-chess](https://github.com/Kripner/vla-chess): 칸 이름만으로 VLA가 킹을 옮김. 시뮬레이션 데이터로 먼저 학습하면 실제 데이터가 적을 때 성능이 크게 오른다는 결과가 있음. 우리 연구 설계의 기준점
- [embryo_lab_chess_so101](https://github.com/qalby-tech/embryo_lab_chess_so101): MuJoCo 체스 시뮬레이터. 기물 전부, 판 크기 랜덤화, 자동 시연 생성까지 됨. 시뮬레이션 데이터는 여기서 만들 예정
- [REBELDOT SO101-Chess](https://github.com/REBELDOT-SOLUTIONS-S-R-L/SO101-Chess): Isaac Lab + Mimic. 사람 시연 120개로 1,000개를 생성
- [HakimElAyoubi/so101-chess](https://github.com/HakimElAyoubi/so101-chess): IK로 칸 위까지 가고 SmolVLA는 집기·놓기만 하는 혼합 구조

**데이터셋**: [Kripi](https://huggingface.co/datasets/Kripi/so101-chess-king-moves-real)(실제 261개), [XvKuoMing](https://huggingface.co/datasets/XvKuoMing/so101_chess)(시뮬레이션 6,095개), [RebelDot](https://huggingface.co/datasets/RebelDot/so101_chess_balanced_lowpoly_3)(Isaac 1,000개)

## 시스템 구조

```
음성 → Whisper → (기물, 출발, 도착) 추출
                       ↓
상단 카메라로 판 상태 갱신 → python-chess가 빠진 칸 채우고 규칙 검사
                       ↓
   "pick up the piece on d1 and place it on e5"
                       ↓
   A. VLA가 끝까지 (연구 목표)
   B. IK로 칸 위까지 + VLA는 집기·놓기만 (데모 보험)
                       ↓
        로봇 실행 → 상단 카메라로 결과 확인
```

판 상태는 python-chess가 들고 있고, VLA에는 항상 출발 칸과 도착 칸을 다 넣어 준다. 잡기나 캐슬링은 명령 여러 개로 나눠서 보낸다.

## 4주 계획

| 주차 | 하드웨어·데이터 | 학습·시뮬레이션 | 인터페이스 |
|---|---|---|---|
| 1주 (12/1~7) | 판 교체, 판·카메라·로봇 위치 고정, D405 거치, 실측 | A100 세팅, embryo_lab 재현 R0~R2 (한 가지 수, π0.5 / π0) | python-chess 모듈 |
| 2주 (12/8~14) | 실제 시연 수집 시작 (한두 가지 수부터) | 재현 R3, embryo_lab을 우리 판·카메라에 맞춰 데이터 생성 | Whisper 음성 입력, 실행 전 되읽기 확인 |
| 3주 (12/15~21) | 판 보정(ArUco), 상단 카메라로 변화 감지 | 시뮬레이션 사전학습 → 실제 데이터 파인튜닝. 안 되면 B로 데모 확보 | 전체 연결 |
| 4주 (12/22~27) | 실물 평가 | A vs B, 실제만 vs 시뮬+실제 비교 | 데모 영상, 보고서 |

## 먼저 정해 둘 것

나중에 바꾸면 데이터를 다시 모아야 하는 것들.

- 체스판과 기물
- 판, 카메라, 로봇 위치 (테이프로 표시하고 고정)
- 녹화 설정: 30fps, 카메라 이름 `top` / `wrist`
- 명령 문장: `pick up the piece on {src} and place it on {dst}` (embryo_lab 공개 데이터와 같은 형식)
- 범위: 처음엔 한두 가지 수만. 되면 늘리고, 잡기·캐슬링은 여유 있으면

## 주의할 점

- **A가 잘 안 될 수 있음.** B를 3주차까지 준비해 두고, A 결과는 "얼마나 어려운지"를 숫자로 정리하면 그것도 결과다
- **시뮬레이션과 실제는 다르다.** 판과 카메라를 실측해서 시뮬레이션에 넣고, 마무리는 실제 데이터로
- **Isaac Sim은 이번 학기엔 쓰지 않는다.** vla-chess, embryo_lab 둘 다 MuJoCo이고 공개 데이터도 MuJoCo 쪽이 훨씬 많다. 렌더링 사실성 비교는 후속 과제로
- **랜덤화는 넓게 하지 않는다.** embryo_lab의 wide 학습은 실패했다. 우리 판에 맞춘 데이터가 우선
- **녹화할 땐 화면(Rerun)을 끈다.** 켜 두면 1~2분 뒤 로봇까지 멈춤. 녹화 후 `lerobot-dataset-viz`로 확인
- **fps는 30으로 통일.** 높게 찍어 두면 나중에 낮출 수 있지만 반대는 안 된다
