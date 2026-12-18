# 본인 데이터 등록하기

[시작 안내](../README.md) · [공유 설정](SHARING.md)

처음에는 정책 폴더를 연결하세요. 신호만 있으면 CSV를 추가하고, 영상·3D를 동기화하려면 통합 실행 폴더를 사용하세요. 같은 실행 자료를 두 방식으로 중복 등록할 필요는 없습니다.

웹 화면에서는 빈 화면의 **모델 폴더 연결**, 동작 분석의 **기록 추가**에서 자료 종류와 로컬 경로를 입력합니다. 같은 PC의 대시보드에서는 **모델 폴더 연결**을 누르면 홈 폴더 목록이 바로 열립니다. 위치를 고른 다음 **이 폴더 선택**으로 파일을 확인하세요. 원격 접속에서 추가 경로가 필요하면 서버를 종료한 뒤 아래처럼 필요한 폴더만 허용하세요. Linux에서는 여러 경로를 `:`로 구분합니다.

```bash
export POLICY_INSPECTOR_ALLOWED_ROOTS="$HOME/rl-projects"
./start.sh --open
```

아래 명령은 UI와 같은 작업을 하는 CLI 예시입니다. `$HOME/rl-projects` 아래의 폴더명은 실제 경로에 맞추세요. 서버와 CLI에 같은 `POLICY_INSPECTOR_DATA` 값을 사용하세요.

## 정책 폴더

```text
my-policy/
├── exported/policy.onnx
├── training_params/
│   ├── agent.yaml
│   ├── env.yaml
│   └── deploy.yaml
├── tensorboard/run-01/events.out.tfevents....
└── evaluation/level-01/seed-42.json
```

```bash
.venv/bin/policy-inspector import "$HOME/rl-projects/my-policy" --name '내 정책'
.venv/bin/policy-inspector list
```

결과의 `id`를 기록합니다. 정책 ID는 이 PC의 폴더 경로에 따라 정해집니다. 다른 PC에서는 다시 등록한 뒤 새 ID를 사용하세요.

- **정책 구조**는 ONNX 입출력과 연결 구조, 설정에 있는 관측·보상 항목을 표시합니다. `exported/`의 ONNX 중 이름순 첫 파일을 사용하고, 없으면 최상위 ONNX를 찾습니다. 버전별로 폴더를 나누는 편이 명확합니다.
- **학습·평가**에서는 TensorBoard 스칼라와 평가 JSON을 읽습니다. `tensorboard/`, `training_logs/`, `logs/`, 최상위 폴더 순으로 이벤트 파일이 있는 첫 위치를 사용합니다.
- 평가 파일 예시는 `{"seed":42,"task":"reach","num_episodes":20,"success_rate":0.85}`입니다. 수치는 예시입니다. 최상위에 `seed`와 `num_episodes`, `episodes`, `envs`, `num_envs` 중 하나를 포함하세요. 성공 판정 기준과 분모를 동일하게 맞춰 비교하세요.
- 없는 설정이나 학습 로그는 자동으로 생기지 않습니다. 모델이 없는 폴더에도 CSV를 연결할 수 있습니다. ONNX 기반 통합 실행에는 실제 실행 모델이 필요합니다.

## 신호 CSV

[CSV 파일 예시](../examples/arm/trace.csv)를 참고하세요. 한 행이 한 시점입니다.

```csv
env_id,episode_id,step,time_s,q,target,error,reward_tracking,reward_total
0,0,49,0.98,0,0,0,1,1
0,0,50,1.00,0,0.8,0.8,0.36,0.36
0,0,51,1.02,0.08,0.8,0.72,0.4816,0.4816
```

| 열 | 기록 기준 |
| --- | --- |
| `env_id`, `episode_id` | 병렬 환경과 재시작된 장면을 구분합니다. 리셋마다 새 장면 ID를 사용하세요. |
| `step`, `time_s` | 환경·장면별로 증가하는 정수 스텝과 초 단위 시각입니다. 영상 동기화에 원본 시각이 필요합니다. |
| `q`, `target`, `error` | 예제의 관절 각도, 목표, 목표에서 각도를 뺀 값입니다. 본인 신호명을 사용할 수 있습니다. |
| `reward_*`, `reward_total` | 가중치와 시간 간격을 반영한 각 스텝 기여도와 합계입니다. 원시 보상률과 구분하세요. |
| `terminated`, `truncated` | 가능하면 종료·시간 제한을 별도 열에 기록합니다. 종료 원인은 따로 남기세요. |

누락값은 빈칸으로 남겨 실제 0과 구분합니다. 연속 동작에서 성공과 실패를 비교하려면 환경과 장면을 분리하고, 사건 전후를 포함해 같은 단위로 기록하세요.

```bash
POLICY_ID='목록에서 확인한 id'
.venv/bin/policy-inspector trace "$POLICY_ID" "$HOME/rl-projects/run-01/trace.csv" --name '실행 01'
```

## 통합 실행 폴더

[실행 명세 템플릿](../examples/arm/session.json)과 [URDF 예시](../examples/arm/arm.urdf)를 참고하세요. [합성 예제](../examples/arm/create.py)를 실행하면 실제 값을 채운 `data/examples/arm/recording/session.json`도 생깁니다.

```text
run-01/
├── session.json
├── trace.csv
├── arm.urdf
├── meshes/
├── clip.mp4
└── cloud-0050.npy
```

1. `session.json`의 `policy_id`를 위 목록의 ID로 바꿉니다. `model_sha256`에는 그 실행에 사용한 ONNX의 SHA256을 넣습니다. 파일 경로는 실행 폴더 기준 상대 경로입니다.
2. `trace`에는 CSV 파일명을 넣습니다. `signal_specs` 키와 `robot.joints`의 `position`, `target` 등은 실제 **CSV 열 이름**과 일치해야 합니다. `name`은 URDF 관절 이름입니다. 예제용 이벤트와 없는 항목은 제거하세요.
3. URDF와 참조 메시를 실행 폴더 안에 둡니다. 회전 관절 위치는 rad를 사용합니다. 이동하는 몸체에는 `robot.base_pose`에 `{"position":["x","y","z"],"quaternion_xyzw":["qx","qy","qz","qw"]}`처럼 열을 매핑합니다. 위치는 m, 쿼터니언 순서는 xyzw입니다.
4. `media`와 `sensor_frames`에는 아래 예시처럼 실제 자료를 연결합니다. 자료가 없으면 각각 `[]`로 둡니다. `events`의 스텝도 반드시 CSV에 있어야 합니다.

```bash
sha256sum "$HOME/rl-projects/my-policy/exported/policy.onnx"
.venv/bin/policy-inspector session "$HOME/rl-projects/run-01"
```

해시 불일치는 다른 모델의 기록이 섞였을 수 있다는 신호입니다. 실제 실행 파일과 정책 등록 경로부터 확인하세요. 복합 정책은 전체 구성의 `execution_identity`가 추가로 필요합니다.

### 영상과 센서 연결 예시

다음은 `session.json`에서 교체할 두 필드입니다. **4초 분량의 25 fps 영상**과 1초 지점의 점군을 가정합니다. 이 경우 최소 3.96초까지 신호가 있어야 하므로 위 세 줄짜리 CSV만으로는 영상을 연결할 수 없습니다.

```json
{
  "media": [
    {"source":"MuJoCo","path":"clip.mp4","env":"0","episode":"0","fps":25,"duration":4,"start_time":0}
  ],
  "sensor_frames": [
    {"id":"lidar","kind":"pointcloud","path":"cloud-0050.npy","role":"reference","frame_id":"lidar","env":"0","episode":"0","step":50,"time_s":1.0}
  ]
}
```

- **영상**은 MP4 또는 WebM을 사용합니다. Isaac Sim 영상은 `source`를 `Isaac Sim`으로 설정합니다. 파일별로 실제 FPS, 길이, 첫 프레임에 대응하는 신호 시각을 입력하세요. 불규칙한 시각은 프레임당 하나의 `frame_times` 배열로 기록합니다. 영상이 바뀌면 같은 실행에서 나온 신호도 함께 교체하세요.
- **점군**은 m 단위 XYZ 좌표를 담은 `N × 3` 숫자 배열을 사용합니다. 예를 들어 `np.save("cloud-0050.npy", points.astype("float32"), allow_pickle=False)`로 저장합니다. 카메라 RGB는 `kind`를 `image`로 하고 PNG 등의 경로를 넣습니다. `depth`, `scan`, `elevation` 프레임도 등록할 수 있습니다.
- **좌표 정합**이 검증되지 않았으면 센서 좌표에서 확인하세요. `frame_id`만 바꾸면 잘못된 위치에 겹칠 수 있습니다. 원시 센서, 정책 입력, 참고 자료의 역할을 구분하세요.
- **이벤트**는 `{"env":"0","episode":"0","step":50,"label":"목표 변경"}`처럼 표시합니다. UI의 북마크도 같은 시점을 저장할 수 있습니다.

## Recorder

실행 중 이미 계산한 결과를 기록하는 Python 방법입니다. 아래 예시는 새 폴더에 합성 신호 세 개를 남깁니다. 실제 제어 루프와 파일 쓰기를 분리하고, 실행마다 별도 폴더를 사용하세요.

```python
from collector.recorder import Recorder

with Recorder("data/recordings/example-01", policy_name="Recorder 합성 예제") as recorder:
    for step, q in enumerate([0.0, 0.08, 0.15]):
        recorder.record(step=step, time_s=step / 50, signals={"q": q, "target": 0.8})
```

```bash
.venv/bin/policy-inspector recording data/recordings/example-01
```

기존 ONNX 정책에 연결할 때는 생성자에 실제 `model_sha256`을 기록하고 CLI에 `--policy-id`를 추가하세요. Recorder의 `signals={"q": ...}`는 가져온 후 `signals/q`가 됩니다. 종료 후 `recording.json`의 `closed`, `written`, `dropped`, `errors`를 확인하세요. [수집 코드](../collector/recorder.py)에 센서 배열과 동영상 연결 방법도 있습니다.

## 자료 보관

일부 원본은 경로와 해시로 참조됩니다. 등록 후 원본 파일을 옮기거나 덮어쓰지 마세요. 작업 공간을 옮길 때는 수집을 종료하고 **데이터 연결 → 자료 백업 · 표시 캐시 관리 → 전체 자료 백업**을 사용하세요. Git에 올리는 코드와 연구 자료 백업은 따로 보관합니다.
