# 공통 신호와 실시간 연결부의 경계

2026-10-28 작성, V17 상태 추가: 저장 실행은 계속 recorded이며, 별도 `/api/live-sources`와 ROS2 구독 어댑터를 구현했다. [현재 사용법](https://github.com/zoshs116/cvr-rl-dashboard/blob/main/docs/V17_USAGE.md)을 우선한다. `/api/live` heartbeat와 파일 따라가기는 여전히 실물 스트림이 아니다. Go2 실물 연결은 아직 검증하지 않았다. 아래 V5/V6 설명은 기존 recorded 계약이다.

- 정책/체크포인트 hash, 실행/환경/에피소드, source 식별은 독립적으로 보존한다.
- 신호 명세는 원본name, 한국어 설명, quantity, unit, frame_id, joint/부위, provenance(명령/측정/추정/계산)를 갖는다. 같은 이름·단위만으로 의미가 같다고 확정하지 않는다.
- V5 API의 analysis_context는 recorded/source/recorded_samples/live_connected=false를 명시한다. 실제 수신기가 생기면 별도 source adapter가 mode와 connection 상태를 제공해야 한다.
- 현재 Recorder의 time_s/step/env/episode와 scope=transition/update를 사용하고, 학습 update와 실행 시간을 구분한다. 새 adapter는 센서 capture시각, host수신시각, sequence, clock_id/단위, 지연/누락을 별도 채널·명세에 제공해야 한다. 미제공 값은 계산해 채우지 않는다.
- 영상은 프레임 시각 또는 명시적 start/fps/rate와 연결한다. 실물 카메라 시각과 SDK tick을 같은 clock으로 가정하지 않는다.
- 앱 내부 새 기록 알림용 WebSocket과 파일 따라가기는 로봇 SDK/카메라 실시간 수신기가 아니다.
- 표시용3D/그래프는 공통 컴포넌트를 재사용할 수 있다. Go2/ROS/카메라 수신·buffer/backpressure·clock정렬·실물 검증은 이후 별도 adapter 작업이다.

## V6 센서 품질에서 읽는 선택 메타데이터

- 프레임 `time_s` 또는 같은 실행의 step→`_time` 매핑: 프레임 **기록 간격**. `clock_id`가 바뀌면 간격 계산을 보류한다.
- 정수 `sequence`: 중복·역행이 없는 구간의 누락 수. 없으면 미기록이며, 긴 간격을 누락으로 간주하지 않는다.
- `capture_time_s`, `receive_time_s`, 같고 명시적인 `capture_clock_id`/`receive_clock_id`: 비음수 수집→수신 지연. 검증된 clock 변환을 수행하는 adapter는 아직 없다.
- 깊이 `depth_units_per_meter` 또는 `unit=m/cm/mm`, `invalid_values`, `range_min`/`range_max`: 실제 거리 단위 환산과 유효 범위. 거리 경계는 m 단위다. 단위가 없으면 원본2D만 보고 물리 거리는 만들지 않는다.
- 이 필드들은 현재 파일 계약이며, Recorder가 원본 센서와 SDK의 시계를 자동 동기화한다는 뜻이 아니다. 실제 센서 수집기에서 명시적으로 제공해야 한다.
