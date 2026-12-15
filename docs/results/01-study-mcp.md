# 1단계: study-mcp 연결과 측정 (2026-12-15)

맥 M2 Pro 16GB, Docker Desktop VM 4.08 GiB(설정 4352 MiB), Hermes v1.0.3, Ollama 0.40.22, `mcp` 2.3.0.

## 1. 요약

| 확인 항목 | 결과 |
|---|---|
| Hermes CLI "다음 공부할 주제 알려줘" → `mcp__study__get_next_topics` | **3/3 성공**, 세 번 모두 감사 로그에 기록 |
| 컨테이너 메모리(`study-mcp`) | 55 MiB, 400회 호출 뒤 61 MiB (제한 256 MiB) |
| Docker 전체 예산 | 제한 합계 768 MiB, 실제 약 213 MiB / 4 GiB |
| pytest | 127개 통과 |

## 2. Hermes CLI 3회 시도

모델은 `qwen3-4b-cs`, Ollama 설정은 0단계와 같다(64K, KV q8_0, flash attention). 시도마다 새 세션이고, 기록이 없는 첫날 상태의 DB로 쟀다.

성공 기준은 세 가지를 모두 만족하는 것이다.
1. 모델이 처음 부른 도구가 `mcp__study__get_next_topics`다(Hermes `state.db`).
2. 그 시간에 `study-mcp`의 `tool_calls`에 성공 기록이 있다.
3. 최종 답에 서버가 1순위로 준 주제가 들어 있다.

| 시도 | 성공 | 전체 시간 | 첫 입력 토큰 | prefill | 생성(토큰, 시간) | 서버 처리 시간 | 답에 나온 후보 |
|---|---|---|---|---|---|---|---|
| 1 | O | 72.3초 | 3,696 | 12.2초 | 821, 23.1초 | 31.4ms | 3/3 |
| 2 | O | 32.3초 | 3,696 | 3.5초 | 814, 22.7초 | 7.6ms | 3/3 |
| 3 | O | 56.4초 | 3,696 | 3.5초 | 1,658, 48.4초 | 12.9ms | 3/3 |

- 세 번 모두 도구를 한 번만 불렀고, 인자는 `{"limit": 3}`, 클라이언트는 `hermes-agent/1.0.3`으로 남았다.
- 1회차 시간에는 모델 로드가 포함된다. 2~3회차의 prefill이 짧은 것은 앞 요청의 프롬프트 캐시를 다시 썼기 때문이다.
- 시간의 대부분은 모델의 생성(생각 토큰 포함)이다. 서버 처리 시간은 무시할 수준이다.
- **한계**: 질문 하나, 3회라 도구 호출 성공률이라고 볼 수 없다. 나머지 도구 3개는 통합 테스트로만 확인했고 4B 모델로는 아직 부르지 않았다. 성공률은 3단계에서 잰다.
- 재현: `python3 bench/hermes_study_trials.py --runs 3 --server-log <Ollama 로그> --out-dir bench/results/mac/study_mcp/trials`

## 3. 메모리 (`docker stats`)

| 컨테이너 | 시작 직후 | 400회 호출 뒤 | 제한 |
|---|---|---|---|
| `study-mcp` | 54.8 MiB | 60.5 MiB | 256 MiB |
| `searxng` | 152.5 MiB | 152.5 MiB | 512 MiB |
| 합계 | 207 MiB | 213 MiB | 768 MiB |

- 두 컨테이너가 제한까지 써도 768 MiB라 4 GiB 예산의 약 19%다.
- 호출은 동시 8개로 50회씩 `get_next_topics`를 불렀다. 모두 성공했고 p50 5.1ms, p95 47.5ms, 최대 435.2ms였다. 확인이 끝난 뒤 이 400건은 감사 로그에서 지웠다.

## 4. 연결 설정과 확인

- 프로필 설정 예시: `hermes/config.example.yaml`
- `cs-study mcp test study`: 연결 성공, 도구 4개 발견
- 허용하지 않은 Host 헤더는 421, `/healthz`는 `{"status":"ok","topics":49}`
- 컨테이너를 다시 시작해도 기록이 남는다(볼륨 `study-data`). 프로세스는 root가 아닌 uid 10001로 돈다.
- **Discord에는 study가 켜지지 않는다.** Hermes가 세션 도구를 정할 때 쓰는 함수(`tools/toolsets.py`의 `_get_platform_tools`)로 확인했다.

| `platform_toolsets` | 실제로 켜지는 툴셋 |
|---|---|
| `cli: [web, mcp-study]` | `study`, `web` |
| `discord: [web, no_mcp]` | `web` |
| `discord: [web]`(이전 설정) | `study`, `web` |

- `cs-study tools list --platform discord`는 등록된 MCP 서버를 플랫폼과 관계없이 보여주고, `prompt-size`는 MCP 도구를 세지 않는다. 둘 다 MCP가 꺼졌는지 확인하는 데 쓸 수 없다.
- 이번에는 gateway를 띄우지 않았다. 실제 Discord 메시지로는 확인하지 않았다.

## 5. `cs-study chat`이 gateway를 자동으로 띄운다

- gateway가 없는 상태에서 §2의 첫 시도를 실행하자, Hermes가 기본 프로필의 gateway를 launchd 작업으로 띄웠다: `gateway run --quiet --idle-exit --sessions-only`
- 로그로 확인한 동작
  - `Sessions-only gateway: messaging platforms and the cron ticker stay off`: Discord와 cron은 꺼져 있다.
  - `Auto-started gateway: exits after 600s with no clients, ...`: 600초 동안 쓰지 않으면 스스로 끝난다.
  - CLI의 질문은 이 gateway가 `platform=local` 세션으로 처리했다.
- 이번에는 측정이 끝난 뒤 직접 종료했다.
- 상시 gateway와 충돌하는지는 2단계에서 확인한다(PLAN 2단계 gateway 항목).

근거: `bench/results/mac/study_mcp/`
