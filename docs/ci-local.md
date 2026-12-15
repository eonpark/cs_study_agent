# CI를 로컬에서 GitHub와 비슷하게 돌리기

push 전에 아래 두 가지를 돌린다. 둘은 서로 다른 것을 검사한다.

| 검사 | 무엇을 잡나 | 명령 |
|---|---|---|
| 워크플로 파일 검사 | GitHub가 워크플로 파일을 받아 주는지(문법, `${{ }}` 식, 컨텍스트, 액션 입력) | `actionlint` |
| 깨끗한 클론에서 단계 실행 | `run:` 단계가 `.env`와 커밋 안 한 파일 없이도 통과하는지 | `scripts/ci_local.sh` |

## 왜 둘 다 필요한가 (2026-12-15 사례)

- `ci.yml`의 job 단위 `if:`에 `hashFiles()`를 썼다. GitHub는 이 위치에서 `hashFiles()`를 허용하지 않는다(job `if:`는 저장소를 체크아웃하기 전에 평가된다). 그래서 워크플로 파일 전체를 무효로 처리했다.
  ```
  Invalid workflow file: .github/workflows/ci.yml#L1
  (Line: 48, Col: 9): Unrecognized function: 'hashFiles'. ...
  ```
- 파일이 무효라 **어떤 job도 실행되지 않았다.** CI 골격을 처음 넣은 커밋부터 main과 PR 모두 같은 상태였다.
- 로컬에서는 통과했다. 로컬 검사가 YAML 파싱(PyYAML)과 `run:` 단계의 셸 스크립트 실행만 했기 때문이다. YAML로는 올바른 파일이라 파싱은 통과하고, 셸 스크립트에는 `if:` 식이 들어 있지 않다. GitHub의 식 평가 규칙은 한 번도 검사되지 않았다.
- 고친 방법: `hashFiles()` 조건을 체크아웃 뒤의 step 단위 `if:`로 옮겼다.

## 1. actionlint (워크플로 파일 검사)

- 설치: `brew install actionlint` 또는 [actionlint 저장소](https://github.com/rhysd/actionlint)의 설치 안내
- 실행: 저장소 루트에서 `actionlint`
- `scripts/ci_local.sh`는 actionlint가 설치되어 있으면 자동으로 먼저 돌린다. 없으면 "workflow file itself is NOT checked"를 출력한다. 이 줄이 보이면 워크플로 파일 검사는 안 된 것이다.

## 2. `scripts/ci_local.sh` (깨끗한 클론에서 모든 job 실행)

```bash
scripts/ci_local.sh            # HEAD
scripts/ci_local.sh origin/main
```

- **커밋된 내용만** 임시 폴더에 클론한다. `.env`, 커밋 안 한 파일, `.gitignore`된 로컬 파일이 없는 상태라 GitHub runner의 체크아웃과 같다. 그래서 커밋하지 않은 수정은 반영되지 않는다. 먼저 커밋한다.
- `ci.yml`의 모든 job(lint, test, docker)에서 `run:` 단계를 그대로 꺼내 실행한다. docker job 때문에 Docker가 켜져 있어야 한다. 워크플로를 고치면 스크립트를 고치지 않아도 따라간다.
- 환경변수를 비운다(`env -i`). 로컬 셸의 `SEARXNG_SECRET` 같은 값이 섞이지 않는다. 예외는 `DOCKER_CONFIG` 하나로, `docker compose` 플러그인을 찾는 데 필요하다.
- 셸은 GitHub 기본값과 같은 `bash --noprofile --norc -eo pipefail`이다.
- `uses:` 단계(`actions/checkout`, `actions/setup-python`, `astral-sh/setup-uv`)는 건너뛴다. 대신 임시 venv의 `python3`/`pip`/`uv`를 쓴다.
- step에 `if:`나 `env:`가 있으면 로컬에서 똑같이 재현할 수 없으므로 오류로 멈춘다.

## 3. 그래도 남는 차이

- 운영체제: GitHub는 `ubuntu-latest`(Linux), 로컬은 macOS다. GNU/BSD 도구 차이(`sed -i`, `grep -P` 등)는 잡지 못한다.
- `uses:` 액션은 로컬에서 실행하지 않는다. docker job은 로컬 아키텍처(arm64)로 빌드한다(GitHub는 amd64).
- 완전히 같은 환경이 필요하면 [act](https://github.com/nektos/act)로 Linux 컨테이너에서 워크플로를 돌릴 수 있다. 이미지가 크고 느려서 기본 절차에는 넣지 않았다.
- 최종 확인은 push 뒤 GitHub Actions 탭이다. "Invalid workflow file"은 job 목록이 아니라 실행 요약 맨 위에 나온다.
