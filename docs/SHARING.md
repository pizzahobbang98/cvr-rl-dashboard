# 본인 계정으로 공유 링크 만들기

[처음 설치하기](../README.md) · [데이터 등록](DATA_GUIDE.md) · [사용 범위](../USAGE.md)

## 공유 뷰어 준비

프로젝트 관리와 로컬 분석만 한다면 이 단계는 건너뛰세요. 장면 공유 미리보기에는 별도 저장소 접근 권한과 뷰어 빌드가 필요합니다. 저장소 최상위에서 실행하세요.

```bash
git submodule update --init --recursive -- share-viewer
npm ci --prefix share-viewer
npm run build --prefix share-viewer
./research.sh restart
```

## 먼저 로컬에서 확인하기

1. **동작 분석**에서 자료와 장면을 고르고 원하는 시점에서 멈춥니다.
2. 오른쪽 위 **공유**를 누르고 이름, 포함할 장면, **3D·맵 / 영상 / 수집된 신호**를 선택합니다. 한 공유본에 최대 24개 장면을 담을 수 있습니다.
3. **공유본 만들기**를 누릅니다. **로컬 공유본 준비됨**이 뜨면 **미리보기**로 제목, 북마크, 신호와 재생 화면을 확인합니다.

![로컬 공유본 준비 상태와 미리보기 버튼이 보이는 장면 공유 화면](images/share.png)

여기까지는 계정이 필요 없습니다. `127.0.0.1` 미리보기는 이 PC의 대시보드가 켜져 있을 때만 열립니다. 다른 기기나 노션에서 열 수 있는 링크는 아래 설정이 필요합니다.

> **공개 범위**
> 링크를 받은 누구나 선택한 자료를 열고 저장할 수 있습니다. 장면을 선택하면 전체 장면이 복사됩니다. 현재 시점은 재생 시작점이며 그래프 확대 구간으로 자료가 잘리지 않습니다. **수집된 신호**를 체크하면 화면에서 선택하지 않은 신호도 포함될 수 있습니다. 영상, 센서, 메시, 제목과 북마크에 공개할 수 없는 내용이 없는지 확인하세요. 정책 가중치나 학습·평가 페이지는 이 화면으로 전달되지 않습니다.

## 최초 설정

| 구성 | 역할 | 입력하는 값 |
| --- | --- | --- |
| 로컬 대시보드 | 선택한 장면을 만들고 R2에 업로드 | 본인 R2의 S3 엔드포인트와 키 |
| Vercel | 읽기 전용 웹 뷰어 제공 | Worker의 공개 주소 |
| Cloudflare Worker | 공유 자료 읽기와 구간 재생 | Vercel 운영 주소와 버킷 이름 |
| Cloudflare R2 | 공유본 파일 보관 | 전용 버킷 |

본인 계정의 배포 권한, 서비스별 이용 한도와 과금 설정을 확인하세요. 아래 명령은 대시보드 저장소 루트에서 시작합니다.

### 1. 개인 배포 폴더 준비

```bash
.venv/bin/python tools/prepare_share_viewer.py
```

서브모듈에서 필요한 소스만 가져와 다음 두 폴더를 만듭니다. 기존 연구실의 공개 주소와 배포 설정은 복사하지 않습니다. 이 단계에서 외부로 전송되는 자료는 없습니다.

- `build/personal-share/viewer/`에 Vercel용 웹 앱이 들어갑니다. `public/config.json`의 `dataBase`는 비어 있습니다.
- `build/personal-share/worker/`에 Worker와 `wrangler.jsonc` 설정 예시가 들어갑니다.

배포는 이 두 폴더에서만 진행하세요. 프로젝트 전체에는 로컬 데이터와 설정이 있으며 원본 `share-viewer/` 서브모듈에는 기존 서비스용 공개 주소가 들어 있습니다. 개인 배포 폴더가 이미 있으면 생성 도구는 중단됩니다. 수정한 설정은 별도로 보관하세요.

### 2. Vercel 운영 주소 받기

[Vercel](https://vercel.com/)에서 본인 계정을 만들고 로그인합니다. 아래 괄호는 명령이 끝나면 원래 폴더로 돌아오게 합니다.

```bash
(
  cd build/personal-share/viewer || exit 1
  npx vercel login || exit 1
  npx vercel deploy --prod
)
```

본인 계정에서 **새 프로젝트**를 만들고 현재 폴더를 프로젝트 루트로 정하세요. 빌드는 `npm run build`, 출력은 `dist`입니다. 첫 배포에서는 파일 주소가 비어 있어 재생되지 않는 것이 정상입니다.

Vercel의 Domains에서 고정 운영 주소를 확인하세요. 예를 들어 `https://my-viewer.vercel.app`입니다. 주소에 `/s/…` 또는 마지막 슬래시를 붙이지 마세요. 재배포 시 같은 프로젝트를 사용하도록 생성된 `.vercel/`을 보존하세요. [Vercel CLI 로그인](https://vercel.com/docs/cli/login) · [배포 명령](https://vercel.com/docs/cli/deploy)

### 3. Cloudflare R2와 읽기 전용 Worker 연결

1. [Cloudflare R2 시작 안내](https://developers.cloudflare.com/r2/get-started/)에 따라 본인 계정에서 R2를 활성화합니다.
2. [전용 버킷](https://developers.cloudflare.com/r2/buckets/create-buckets/)을 만드세요. 예시 이름은 `my-rl-shares`입니다. Worker가 읽기를 담당하므로 버킷의 공개 접근을 따로 켤 필요가 없습니다.
3. `build/personal-share/worker/wrangler.jsonc`의 `bucket_name`을 해당 버킷명으로, `VIEWER_ORIGIN`을 2단계의 정확한 Vercel 운영 주소로 변경합니다. `binding`은 `SHARES`로 유지하세요. `name`은 본인 계정에서 사용하지 않는 새 Worker 이름으로 정하세요.

```bash
(
  cd build/personal-share/worker || exit 1
  npx wrangler@4.168.0 login || exit 1
  npx wrangler@4.168.0 whoami
)
```

버킷을 만든 **본인 계정**이 맞는지 확인하세요. 처음이라면 Cloudflare에서 Workers 서브도메인을 설정한 후 진행하세요.

```bash
(
  cd build/personal-share/worker || exit 1
  npx wrangler@4.168.0 deploy --config wrangler.jsonc
)
```

출력된 `https://…workers.dev` 주소가 **R2 공개 파일 주소**입니다. 브라우저에서 주소 끝에 `/health`를 붙이면 `read-only` 응답이 보여야 합니다. 이 확인은 Worker가 켜진 것만 검사합니다. 실제 업로드는 6단계에서 확인합니다. [Wrangler 인증](https://developers.cloudflare.com/workers/wrangler/commands/general/) · [Worker 배포](https://developers.cloudflare.com/workers/wrangler/commands/workers/)

### 4. 뷰어에 공개 파일 주소 설정

`build/personal-share/viewer/public/config.json`에 방금 발급받은 Worker 주소를 넣습니다. 아래 예시의 값을 본인 주소로 바꾸세요.

```json
{"dataBase":"https://my-rl-share-files.my-subdomain.workers.dev"}
```

```bash
(
  cd build/personal-share/viewer || exit 1
  npx vercel deploy --prod
)
```

시크릿 창에서 `https://내-뷰어-주소/share-viewer/config.json`을 열어 로그인 없이 정확한 Worker 주소가 반환되는지 확인합니다. API 키를 이 파일이나 Vercel 프런트엔드에 넣지 마세요. 배포 보호 설정을 검토할 때는 공개할 뷰어 프로젝트만 대상으로 하세요.

### 5. 업로드 키를 로컬 서버에 전달

[Cloudflare R2 인증 안내](https://developers.cloudflare.com/r2/api/tokens/)에서 R2용 **Object Read & Write** 키를 만들고 전용 버킷으로 범위를 제한하세요. **S3 엔드포인트**는 업로드에 사용하는 주소입니다. R2 계정 화면의 엔드포인트를 사용하세요.

기본 설치 목록에 업로드용 `boto3`가 포함됩니다. 이전 설치라면 `.venv/bin/python -m pip install -e '.[sharing]'`을 실행하세요.

```bash
(
  umask 077
  cp -n examples/sharing/.env.example .env.sharing
  chmod 600 .env.sharing
)
```

`.env.sharing`을 로컬 편집기로 열고 아래 네 값을 입력합니다. 이 파일은 Git에서 제외됩니다. 셸에서 실행되는 파일이므로 직접 작성한 내용을 확인하세요.

| 환경변수 | 값 |
| --- | --- |
| `CVR_R2_ENDPOINT` | 본인 R2의 S3 API 엔드포인트 |
| `CVR_R2_BUCKET` | 3단계에서 만든 버킷 이름 |
| `CVR_R2_ACCESS_KEY_ID` | R2 Access Key ID |
| `CVR_R2_SECRET_ACCESS_KEY` | R2 Secret Access Key |

기존 수집이나 업로드를 마친 뒤 서버를 재시작합니다. 새 터미널에서 다시 시작할 때도 키를 불러와야 합니다. 아래 괄호는 키를 해당 실행 환경에만 전달합니다.

```bash
./stop.sh
(
  source .env.sharing || exit 1
  ./start.sh
)
```

[로컬 대시보드](http://127.0.0.1:8765)의 **공유 → 배포 연결**에서 **Vercel 뷰어 주소**에 2단계 운영 주소, **R2 공개 파일 주소**에 3단계 Worker 주소를 입력하고 **주소 저장**을 누릅니다. 이 입력란에는 공개 주소만 넣습니다.

### 6. 링크를 만들고 다른 환경에서 확인

1. 먼저 [관절 예제](../README.md#다음-실험과-발표-준비)로 테스트합니다. **공유본 만들기 → 미리보기 → 공유 링크 만들기 → 링크 복사** 순서로 진행합니다.
2. 결과는 `https://내-뷰어-주소/s/공유ID` 형식입니다. 로그아웃한 브라우저나 다른 기기에서 열고 3D 재생과 시간 이동을 확인합니다. 영상이 있다면 중간 구간으로 이동해 봅니다.
3. 업로드가 완료되면 로컬 서버를 종료해도 됩니다. Vercel, Worker, 버킷과 공유 파일은 계속 유지해야 합니다.
4. 노션에서 `/embed`로 링크를 넣습니다. 임베드가 차단되면 새 탭 링크를 사용하세요. [Notion 임베드 안내](https://www.notion.com/help/embed-and-connect-other-apps)
5. 원본을 바꿔도 기존 링크의 내용은 유지됩니다. 수정본은 새 공유본을 만들어 링크를 교체합니다. 공유본 삭제 시 공유 목록 파일이 제거됩니다. 다른 공유본과 중복되는 파일이나 이미 내려받은 파일, 캐시까지 삭제되지는 않습니다.

## 문제가 생기면

| 증상 | 확인할 항목 |
| --- | --- |
| 미리보기가 안 열림 | 공유 뷰어를 빌드한 뒤 로컬 서버를 다시 시작했는지 확인합니다. |
| 링크 만들기가 비활성화됨 | 로컬 공유본이 준비됐는지, 공개 주소를 저장했는지, 네 환경변수를 전달한 서버가 실행 중인지 확인합니다. |
| 뷰어의 파일 저장소가 다르다고 표시됨 | 운영 주소의 `/share-viewer/config.json`과 대시보드의 R2 공개 파일 주소가 일치해야 합니다. |
| 업로드가 거부됨 | 전용 버킷 이름, S3 엔드포인트, 키의 읽기·쓰기 범위와 계정을 확인합니다. |
| CORS 오류 또는 영상 탐색 실패 | Worker의 `VIEWER_ORIGIN`을 프로토콜까지 정확히 맞추고 다시 배포합니다. 프록시가 HTTP Range 요청을 전달하는지도 확인합니다. |
| 열리지만 3D만 느림 | 브라우저의 WebGL 지원과 하드웨어 가속을 확인합니다. 첫 3D 실행에는 렌더링 모듈 다운로드가 필요합니다. |
