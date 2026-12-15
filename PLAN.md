# CS Study Agent: 설계 계획서

> Hermes Agent(Nous Research, MIT) 위에 **로컬 LLM으로 도는 CS 면접 공부 도우미**를 만든다.
> 에이전트가 학습 기록을 보고 오늘의 주제를 정하고, 자료를 찾아 요약과 퀴즈를 만들어 매일 Discord로 보낸다.
>
> 로컬 LLM 인프라(Ollama, vLLM)를 직접 띄우고, 에이전트와 연동하고, 성능과 도구 호출 품질을 측정하고, 운영하는 과정을 함께 기록한다.

---

## 0. Hermes Agent 확인 결과 (근거)

- 확인 기준: `NousResearch/hermes-agent` `main` 브랜치, 커밋 `0978c78`(2026-12-10)
- 문서 경로는 저장소의 `apps/docs/content/en/` 기준이다.
- 확인하지 못한 내용은 **(확인 필요)** 로 표시했다.

### 0.1 설치와 Ollama 연결
- CLI만 설치: `curl -fsSL https://hermesagent.com/install.sh | bash`
  - 코드는 `~/.hermes/hermes-agent/`, 사용자 데이터는 `~/.hermes/`에 들어간다.
  - 근거: `getting-started/installation.md`
- Ollama는 OpenAI 호환 커스텀 엔드포인트로 연결한다. API 키는 필요 없다. 근거: `guides/local-ollama-setup.md`
  ```yaml
  model:
    default: "qwen3:8b"
    provider: "custom"
    base_url: "http://localhost:11434/v1"
  ```
- **64K 컨텍스트 하한이 강제된다.**
  - 코드에 `MINIMUM_CONTEXT_LENGTH = 64_000`이 있고, 이보다 작으면 `ValueError`로 실행을 거부한다.
  - Ollama에서는 `OLLAMA_CONTEXT_LENGTH=64000`, Modelfile `num_ctx`, `model.ollama_num_ctx` 중 하나로 맞춘다.
  - 근거: `agent/model_metadata.py:283`, `agent/agent_init.py:1866-1903`
  - **이 제약이 16GB 맥에서 가장 큰 리스크다.** §6 리스크 R1 참고.
- 속도 관련 문서 근거:
  - 느린 로컬 모델용 설정: `HERMES_API_TIMEOUT`(`.env`), `OLLAMA_KEEP_ALIVE=24h`
  - Hermes는 요청마다 시스템 프롬프트와 전체 도구 스키마를 보내서 첫 응답(prefill)이 느리다.
  - 프롬프트 크기는 `hermes prompt-size`로 측정할 수 있다.
  - 근거: `guides/local-ollama-setup.md` 트러블슈팅 절, `reference/cli-commands.md`
- 맥용 공식 가이드는 llama.cpp에서 `--cache-type-k/v q4_0`으로 KV 캐시를 줄이는 방법을 권장한다. 근거: `guides/local-llm-on-mac.md`

### 0.2 MCP 서버 연결
- 설정 위치는 `~/.hermes/config.yaml`의 `mcp_servers:`이다. 프로필을 쓰면 `~/.hermes/profiles/<name>/config.yaml`이다.
- 전송 방식: stdio(`command`/`args`), **Streamable HTTP(`url`, 기본)**, SSE(`transport: sse`)
- 도구 이름은 `mcp__<서버>__<도구>` 형식으로 등록된다.
- 도구 필터: `tools.include` / `tools.exclude`(glob 가능, 둘 다 쓰면 include 우선), `resources: false`, `prompts: false`
- 그 밖의 키: `timeout`(기본 300초), `connect_timeout`, `lazy`, `keepalive_interval`, `trust`
- 설정을 바꾸면 `/reload mcp`로 다시 불러온다.
- 근거: `reference/mcp-config-reference.md`, `user-guide/features/mcp.md`

### 0.3 cron과 메시징 게이트웨이
- 작업 생성: `hermes cron create "<cron식>" "<프롬프트>" --name ... --deliver discord`
  - 작업마다 지정할 수 있는 것: `--skill`(여러 개 가능), `--script`(실행 전 스크립트를 돌려 stdout을 맥락으로 주입), `--model/--provider`, `--workdir`, `--timezone`
  - 작업 정의는 `~/.hermes/cron/jobs.json`에 저장된다.
  - 근거: `user-guide/features/cron.md`, `guides/automate-with-cron.md`
- 작업별로 `enabled_toolsets`를 지정할 수 있다. 문서가 직접 "불필요한 툴셋은 매 호출마다 도구 스키마 프롬프트를 부풀린다"고 경고한다. 근거: `features/cron.md` 1465행 부근
- **gateway가 떠 있어야 에이전트 작업이 실행된다**(`hermes gateway`). 검증 실패 시 `blocked_config` 상태가 되고 LLM은 호출하지 않는다.
- cron 세션은 매번 새로 시작한다. 그래서 프롬프트에 필요한 정보를 모두 담아야 한다.
- **퀴즈 답장 맥락**: `cron.mirror_delivery: true`(기본 off) 또는 작업별 `attach_to_session: true`를 쓰면 보낸 메시지가 대화 세션에 들어간다.
  - Discord는 실행마다 새 스레드가 생겨서, 그 스레드에서 답하면 맥락이 이어진다.
  - 근거: `features/cron.md` 918-966행, `messaging/discord.md`("Threads stay isolated ... for session history")
- Discord 설정: 봇 토큰, `DISCORD_ALLOWED_USERS`, 홈 채널. 근거: `user-guide/messaging/discord.md`

### 0.4 스킬과 메모리
- 내장 메모리는 `~/.hermes/memories/MEMORY.md`(2,200자)와 `USER.md`(1,375자)로 된 작은 메모다.
  - 세션 시작 시점에 고정 스냅샷으로 들어간다.
  - 구조화된 학습 기록에는 맞지 않는다. 그래서 MCP로 별도 구현한다.
  - 근거: `features/memory.md`
- 같은 문서에 "30B 미만 작은 모델은 도구를 호출하지 않고 '저장했다'고 말만 하는 경우가 많다"는 경고가 있다. 이것이 측정 동기가 된다.
- **Hermes home 하나에는 에이전트 하나만 쓴다.** 그래서 전용 프로필 `hermes profile create cs-study`로 분리한다.
- 스킬은 `~/.hermes/skills/`에 SKILL.md(agentskills.io 형식)로 둔다.
  - `skills.external_dirs`로 저장소 안의 디렉터리도 스캔할 수 있다.
  - cron 작업에 `--skill`로 붙인다.
  - 근거: `features/skills.md`, `CONTRIBUTING.md` "SKILL.md format"

### 0.5 Portal 없이 웹 검색과 추출
- 도구는 `web_search`와 `web_extract` 두 개다.
- 백엔드는 검색과 추출을 따로 지정할 수 있다.
  - SearXNG(직접 운영, 무료, 검색만 가능, JSON 포맷을 켜야 함)
  - DDGS(키 없음), Brave 무료(월 2,000건), Firecrawl 무료(월 500 크레딧) 등
- 키가 전혀 없으면 Exa/Parallel/Firecrawl/Keenable의 무료 공개 한도를 돌아가며 쓴다. 이 기능은 `web.keyless_fallback`으로 끌 수 있다.
- `web_extract`는 기본 15,000자 예산(`web.extract_char_limit`)으로 잘라서 반환하고, 결과를 캐시한다(`~/.hermes/cache/web/`).
- 근거: `user-guide/features/web-search.md`, `user-guide/configuration.mdx` 3079행 부근
- **(확인 완료, 0단계)** 검색과 추출을 따로 지정하는 설정 키는 `web.search_backend`와 `web.extract_backend`다. SearXNG 주소는 `.env`의 `SEARXNG_URL`이다. Hermes v1.0.3 `user-guide/features/web-search.md`의 "Pair SearXNG with an extract provider" 절이 근거다. 적용 결과는 `docs/results/00-mac-memory-spike.md` §8.

### 0.6 기여 가이드와 이슈 현황
- 우선순위: 버그 수정 > 크로스플랫폼(macOS 포함) > 보안 > 성능·견고성 > 스킬 > 도구 > 문서
- 시작 전에 **열린 것과 병합된 것 모두에서 이슈와 PR 중복을 검색해야 한다.**
- 브랜치 이름은 `fix/…`, `feat/…`, `docs/…`, 커밋은 Conventional Commits를 쓴다.
- PR 전에 `just test`와 `just check`를 돌리고, PR은 하나의 논리적 변경만 담는다.
- 근거: `CONTRIBUTING.md`
- 이슈 현황(2026-12-11 GitHub API 기준)
  - 열린 이슈 약 55,000개, `good first issue` 라벨 0개
  - `area/local-models`, `provider/ollama` 라벨이 활발하다.
- 이 프로젝트와 직접 관련된 열린 이슈:
  - **#140179**: `OLLAMA_KV_CACHE_TYPE=q8_0`과 `OLLAMA_FLASH_ATTENTION=1`이면 Hermes가 멈춤. f16은 정상. → R1과 직결되고 기여 후보 1순위
  - #66452: qwen3.5 + Ollama에서 도구 호출이 빠지고 모델이 서술만 함(`needs-repro`)
  - #167031: reasoning_effort를 지정하지 않으면 thinking 모델에 medium이 기본으로 전달됨
  - #88401: `hermes mcp serve`가 stdio만 지원함(참고용)
- 라이선스 파일은 MIT다. GitHub API는 "Other"로 표시하지만 파일 내용은 MIT다.

---

## 1. 아키텍처

```mermaid
flowchart LR
  subgraph Mac["MacBook M2 16GB (호스트)"]
    OLL["Ollama (Metal GPU)\nqwen3:8b / qwen3:4b\n:11434 /v1"]
    subgraph HP["Hermes 프로필 cs-study"]
      GW["hermes gateway\n(cron 스케줄러 + Discord 어댑터)"]
      SK["skill: cs-daily-lesson"]
    end
    subgraph DK["Docker Desktop (메모리 4GB 제한)"]
      MCP["study-mcp\n(직접 구현, Python MCP SDK)\nStreamable HTTP :8765/mcp"]
      DB[("SQLite\n/data/study.db (볼륨)")]
      SX["SearXNG :8888\n(검색, JSON API)"]
    end
    BENCH["bench/ 하니스\n(OpenAI API 직접 호출)"]
  end
  EXT["키 없는 추출 경로\n(web_extract)"]
  DC["Discord\n(실행마다 새 스레드)"]
  USER(("나"))

  GW -- "LLM 요청" --> OLL
  GW -- "mcp__study__*" --> MCP
  MCP --- DB
  GW -- "web_search" --> SX
  GW -- "web_extract" --> EXT
  GW -- "매일 수업 + 퀴즈" --> DC
  USER -- "스레드에 답장" --> DC
  DC -- "답장 (mirror된 세션)" --> GW
  BENCH -- "고정 시나리오" --> OLL
  BENCH -- "list_tools 스키마" --> MCP
```

5단계에서는 맥 구성을 그대로 두고, 모델 서버만 클라우드 GPU(RTX 4090 또는 L4)의 Ollama나 vLLM으로 바꾼다. Hermes는 SSH 터널로 모델 서버에 붙는다. `bench/` 하니스는 네트워크 영향을 빼기 위해 GPU 인스턴스 안에서 직접 실행한다(§5.4 다이어그램).

### 구성요소별 역할

| 구성요소 | 위치 | 역할 |
|---|---|---|
| Ollama | 맥 호스트 (Docker 밖) | 로컬 LLM 추론. 맥 Docker는 GPU에 접근할 수 없어서 호스트에서 Metal로 돌림 |
| Hermes gateway | 맥 호스트, 프로필 `cs-study` | 에이전트 루프, cron, Discord 전송, MCP 클라이언트 |
| `study-mcp` | Docker 컨테이너 | **직접 구현.** 커리큘럼 그래프, 학습 기록, 다음 주제 산출, 퀴즈 채점, 도구 호출 감사 로그 |
| SQLite | `study-mcp` 볼륨 | 저장소. 파일 하나라 백업과 이관이 쉬움 |
| SearXNG | Docker 컨테이너 | 무료 메타검색. 한도가 없고 결과가 재현 가능함 |
| `bench/` | 저장소 스크립트 | 도구 호출 성공률, 지연, 메모리, 부하 측정. 같은 코드를 Ollama와 vLLM에 모두 씀 |

---

## 2. 설계 결정과 이유

| # | 결정 | 이유 |
|---|---|---|
| D1 | **Ollama는 호스트에서 실행하고, 나머지는 Docker 4GB 안에 둔다** | 맥 Docker는 Metal GPU를 쓸 수 없다. 메모리 예산을 명시적으로 나눠서 관리한다 |
| D2 | **학습 기록은 직접 만든 MCP 서버로 붙인다** (Hermes 메모리 대신) | 내장 메모리는 2,200자 메모라서 구조화된 질의가 안 된다. MCP는 Hermes 외에 다른 클라이언트에도 붙일 수 있는 표준 연동 방식이다 |
| D3 | **Streamable HTTP를 기본 전송으로 하고 stdio도 지원한다** | Hermes는 `url:`이 기본으로 Streamable HTTP다. 컨테이너로 띄우면 HTTP가 자연스럽다. stdio는 로컬 개발과 테스트용으로 남긴다. Open WebUI 등 다른 클라이언트가 붙는 방식은 **(확인 필요)** |
| D4 | **"다음 주제 결정"과 "퀴즈 채점"은 MCP 서버의 결정적 코드가 하고, LLM은 상위 3개 후보 중 하나를 고르게 한다** | 작은 모델은 판단과 도구 호출이 불안정하다. 정답이 있는 계산(선수 관계 충족, 복습 주기, 정답률)은 코드로 옮겨 실패 지점을 줄인다. |
| D5 | **도구는 4개로 시작하고, 도구 수와 설명을 실험 변수로 둔다** | 문서에도 툴셋이 많으면 프롬프트가 커진다고 나와 있다. cron 작업은 `enabled_toolsets`로 `web`과 study MCP만 허용한다 |
| D6 | **측정은 두 층으로 한다.** (a) OpenAI 호환 API를 직접 호출하는 하니스, (b) Hermes 전체 흐름 스모크 테스트와 MCP 서버 감사 로그 | (a)는 재현 가능하고 짧은 컨텍스트로 8B를 돌릴 수 있으며, vLLM에 그대로 재사용할 수 있다. (b)는 실제 운영 흐름을 검증한다. 감사 로그를 서버 쪽에서 남기면 Hermes 내부 로그 형식에 의존하지 않는다 |
| D7 | **Hermes 전용 프로필 `cs-study`를 쓴다** | 문서 권고(home 하나에 에이전트 하나)를 따른다. 평소 쓰는 Hermes 설정과 격리된다 |
| D8 | **검색은 SearXNG(Docker), 추출은 Hermes의 키 없는 경로를 쓴다** | 비용 0원에 가입도 필요 없다. 검색 결과는 재현 가능하다. 추출이 실패할 때의 처리는 R4에서 다룬다 |
| D9 | **메신저는 Discord를 쓰고 `attach_to_session: true`를 켠다** | 실행마다 스레드가 생겨서 날짜별 퀴즈 답장의 맥락이 분리된다 |
| D10 | **Docker compose 파일을 맥용(`compose.yaml`)과 GPU용(`compose.gpu.yaml`)으로 나눈다** | 같은 저장소로 클라우드 GPU에서 Ollama와 vLLM을 NVIDIA 런타임으로 띄운다 |
| D11 | **GitHub Actions에서 pytest, ruff, Docker 빌드를 돌린다** | 공개 저장소는 무료다. 병합 전에 테스트와 빌드를 자동으로 검증한다 |
| D12 | **결정 기록(ADR)과 트러블슈팅 로그를 `docs/`에 남긴다** | 문제를 어떻게 해결했는지 증상, 원인, 해결, 수치로 남긴다 |

### 2.1 MCP 도구 설계 (초기 4개)

| 도구 | 입력 | 출력 | 비고 |
|---|---|---|---|
| `get_next_topics` | `limit`(기본 3) | 후보 주제 목록: `topic_id`, 제목, 점수, 선정 이유(새 주제/복습 시기/취약), 선수 주제 | 점수 계산은 서버가 한다 |
| `get_learning_status` | 없음 | 영역별 진도, 취약 주제(최근 정답률 < 60%), 복습 예정 | "취약 주제 조회" 역할 |
| `save_daily_lesson` | `topic_id`, `summary`, `sources[]`(url, title), `quiz[]`(question, choices[4], answer_index) | `lesson_id`, `quiz_id` | 학습 완료 기록과 퀴즈 정답 저장을 한 번에 처리. 정답은 사용자에게 보내지 않음 |
| `submit_quiz_answers` | `quiz_id`, `answers`(예: `"1B 2A 3C"` 또는 배열) | 채점 결과, 해설용 정답, 갱신된 정답률 | **서버가 채점한다.** LLM이 채점하지 않음 |

- 다음 주제 점수 계산(단순하고 설명 가능하게):
  - 후보: ① 선수 주제를 모두 학습한 미학습 주제, ② 복습 예정일이 된 주제, ③ 취약 주제. "학습함"은 수업 기록이 1개 이상 있다는 뜻이다(퀴즈 통과까지 요구하면 진도가 막힌다).
  - 점수 = 미학습 `50 − 5×level` + 복습 `60 + 3×min(지연일, 10)` + 취약(최근 3회 정답률 < 60%) `30`. 해당하는 항목만 더한다. 동점이면 `topics.yaml`에 적힌 순서로 정한다.
  - 최근에 공부한 영역 감점: **새 주제에만** `3×(5 − d)`점을 뺀다. d는 그 영역을 마지막으로 공부한 뒤 지난 날수다(오늘 15, 어제 12, 2일 전 9, 3일 전 6, 4일 전 3, 5일 전부터 0).
    - 이유: 감점이 없으면 동점일 때 파일 순서대로 한 영역만 이어서 나온다. 영역이 5개라 5일이면 한 바퀴 돌도록 정했다. 새 주제는 최고 45점이고 복습은 최저 60점이라, 새 주제만 깎으면 복습 우선 원칙은 그대로다.
  - 상위 3개 중 같은 영역은 최대 2개로 제한한다.
  - 복습 간격은 1, 3, 7, 14일이고 14일 다음은 14일을 유지한다. 만점이면 다음 간격으로, 60% 이상이면 같은 간격 유지, 60% 미만이면 1일로 되돌린다.
    - 처음 안은 "오답이 나오면 처음 간격으로"였다(2026-12-15 변경). 퀴즈가 3문항이라 하나만 틀려도 1일로 돌아가면, 복습이 쌓여 새 주제를 배울 날이 줄어든다.
  - 이미 배운 주제를 다시 공부하면(`save_daily_lesson`) 간격 단계는 그대로 두고 예정일만 `오늘 + 현재 간격`으로 미룬다. 단계는 퀴즈 첫 시도로만 바뀐다.
    - 이유: 예정일을 그대로 두면, 퀴즈에 답하지 않은 주제가 계속 "복습 지연"으로 남아 매일 1순위로 나온다. 반대로 답 없이 단계를 올리면 확인하지 않은 학습이 복습 완료로 처리된다.
  - 날짜는 KST로 계산하고 저장은 UTC로 한다.
- 입력 검증(2026-12-15 확정)
  - `get_next_topics`: `limit`은 1~5
  - `save_daily_lesson`: 없는 `topic_id`는 오류, 퀴즈 1~5문항(기본 3), 보기 4개, `answer_index` 0~3, 출처는 http(s) URL만. 문항에 선택 필드 `explanation`을 둔다.
  - `submit_quiz_answers`: `"1B 2A 3C"`, `"B A C"`, 배열을 받는다. 빠진 문항은 오답이고, 해석할 수 없으면 채점하지 않고 오류를 돌려준다. 복습 일정과 정답률에는 **첫 시도만** 반영한다(정답을 본 뒤 다시 제출해 점수를 올리는 것을 막는다).
- 3단계 실험 변형: 도구 수를 3개로 줄이기(`get_learning_status`를 `get_next_topics`에 합침), `--script`로 후보를 미리 주입하기

### 2.2 SQLite 스키마

```
topics(id TEXT PK, title, area, level, description, ord, active)   -- YAML에서 빠지면 active=0
prerequisites(topic_id, prereq_id, PK(topic_id, prereq_id))        -- DAG, 로드 시 사이클 검사
lessons(id PK, topic_id, studied_at, summary, sources_json, created_at)
quizzes(id PK, lesson_id, items_json, created_at)                  -- 정답 포함
quiz_attempts(id PK, quiz_id, answered_at, correct, total, answers_json, is_first, created_at)
reviews(topic_id PK, last_reviewed_at, interval_days, due_at, step, last_score)
tool_calls(id PK, ts, client, tool, args_json, ok, error, latency_ms)   -- 감사 로그(측정용), args_json은 2KB까지
```

스키마 버전은 `PRAGMA user_version`으로 관리하고, WAL 모드와 외래키를 켠다. 커리큘럼 원본은 `curriculum/topics.yaml`로 Git에서 관리한다. 서버가 시작할 때 DB에 반영(upsert)한다.

### 2.3 에이전트 동작 흐름 (개선안)

```mermaid
sequenceDiagram
  participant Cron as Hermes cron (매일 08:00 KST)
  participant LLM as Ollama 로컬 LLM
  participant MCP as study-mcp
  participant Web as SearXNG / web_extract
  participant D as Discord 스레드
  participant Me as 나
  Cron->>LLM: 스킬 cs-daily-lesson + 고정 프롬프트
  LLM->>MCP: get_next_topics(limit=3)
  MCP-->>LLM: 후보 3개 + 이유
  LLM->>Web: web_search (주제 키워드, 최대 2회)
  LLM->>Web: web_extract (상위 2~3개 URL)
  LLM->>MCP: save_daily_lesson(요약, 출처, 퀴즈 3문항)
  MCP-->>LLM: quiz_id
  LLM-->>D: 최종 응답 = 요약 + 출처 + 퀴즈(정답 제외) + quiz_id
  Me->>D: 스레드에 "1B 2A 3C"
  D->>LLM: mirror된 세션에서 답장 처리
  LLM->>MCP: submit_quiz_answers(quiz_id, answers)
  MCP-->>LLM: 채점 결과
  LLM-->>D: 정답, 해설, 다음 복습일
```

초안에서 바꾼 점은 세 가지다.
1. 주제 결정과 채점을 서버 코드로 옮겼다(D4).
2. 자료 품질 판단은 스킬에 기준을 명시했다. 공식 문서, 대학 강의, 잘 알려진 기술 블로그를 우선하고, 광고성 페이지와 Q&A 복붙 페이지는 제외한다. 출처 URL은 반드시 포함한다.
3. 실패할 때의 동작을 정했다.
   - 검색이나 추출이 실패하면 모델 지식만으로 요약하고 "출처 없음"으로 표시한다.
   - `save_daily_lesson` 호출이 실패하면 퀴즈는 보내되 "기록 실패"를 표시한다.

---

## 3. 저장소 디렉터리 구조

```
cs_study_agent/
├── README.md
├── PLAN.md
├── LICENSE                         # MIT
├── .gitignore
├── .env.example                    # 키 이름만 적음 (값 없음)
├── compose.yaml                    # 맥: study-mcp + searxng (전체 메모리 4GB 이내)
├── compose.gpu.yaml                # 클라우드: ollama / vllm (NVIDIA 런타임)
├── .github/workflows/ci.yml        # ruff + pytest + docker build
├── ollama/
│   └── Modelfile.qwen3-4b-cs       # 맥 운영 모델: num_ctx 65536, num_predict 8192
├── hermes/
│   ├── config.example.yaml         # 프로필 cs-study용 (model, mcp_servers, web, cron, discord)
│   ├── skills/cs-daily-lesson/SKILL.md
│   ├── cron/jobs.example.json
│   ├── scripts/prefetch_candidates.py   # 3단계 실험용 --script 변형
│   └── install_profile.sh          # 프로필 생성, 설정 복사, external_dirs 연결
├── mcp_server/
│   ├── pyproject.toml              # uv, mcp SDK, pydantic, pyyaml
│   ├── Dockerfile
│   ├── src/study_mcp/
│   │   ├── server.py               # 도구 정의, stdio/HTTP 진입점
│   │   ├── service.py              # 도구 4개의 실제 동작(MCP와 무관, DB 읽기/쓰기)
│   │   ├── db.py                   # 스키마, 마이그레이션
│   │   ├── curriculum.py           # YAML 로드, DAG 검증
│   │   ├── scheduler.py            # 다음 주제 점수, 복습 주기
│   │   ├── grading.py
│   │   └── audit.py                # tool_calls 감사 로그
│   └── tests/
├── curriculum/
│   └── topics.yaml                 # 5개 영역, 40~60개 주제, 선수 관계
├── bench/
│   ├── scenarios/toolcall_v1.yaml  # 고정 시나리오 세트 (버전 관리)
│   ├── toolcall_bench.py           # 도구 호출 성공률
│   ├── latency_bench.py            # 맥 응답 시간
│   ├── load_bench.py               # 동시 요청 부하 (Ollama/vLLM 공용)
│   ├── sample_mem.sh               # 맥 메모리 샘플링
│   ├── gpu/
│   │   ├── runbook.md              # 클라우드 세션 1·2 순서 (분 단위)
│   │   ├── setup_ollama.sh         # 설치, 모델 다운로드, 기동, 헬스체크
│   │   ├── setup_vllm.sh           # 64K+YaRN / 16K 두 가지 기동
│   │   ├── ollama_matrix.sh        # KV 타입 × 컨텍스트 × NUM_PARALLEL 매트릭스
│   │   ├── prefix_cache_bench.py   # prefix caching on/off TTFT
│   │   ├── measure_rtt.sh          # 맥 → GPU 서버 RTT 측정, run_meta.json에 기록
│   │   └── nvidia_smi_log.sh       # nvidia-smi 1초 로그 + markers.csv
│   ├── summarize.py                # JSONL을 표와 그래프로 변환
│   └── results/                    # 요약 결과 커밋 (원본 JSONL은 크기를 보고 결정)
└── docs/
    ├── adr/0001-*.md ...           # 설계 결정 기록
    ├── troubleshooting.md          # 증상 → 원인 → 해결 → 수치
    └── results/                    # 측정 보고서 (README에서 링크)
```

---

## 4. 단계별 마일스톤

전체 기간은 약 **4~5주**(평일 저녁과 주말 기준)로 잡는다. 각 단계가 끝나면 `vX.Y` 태그를 단다.

### 0단계: 로컬 환경 세팅 (2~3일) → `v0.0`
**목표**: Hermes, Ollama, Docker가 맥에서 64K 컨텍스트로 돌아가는지 확인하고 메모리 예산을 확정한다.

작업:
- [x] Ollama 설치, `qwen3:8b`와 `qwen3:4b` 받기
- [x] 4B급 비교 모델 확정: 운영은 `qwen3:4b`(Qwen3-4B-Thinking-2507), 비교 후보는 Qwen3-4B-Instruct-2507(KV 구조 같음, §5.1. Ollama 태그는 3단계에서 확인)
  - 후보의 `config.json`(층 수, KV 헤드 수, head_dim)으로 64K KV 캐시 크기를 계산해서 고른다(R1 참고).
- [x] Ollama 환경변수 설정과 기록(실제 값은 컨텍스트 65,536, KV `q8_0`, flash attention 켬. 결과 문서 §2, §6): `OLLAMA_CONTEXT_LENGTH=64000`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE`, `OLLAMA_FLASH_ATTENTION`, `OLLAMA_KV_CACHE_TYPE`
- [x] **스파이크 테스트**: 아래 조합에서 `ollama ps`, 메모리, 스왑, 동작 여부를 표로 남긴다.
  - (8B, 4B) × (KV f16, q8_0)
  - #140179(q8_0에서 멈춤)가 재현되는지 확인한다.
- [x] Hermes 설치, `hermes profile create cs-study`, 커스텀 엔드포인트 연결, `hermes prompt-size` 기준값 기록
- [x] Docker Desktop 메모리를 4GB로 제한하고 SearXNG를 띄운 뒤 JSON API 확인
  - SearXNG와 JSON API(결과 문서 §8). 4GB 제한은 `v0.0` 태그 뒤에 적용했다: `MemTotal` 4.08 GiB(설정 4352 MiB, 결과 문서 §8.2)
- [x] Discord 봇 생성, `DISCORD_ALLOWED_USERS` 설정, 홈 채널 지정(결과 문서 §9)
- [x] 저장소 뼈대 만들기: `.gitignore`, `.env.example`, README 골격, CI 골격

**완료 기준**
- 표 `docs/results/00-mac-memory-spike.md`가 있다.
- 선택한 운영 모델로 Hermes CLI에서 `web_search`를 한 번 호출하는 데 성공한다.
- Discord로 테스트 메시지 1건을 받는다.

**완료 기준 점검 (2026-12-15)**: 세 가지 모두 충족.

| 기준 | 결과 | 근거 |
|---|---|---|
| 스파이크 표 | 충족 | `docs/results/00-mac-memory-spike.md` §5, §6 |
| CLI `web_search` 1회 성공 | 충족. `qwen3-4b-cs`, SearXNG 경유, 도구 0.94초 | 같은 문서 §8.4, `bench/results/mac/searxng/hermes_web_search_evidence.txt` |
| Discord 테스트 메시지 수신 | 충족. 홈 채널 `#일반`에 `hermes send`로 1건, 멘션 질문 답장 수신 | 같은 문서 §9 |

- `v0.0` 태그 시점에 남았던 Docker Desktop 4GB 제한은 이후 적용했다(위 작업 목록).

### 1단계: 학습 기록 MCP 서버 최소 기능 (4~5일) → `v0.1`
**목표**: 도구 4개를 갖춘 `study-mcp`가 stdio와 Streamable HTTP로 동작하고, Hermes에서 호출된다.

작업:
- [x] `curriculum/topics.yaml` 작성
  - 운영체제, 네트워크, DB, 자료구조/알고리즘, 컴퓨터구조 5개 영역에서 각 8~11개, 모두 49개 주제
  - 예: 프로세스 → 스레드 → 동기화 → 데드락
- [x] DB 스키마, YAML 로드, DAG 사이클 검사
- [x] `scheduler.py`(점수, 복습 주기), `grading.py`
- [x] 도구 4개 구현과 `tool_calls` 감사 로그
- [x] pytest: 스케줄러 경계 조건, 채점, DAG 검증, MCP 클라이언트로 `list_tools`와 `call_tool` 통합 테스트
- [x] Dockerfile, `compose.yaml`에 서비스 추가(헬스체크, 볼륨)
- [x] Hermes `mcp_servers.study`에 `url: http://127.0.0.1:8765/mcp`, `tools.include`, `resources: false`, `prompts: false` 설정
- [x] ADR 0001(MCP 전송 방식), 0002(주제 결정을 서버에서)

**완료 기준**
- CI가 통과한다.
- Hermes CLI에서 "다음 공부할 주제 알려줘"로 `mcp__study__get_next_topics`가 호출되고, 감사 로그에 남는다.

**완료 기준 점검 (2026-12-15)**

| 기준 | 결과 | 근거 |
|---|---|---|
| CI 통과 | 로컬 충족(`scripts/ci_local.sh`로 lint, test, docker 세 job). GitHub Actions는 PR에서 확인 | `docs/ci-local.md` |
| Hermes CLI에서 `get_next_topics` 호출과 감사 로그 | 충족. `qwen3-4b-cs`로 3/3 성공 | `docs/results/01-study-mcp.md` §2 |

### 2단계: 에이전트 흐름 연결과 매일 전송 (4~5일) → `v0.2`
**목표**: 매일 08:00 KST에 Discord 스레드로 수업과 퀴즈가 오고, 답장하면 채점되어 기록된다.

작업:
- [ ] `cs-daily-lesson` 스킬 작성(절차, 자료 선정 기준, 출력 형식, 실패할 때의 동작)
- [ ] cron 작업 생성
  - `--skill cs-daily-lesson --deliver discord`
  - `enabled_toolsets`는 `web`과 study MCP만
  - `attach_to_session: true`, 타임존 `Asia/Seoul`
- [ ] Discord 툴셋을 `[web, no_mcp]`에서 **필요한 study 도구만 허용**하는 방식으로 변경(R15)
  - 이유: 스레드의 퀴즈 답장을 채점하려면 Discord 세션에서 `submit_quiz_answers`를 부를 수 있어야 한다. 수업을 저장하는 `save_daily_lesson`은 cron이 부르므로 Discord에는 필요 없다.
  - `tools.include`로 도구 단위 제한은 된다. 하지만 이 설정은 `mcp_servers.<서버>`에 있어 모든 플랫폼에 똑같이 적용된다. 플랫폼 목록(`platform_toolsets`)은 서버 단위로만 고른다(Hermes v1.0.3 코드와 문서로 확인).
  - 후보 방법: 같은 URL을 다른 이름으로 한 번 더 등록한다. 예: `study`(도구 4개, CLI와 cron용), `study-chat`(`include: [submit_quiz_answers]`, Discord용)을 두고 `discord: [web, mcp-study-chat]`으로 한다.
    - Hermes 판정 함수로는 이때 Discord에 `study-chat`과 `web`만 켜진다(임시 프로필, 2026-12-15).
    - 실제로 연결했을 때 Discord 세션에 `submit_quiz_answers` 하나만 보이는지는 **(확인 필요)**
  - `hermes tools disable --platform discord study:<도구>`로는 제한할 수 없다. `--platform`과 관계없이 서버 공통의 `tools.exclude`에 적히고, `include`가 있으면 `exclude`는 무시된다.
- [ ] `hermes cron run <id>`로 수동 실행해서 검증하고, 스레드 답장에서 `submit_quiz_answers` 호출 확인
- [ ] cron 작업의 `enabled_toolsets`에서 `clarify` 제외
  - 이유: `clarify`는 사람에게 되묻고 답을 기다리는 도구다. 대화형(Discord 멘션)에서는 정상 동작이지만, cron 실행에는 답할 사람이 없다. 0단계 Discord 테스트에서 모호한 질문("답좀")에 모델이 `clarify`를 호출했고, 90초 기다린 뒤(`agent.clarify_timeout` 기본값) 시간 초과로 넘어갔다(`docs/results/00-mac-memory-spike.md` §9.4).
  - Hermes v1.0.3은 cron 세션에서 `clarify`, `messaging`, `cronjob` 툴셋을 항상 끈다. 작업별 `enabled_toolsets`에 넣어도 다시 켜지지 않는다(`cron/scheduler.py` `_resolve_cron_disabled_toolsets`, 문서 `guides/cron-troubleshooting.md` "Skills that require interactive tools", `developer-guide/cron-internals.md`).
  - 그래도 작업 정의에는 `clarify`를 명시적으로 넣지 않는다(`web`과 study MCP만). Hermes 동작이 바뀌어도 작업 정의만 보고 판단할 수 있게 하기 위해서다.
  - 확인할 것: `hermes cron run <id>` 수동 실행 기록에 `clarify` 호출이 없는지 본다. 그리고 `clarify`가 없을 때 모델이 **본문으로 되묻고 끝내지 않는지** 본다. 0단계 테스트에서도 시간 초과 뒤 모델이 본문으로 같은 질문을 다시 했다. 스킬(`cs-daily-lesson`)에 "질문하지 말고 기본값으로 진행한다"는 지시를 넣는다.
- [ ] cron 작업 실행 시간 상한 설정
  - 이유: 출력 상한 `num_predict`(`ollama/Modelfile.qwen3-4b-cs`, 8192)는 요청 하나만 막는다. 잘리면 Hermes가 이어 쓰기 요청을 보내므로 한 턴 전체는 막지 못한다(`docs/results/00-mac-memory-spike.md` §7.6, `docs/troubleshooting.md` 3번).
  - Hermes cron에 작업별 시간 상한 설정이 있는지 **(확인 필요)**. 없으면 cron 바깥에서 실행 시간을 감시하는 방법을 정한다.
- [ ] gateway를 상시 실행하는 방법 정하기: 맥 `launchd` 또는 Hermes 기본 서비스 방식
  - **0단계에서 확인한 구조(Hermes v1.0.3)**: gateway는 호스트당 하나다. 기본 프로필에서 띄운 gateway(`hermes gateway run`/`install`)가 `profiles/` 아래 모든 프로필을 한 프로세스에서 처리한다(multiplexing, 기본값). `cs-study gateway run`/`install`은 거부된다(종료 코드 78).
  - 따라서 launchd로 등록한다면 `cs-study`가 아니라 기본 프로필의 `hermes gateway install`을 등록한다. 이때 `cs-study`의 Discord 어댑터와 cron도 그 프로세스가 맡는다.
  - 주의
    - 기본 프로필의 모델 설정도 gateway가 읽는다(0단계 측정 때 기본 프로필 모델은 외부 API 모델이었다). 기본 프로필에는 메신저 토큰과 cron 작업을 두지 않거나, 모델을 로컬로 바꾼다.
    - 같은 봇 토큰을 두 프로필에 넣으면 뒤쪽 어댑터가 `duplicate_credential`로 멈춘다.
    - 프로필별 gateway(`gateway.standalone: true`, `--force`)는 문서상 임시 호환 경로라 쓰지 않는다.
  - **CLI가 자동으로 띄우는 gateway와 충돌하는지 확인한다.** gateway가 없을 때 `cs-study chat`을 실행하면 Hermes가 기본 프로필의 세션용 gateway(`gateway run --idle-exit --sessions-only`)를 launchd 작업으로 띄운다. 메신저와 cron은 꺼져 있고 600초 동안 쓰지 않으면 끝난다(`docs/results/01-study-mcp.md` §5).
    - 상시 gateway가 먼저 떠 있을 때: `cs-study chat`이 새로 띄우지 않고 거기에 붙는지
    - 세션용 gateway가 먼저 떠 있을 때: 상시 gateway가 이를 교체하고 Discord와 cron을 켜는지. 코드에는 처리 중인 작업이 있으면 교체하지 않는다고 되어 있다(`hermes_cli/gateway_runtime.py` `_upgrade_sessions_only`). 이때 08:00 cron이 빠질 수 있는지 본다.
  - 근거: Hermes `user-guide/multi-profile-gateways.md` "No new per-agent gateways", "Which agents are served", `docs/results/00-mac-memory-spike.md` §9
- [ ] 7일 연속 운영하면서 성공, 실패, 소요 시간을 `docs/results/02-daily-run-log.md`에 기록

**완료 기준**
- 7일 중 5일 이상 정상 전송된다.
- 퀴즈 답장 3건 이상이 DB에 기록된다.
- 실패 원인이 트러블슈팅 문서에 정리되어 있다.

### 3단계: 도구 호출 성공률 측정과 개선 (5일) → `v0.3`
**목표**: 8B와 4B의 도구 호출 성공률을 숫자로 내고, 개선 전후 차이를 보인다. 상세는 §5.1과 §5.2.

작업:
- [ ] 시나리오 세트 `toolcall_v1.yaml` 30개 작성
- [ ] `toolcall_bench.py`: MCP `list_tools`로 받은 스키마를 OpenAI tools 형식으로 바꿔 Ollama `/v1/chat/completions`에 보내고 채점
- [ ] 기준선(B0) 측정, 실패 유형 분류
- [ ] 개선 변형 V1~V4 측정(§5.2)
- [ ] Hermes 전체 흐름 스모크 테스트(cron 수동 실행 10회)를 감사 로그로 집계
- [ ] 맥 응답 시간과 메모리 측정(§5.3)
- [ ] 결과 보고서 `docs/results/03-toolcall.md`

**완료 기준**
- 모델 2개 × 변형 5개 × 30개 시나리오 × 5회 반복의 결과표가 있다.
- 가장 좋은 변형을 운영 설정에 반영하고 ADR로 남긴다.

### 4단계: docker compose로 전체 스택 정리 (2일) → `v0.4`
**목표**: 새 맥에서 README만 보고 30분 안에 띄울 수 있다.

작업:
- [ ] `compose.yaml` 다듬기: 리소스 제한(`mem_limit`), 헬스체크, 재시작 정책, 이름 있는 볼륨, `.env` 연동
- [ ] SQLite 백업 스크립트(`sqlite3 .backup`)
- [ ] `hermes/install_profile.sh`로 Hermes 설정을 재현 가능하게 만들기
- [ ] `compose.gpu.yaml` 초안(ollama, vllm 서비스, `deploy.resources.reservations.devices`)
- [ ] `docker stats`로 컨테이너 메모리 실측해서 README에 기록
- [ ] (선택) Hermes 자체를 컨테이너로 띄우는 프로필 검토. 공식 이미지가 있지만 메모리 사용량은 **(확인 필요)**

**완료 기준**
- `docker compose up -d` 한 번으로 MCP와 SearXNG가 정상 상태가 된다.
- Docker 전체 메모리가 4GB 미만이다.
- 처음부터 새로 설치하는 리허설을 1회 통과한다.

### 5단계: NVIDIA GPU에서 Ollama 서버 운영과 vLLM 운영·최적화 (준비 3일 + GPU 세션 2회) → `v0.5`
**목표**: 클라우드 GPU 1장(RTX 4090 24GB, 대안 L4)에서 다음 네 가지를 한다. **예산 상한 $10.** 상세는 §5.4.
1. **Ollama를 GPU 서버로 운영**하면서 설정별 GPU 메모리와 동작 여부를 기록한다. 같은 설정의 맥 결과와 비교한다.
2. **Hermes의 모델 엔드포인트를 GPU Ollama에서 GPU vLLM으로 바꿔** 실제 에이전트 흐름(cron)을 돌린다.
3. **vLLM을 튜닝**한다. Hermes 실제 프롬프트로 prefix caching을 켜고 끈 상태를 비교하고, 선택 사항으로 스케줄러와 메모리 옵션을 바꿔 본다.
4. 동시 요청이 늘어난다고 가정하고 Ollama와 vLLM을 비교해서 **어떤 조건에서 vLLM으로 바꾸는 게 맞는지** 판단한다.

운영 방식:
- Hermes, study-mcp, SearXNG, Discord는 맥에 그대로 둔다.
- GPU 인스턴스의 모델 서버만 SSH 터널로 맥의 `localhost`에 연결한다.
- 이렇게 하면 세 실행(맥 Ollama, GPU Ollama, GPU vLLM)에서 **모델 엔드포인트 외의 조건이 같다.** Hermes도 터널 주소를 로컬 서버로 인식하므로 64K 하한과 타임아웃 동작이 맥과 같다.
- **터널을 거치는 것은 Hermes(cron, 스모크 테스트)뿐이다.** 네트워크 지연이 결과에 섞이지 않게, 벤치마크 스크립트는 모두 **GPU 인스턴스 안에서 `localhost`로 직접 실행한다.** 해당 스크립트는 `ollama_matrix.sh`, `latency_bench.py`, `load_bench.py`, `prefix_cache_bench.py`, `toolcall_bench.py`다.
  - 맥의 §5.3 측정도 같은 기계 안에서 실행했으므로, 이렇게 해야 조건이 같아진다.
  - Hermes가 거치는 터널의 지연은 RTT로 측정해서 따로 보정한다(§5.4.3).

준비(로컬, 비용 없음):
- [ ] `bench/gpu/runbook.md`를 아래 분 단위 순서대로 작성한다. 명령어는 복사해서 붙여 넣을 수 있게 쓴다.
- [ ] `setup_ollama.sh`와 `setup_vllm.sh`를 작성한다.
  - 설치, 모델 다운로드, 기동, 헬스체크, `markers.csv`에 구간 시작과 끝 기록
- [ ] `ollama_matrix.sh`로 Ollama 설정 매트릭스(§5.4.2)를 자동으로 돌린다.
- [ ] `prefix_cache_bench.py`(§5.4.4)를 작성한다.
- [ ] GPU용 스크립트는 모두 **맥 Ollama로 미리 실행해 본다.** GPU 세션에서 처음 돌리는 스크립트가 없게 한다.
- [ ] `toolcall_bench.py`에 `--tools-file` 옵션을 둔다.
  - GPU 인스턴스에서는 맥의 study-mcp에 접근할 수 없다. 그래서 MCP `list_tools` 결과를 `tools_snapshot.json`으로 미리 저장해 가져간다.
  - 맥에서 MCP를 직접 호출한 결과와 스냅샷으로 돌린 결과가 같은지 확인해 둔다.
- [ ] `measure_rtt.sh`를 작성한다(§5.4.3 RTT 측정 방법). 맥에서 로컬 Ollama로 실행해 보고 기준값(RTT ≈ 0)을 확인한다.
- [ ] Hermes 프로필에 모델 블록 3개를 준비해 둔다(`mac-ollama`, `gpu-ollama`, `gpu-vllm`). 바꾸는 절차를 리허설한다.
- [ ] study-mcp 측정용 DB 스냅샷(`bench.db`)을 만들고 복원 스크립트를 준비한다. 엔진별 cron 실행이 같은 학습 상태에서 시작하게 하려는 것이다.
- [ ] §5.4.1의 메모리 추정을 실제 AWQ 체크포인트 크기로 다시 계산한다.
- [ ] YaRN 설정은 명령어를 두 가지 형태로 준비해 둔다. vLLM 버전마다 옵션 형태가 다를 수 있기 때문이다 **(확인 필요)**.
- [ ] 가격과 인스턴스 종류 확인 **(확인 필요)**
  - RunPod와 Vast.ai의 RTX 4090, L4 시간당 단가, 스토리지 요금
  - 컨테이너형 인스턴스에서 Docker를 쓸 수 있는지
  - **리전: 가능하면 아시아 리전(맥과 가까운 한국, 일본, 싱가포르 등)으로 고른다.**
    - 아시아 리전에 가용 GPU가 없거나 단가 차이 때문에 예산($1.4/h 기준)을 넘으면 다른 리전을 쓴다.
    - 고른 리전과 그 이유를 `run_meta.json`과 ADR에 남긴다.
    - 두 세션은 가능하면 같은 리전에서 한다.
  - 결정 후 ADR로 남긴다.

GPU 세션 런북(`bench/gpu/runbook.md`):

세션 1: GPU Ollama 운영 (계획 170분, 상한 180분)

| 시각 | 작업 |
|---|---|
| T+0–10 | 인스턴스 생성(가능하면 아시아 리전), SSH 접속, `nvidia-smi` 확인, `nvidia_smi_log.sh` 백그라운드 시작, `run_meta.json` 기록(리전 포함) |
| T+10–20 | Ollama 설치, `qwen3:8b` 받기, 저장소 클론과 벤치마크 환경 설치(`uv sync`). 맥에서 SSH 터널(11434) 연결, **`measure_rtt.sh`로 RTT를 측정해 `run_meta.json`에 기록** |
| T+20–25 | 맥: `bench.db` 복원, Hermes 엔드포인트를 `gpu-ollama`로 전환, gateway 재시작, `hermes chat -q`로 스모크 테스트 1회 |
| T+25–75 | GPU 인스턴스 안에서 `ollama_matrix.sh`로 설정 매트릭스 실행(§5.4.2). 64K 설정에서는 맥에서 터널로 Hermes 스모크 테스트도 함께 한다(#140179 재현 여부 확인) |
| T+75–85 | `OLLAMA_KEEP_ALIVE` 비교: 0과 24h에서 콜드 로드 시간, 유휴 후 GPU 메모리 해제 여부 |
| T+85–105 | GPU 인스턴스 안에서 `latency_bench.py`를 맥과 같은 조건(§5.3)으로 실행 |
| T+105–140 | 운영 설정(매트릭스에서 고른 64K 설정)으로 Hermes cron 수동 실행 10회(§5.4.3) |
| T+140–160 | GPU 인스턴스 안에서 `load_bench.py`로 Ollama 부하 측정(16K 설정, §5.4.5) |
| T+160–170 | `measure_rtt.sh`로 RTT 재측정(세션 끝 값), 결과 rsync, 로그 정지, **인스턴스와 스토리지 삭제**, 비용 기록 |

세션 2: GPU vLLM 운영과 튜닝 (계획 185분, 상한 195분)

| 시각 | 작업 |
|---|---|
| T+0–10 | 인스턴스 생성(vLLM 이미지, 세션 1과 같은 리전), `nvidia_smi_log.sh` 시작, `run_meta.json` 기록(리전 포함), 저장소 클론과 `uv sync` |
| T+10–25 | AWQ 모델 다운로드. vLLM을 64K와 YaRN 설정으로 기동(prefix caching은 기본값). 시작 로그의 KV 캐시 토큰 수를 기록하고, 약 40K 토큰 요청으로 정상 동작 확인 |
| T+25–30 | 맥에서 SSH 터널(8000) 연결, **`measure_rtt.sh`로 RTT를 측정해 `run_meta.json`에 기록**, Hermes 엔드포인트를 `gpu-vllm`으로 전환, 스모크 테스트 1회(응답 `content`가 비지 않는지 확인) |
| T+30–65 | `bench.db`를 복원하고 Hermes cron 수동 실행 10회 |
| T+65–90 | GPU 인스턴스 안에서 prefix caching 마이크로 벤치: 켠 상태에서 측정하고, vLLM을 재기동해 끈 상태에서 측정 |
| T+90–110 | (선택) prefix caching을 끈 상태로 Hermes cron 5회 |
| T+110–115 | vLLM을 16K, YaRN 없이 재기동 |
| T+115–140 | GPU 인스턴스 안에서 `load_bench.py`로 세션 1과 같은 부하 매트릭스 실행 |
| T+140–150 | GPU 인스턴스 안에서 `toolcall_bench.py --tools-file tools_snapshot.json` 30개 시나리오 × 1회 실행 |
| T+150–175 | (선택) vLLM 튜닝: `--max-num-seqs`, `--gpu-memory-utilization`(§5.4.6) |
| T+175–185 | `measure_rtt.sh`로 RTT 재측정(세션 끝 값), 결과 rsync, 로그 정지, **인스턴스와 스토리지 삭제**, 비용 기록 |

시간과 예산 계산:
- 계획 GPU 시간은 170분 + 185분 = 약 6시간이다. 예비 30분을 더하면 **6.5시간**이다.
- 스토리지와 기타 비용 예비로 $0.5를 빼면, 시간당 단가가 **$1.4 이하**일 때 $10 안에 들어온다. 6.5시간 × $1.4 = $9.1이다.
- 실제 단가는 **(확인 필요)**. 단가가 이보다 높거나, 진행 중에 누적 비용이 **$8**에 닿으면 아래 순서대로 뺀다.

빼는 순서(위에서부터 먼저 뺀다). 우선순위는 Ollama 운영 기록 > Hermes on vLLM 운영 > prefix caching > 나머지다.
1. (선택) vLLM 튜닝(§5.4.6), −25분
2. vLLM에서 `toolcall_bench.py` 실행, −10분
3. prefix caching을 끈 상태의 Hermes cron 5회, −20분. 마이크로 벤치는 유지한다.
4. 부하 측정 축소: 동시성 1, 4, 16만, 요청 32개씩. −20분(두 엔진 합계)
5. 부하 측정 전체 제외. 보고서 3~4절은 Hermes 전체 흐름 결과와 prefix caching 결과로만 쓴다.
6. prefix caching 마이크로 벤치 제외
7. Hermes on vLLM cron 실행을 10회에서 5회로 줄임
- 끝까지 유지하는 것: 세션 1의 Ollama 운영 기록(매트릭스, KEEP_ALIVE, latency, Hermes cron 10회)

**완료 기준**
- [ ] **Ollama 운영 기록**: `bench/results/ollama_config_summary.csv`에 맥과 GPU 행이 같은 열로 들어 있다(§5.4.2).
  - 설정별 GPU 메모리와 동작 여부, `nvidia-smi` 로그(메모리, 사용률, 전력), KEEP_ALIVE 비교 결과
- [ ] **Hermes on vLLM 운영**: 맥 Ollama, GPU Ollama, GPU vLLM 세 가지의 cron 10회 비교표(§5.4.3)
  - 끝까지 성공한 비율, 실행당 소요 시간, 실행당 도구 호출 수
- [ ] **prefix caching**: Hermes 실제 크기 프롬프트에서 켰을 때와 껐을 때의 TTFT 비교표와 가설 검증 결과(§5.4.4)
- [ ] `docs/results/05-ollama-vs-vllm.md`가 §5.4.8의 흐름대로 작성되어 있고, vLLM 전환 판단 기준이 표로 정리되어 있다.
- [ ] 실제 사용 금액이 $10 이하다. 뺀 항목이 있으면 보고서에 적는다.

### 6단계: 오픈소스 기여 (2~3일, 3단계 이후 병행 가능) → `v1.0`
**목표**: Hermes 이슈나 PR 1건 이상, MCP 서버 공개.

작업:
- [ ] CONTRIBUTING에 따라 기존 이슈와 PR을 먼저 검색(열린 것, 병합된 것 모두)
- [ ] 후보 1: **#140179** 맥 M2 재현 데이터(설정, 로그, 메모리)를 이슈 댓글로 제공. 원인을 찾으면 `fix/` PR
- [ ] 후보 2: 0~3단계에서 발견한 문서 오류나 macOS 문제를 `docs/` 또는 `fix/` PR로
- [ ] 후보 3: 8B와 4B 도구 호출 측정 결과를 `area/local-models` 관련 이슈에 데이터로 공유
- [ ] 후보 4: **custom 엔드포인트에 출력 상한 미전송, 이어 쓰기 시 `num_predict` 덮어쓰기 추정**
  - 관찰(Hermes v1.0.3 `0d1146454c1f`, Ollama 0.40.22)
    - Hermes는 custom(OpenAI 호환) 엔드포인트에 `max_tokens`를 보내지 않는다. 문서(`integrations/providers.md`)에도 그렇게 적혀 있다.
    - Ollama Modelfile의 `num_predict 300`에 걸려 `finish_reason=length`가 되면 Hermes가 이어 쓰기 요청을 보낸다. 그 요청은 상한을 넘어 1,741토큰을 생성했고, 최종 답에 reasoning 문장이 섞였다.
  - 재현 절차
    1. `ollama create qwen3-4b-cs-cuttest`. Modelfile은 `FROM qwen3-4b-cs`와 `PARAMETER num_predict 300`.
    2. `cs-study` 프로필(provider custom, `base_url http://localhost:11434/v1`)에서 `cs-study chat -Q -m qwen3-4b-cs-cuttest -q "프로세스와 스레드의 차이를 두 문장으로 설명해 줘."`
    3. Ollama 서버 로그에서 요청별 `eval time ... / N tokens`를 보고, Hermes `agent.log`에서 `API call #1 truncated: finish_reason=length out=300 cap=None`을 확인한다.
    4. 덮어쓰기 여부 확인 **(확인 필요)**: `OLLAMA_DEBUG_LOG_REQUESTS=1`로 서버를 띄우고, 이어 쓰기 요청 본문에 `max_tokens`가 있는지 본다.
  - 근거 파일
    - `bench/results/mac/hermes/cuttest/evidence_num_predict_300.txt`
    - `docs/results/00-mac-memory-spike.md` §7.6
    - `docs/troubleshooting.md` 3번
  - 기존 이슈를 먼저 검색한 뒤, 이슈 댓글 또는 새 이슈로 제출한다.
- [ ] 후보 5: **`hermes tools`로 저장하면 `platform_toolsets`의 `no_mcp`가 지워져 MCP 서버가 다시 켜짐**
  - 관찰(Hermes v1.0.3 `0d1146454c`): `_save_platform_tools`(`hermes_cli/tools_config.py`)가 저장할 때 `no_mcp`를 뺀다. 코드 주석에 따르면 선택 화면에서 MCP를 다시 켤 방법이 없어서 **일부러** 지운다.
  - 문제: 선택 화면만이 아니라 `hermes tools enable/disable` 명령도 같은 함수를 쓴다. 그래서 도구를 **끄는** 명령이 등록된 MCP 서버를 모두 켠다. 출력에는 `✓ Disabled: tts`만 나오고 경고가 없다.
  - 재현 절차(임시 `HERMES_HOME`에서 재현함, 2026-12-15)
    1. `config.yaml`에 `platform_toolsets.discord: [web, no_mcp]`와 `mcp_servers.study`를 넣는다. 이때 Discord에 켜지는 툴셋은 `web`이다.
    2. `hermes tools disable --platform discord tts`
    3. `config.yaml`이 `discord: [web]`으로 바뀌고, 켜지는 툴셋은 `study, web`이 된다.
  - 선택 화면(`hermes tools`)에서 저장하는 경우는 코드로만 확인했다.
  - 제안할 방향: `enable/disable` 명령은 `no_mcp`를 보존하고, 선택 화면은 지우기 전에 알린다. 의도된 동작이 섞여 있으므로 이슈로 먼저 묻는다.
- [ ] 후보 6: **`hermes tools disable --platform <플랫폼> <서버>:<도구>`가 플랫폼을 무시하고, `include`가 있으면 효과가 없음**
  - 관찰: `--platform discord study:save_daily_lesson`을 실행하면 `✓ Disabled`가 나오지만, 서버 공통의 `mcp_servers.study.tools.exclude`에만 적힌다. `tools.include`가 있으면 `exclude`는 무시되므로(`tools/mcp/models.py` `ToolFilterPolicy.from_raw`) 도구는 계속 켜져 있다.
  - 설정 파일의 변화는 재현했고, 도구가 계속 켜져 있다는 것은 코드로만 확인했다. 실제 세션으로 **(확인 필요)**
- [ ] `study-mcp`를 별도 패키지로 정리하고 README, 사용 예시(Hermes와 다른 MCP 클라이언트) 작성

**완료 기준**
- 링크 가능한 이슈 댓글 또는 PR이 1건 이상 있다. 병합 여부는 완료 기준에 넣지 않는다.
- 공개 저장소의 README에 기여 내역 섹션이 있다.

---

## 5. 측정 계획 상세

공통 원칙:
- 모든 측정 원본은 **JSONL 한 줄 = 한 번의 시도**로 남긴다.
- 실행 메타데이터 파일(`run_meta.json`)을 같이 남긴다: git 커밋, 모델 태그와 다이제스트, Ollama/vLLM 버전, 환경변수, 하드웨어, 시각.
- `summarize.py`가 원본을 마크다운 표와 PNG 그래프로 바꾼다.
- 맥 측정 중에는 다른 무거운 앱을 끄고, 끈 상태를 메타데이터에 기록한다.

### 5.1 로컬 모델별 도구 호출 성공률 (8B vs 4B)

**시나리오 세트** `toolcall_v1.yaml`, 30개, 각각 기대 결과를 붙인다.

| 유형 | 개수 | 예시 | 기대 |
|---|---|---|---|
| 단일 도구 선택 | 10 | "오늘 뭐 공부할지 후보 보여줘" | `get_next_topics` |
| 인자 정확도 | 8 | "퀴즈 17번 답은 1번 B, 2번 A, 3번 C" | `submit_quiz_answers(quiz_id=17, answers=…)` |
| 복합 인자 | 4 | 요약, 출처 2개, 퀴즈 3문항 저장 | `save_daily_lesson`과 중첩 배열 |
| 도구가 필요 없음 | 4 | "데드락 4가지 조건 설명해 줘" | 도구 호출 없음 |
| 다단계 | 4 | "취약한 주제 중 복습할 거 골라서 기록해 줘" | 순서 있는 2회 호출 |

**지표**(시나리오당 5회 반복):
- **도구 선택 정확도** = 맞는 도구를 고른 수 / 도구가 필요한 시도 수
- **인자 형식 정확도** = JSON 스키마 검증을 통과한 수 / 호출 수
- **인자 의미 정확도** = 기대값과 일치한 수 / 호출 수. `quiz_id`, `topic_id`, 답 배열을 비교한다.
- **호출 누락률** = 도구가 필요한데 호출하지 않은 수(텍스트로만 답하거나, 호출 JSON을 본문에 출력함) / 도구가 필요한 시도 수
- **불필요 호출률** = 도구가 필요 없는 시나리오에서 호출한 수 / 해당 시도 수
- 보조 지표: 시도당 지연(p50, p95), 출력 토큰 수

**비교 모델 후보: Qwen3-4B-Instruct-2507** (0단계 결과로 추가)
- 0단계에서 맥 운영 모델로 정한 `qwen3:4b`는 Qwen3-4B-Thinking-2507이다. thinking 전용이라 생각을 끌 수 없다(`think: false`를 보내도 추론이 답 본문으로 나옴). Hermes 도구 질문 한 번의 시간 대부분이 reasoning 생성이었다. 근거는 `docs/results/00-mac-memory-spike.md` §7.5.
- 목적: 같은 크기·같은 컨텍스트(262K)의 non-thinking 모델인 Qwen3-4B-Instruct-2507과 비교한다. thinking 모델과 non-thinking 모델의 **도구 호출 정확도**(위 지표)와 **시간 차이**(시도당 지연, 출력 토큰 수)를 본다.
  - **퀴즈 답장 같은 대화형 응답 시간**도 비교한다. 0단계 Discord 테스트에서 짧은 질문 하나에 생각 토큰 약 2,300개, 생성만 약 107초가 걸렸다(`docs/results/00-mac-memory-spike.md` §9.3).
- 운영 모델을 바꿀지는 이 비교 결과로 판단한다. 64K에서의 메모리는 KV 구조가 같아(36층, KV 헤드 8개) Thinking 버전과 같을 것으로 예상하지만, 로드해서 확인한다.
- Ollama에서 쓸 모델 태그는 확인 필요다.

**고정 조건**
- temperature와 seed를 고정하고, thinking on/off를 명시한다. qwen3는 thinking 여부가 결과에 크게 영향을 줄 수 있어서 둘 다 측정하는 것이 선택 사항이다. #167031도 참고한다.
- 직접 호출 하니스는 `num_ctx` 16K로 돌린다. 64K 하한은 Hermes 쪽 제약이라 하니스에는 적용되지 않는다. 이 차이는 보고서에 명시한다.

**기록 형식**(`bench/results/toolcall/<run_id>.jsonl`):
```json
{"run_id":"2026-12-20T10-00_qwen3-8b_B0","model":"qwen3:8b","variant":"B0","scenario":"S07","rep":3,
 "expected":{"tool":"submit_quiz_answers","args":{"quiz_id":17}},
 "actual":{"tool":"submit_quiz_answers","args":{"quiz_id":"17","answers":"1B 2A 3C"}},
 "tool_ok":true,"schema_ok":true,"semantic_ok":false,"missed":false,"spurious":false,
 "failure_type":"arg_type","latency_ms":4120,"prompt_tokens":1830,"completion_tokens":96}
```

**Hermes 전체 흐름 측정**
- cron 수동 실행 10회 × 모델 2개
- 지표: 끝까지 성공한 비율, 실행당 도구 호출 수, 실패 단계, 전체 소요 시간
- 데이터 출처: MCP 서버 `tool_calls` 감사 로그와 `hermes cron list` 실행 이력

### 5.2 개선 전후 비교

같은 시나리오 세트에서 변형별로 측정한다. 한 번에 변수 하나만 바꾼다.

| 변형 | 변경 내용 | 가설 |
|---|---|---|
| B0 | 기준선: 짧은 도구 설명, 도구 4개 | 기준 |
| V1 | 도구 설명 개선: 언제 쓰는지, 예시 인자, 단위와 형식 명시 | 인자 의미 정확도 상승 |
| V2 | 스키마 강화: `enum`, `pattern`, `minItems`, 정수 타입 명시, `answers`를 문자열 대신 배열로 | 형식 정확도 상승 |
| V3 | 도구 수 4개 → 3개(상태 조회를 합침) | 선택 정확도 상승, 프롬프트 감소 |
| V4 | 시스템 프롬프트에 도구 사용 규칙과 퓨샷 1개 | 누락률 감소 |
| (E2E) V5 | cron `--script`로 후보를 미리 주입해서 도구 호출 1회 제거 | 전체 흐름 성공률 상승 |
| (E2E) V6 | `enabled_toolsets` 최소화 전후의 `hermes prompt-size`와 첫 응답 시간 | 프롬프트 바이트와 TTFT 감소 |

결과는 "B0 대비 지표별 차이(퍼센트포인트)"로 표를 만들고, 반복 5회의 표준편차를 같이 적는다. 요약 예시: "4B 모델의 호출 누락률을 x%에서 y%로 줄였다."

### 5.3 맥 Ollama 응답 시간과 메모리

- **방법**
  - `latency_bench.py`가 Ollama 네이티브 `/api/chat`(시간 필드 제공)과 `/v1`을 호출한다.
  - 프롬프트 길이는 1K, 8K, 32K 토큰의 3단계, 출력은 256토큰으로 고정한다.
  - 콜드(모델 언로드 후)와 웜을 따로 측정하고, 각 10회 반복한다.
  - Hermes 실제 프롬프트 크기(`hermes prompt-size`) 기준으로도 1회 측정한다.
- **지표**
  - TTFT(= load + prompt_eval 시간)
  - prefill 속도(tok/s) = `prompt_eval_count / prompt_eval_duration`
  - 생성 속도(tok/s) = `eval_count / eval_duration`
  - 전체 지연 p50/p95
- **메모리**
  - `sample_mem.sh`가 1초 간격으로 기록한다.
    - `ollama ps`의 SIZE와 GPU 비율
    - Ollama 프로세스 RSS(`ps -o rss`)
    - `vm_stat` 기반 사용 메모리
    - `sysctl vm.swapusage`
    - `memory_pressure` 상태
  - 지표는 모델별 상주 메모리, 피크, 스왑 발생 여부다.
  - KV 캐시 f16과 q8_0을 비교한다(동작하는 조합만).
- **기록 형식**: `bench/results/mac/latency_<run_id>.jsonl`(요청 단위), `mem_<run_id>.csv`(`ts,ollama_rss_mb,used_mb,swap_used_mb,pressure`)

### 5.4 클라우드 GPU: Ollama 서버 운영, Hermes on vLLM, vLLM 튜닝

```mermaid
flowchart LR
  subgraph Mac["맥 (변경 없음)"]
    GW["Hermes gateway\n프로필 cs-study"]
    MCP["study-mcp\n(bench.db 스냅샷)"]
    SX["SearXNG"]
    RTT["measure_rtt.sh\n(세션 시작·끝)"]
  end
  subgraph GPU["클라우드 GPU 1장 (RTX 4090 24GB, 가능하면 아시아 리전)"]
    O["Ollama :11434\n(세션 1)"]
    V["vLLM :8000\n(세션 2)"]
    B["bench/ 스크립트\n(localhost 직접 호출)"]
    L["nvidia_smi_log.sh\n+ markers.csv"]
  end
  GW -- "SSH 터널 → localhost" --> O
  GW -- "SSH 터널 → localhost" --> V
  RTT -. "SSH 터널" .-> O
  RTT -. "SSH 터널" .-> V
  B --> O
  B --> V
  GW --> MCP
  GW --> SX
```

#### 5.4.1 공통 조건: 모델, 두 가지 컨텍스트 설정, 메모리 추정

**하드웨어**: RTX 4090 24GB 1장(L4 24GB는 대안). 둘 중 하나만 써서 변수를 줄인다.

**모델**
- Ollama는 `qwen3:8b`(Q4_K_M), vLLM은 `Qwen3-8B` **AWQ 4bit**를 쓴다.
- 양자화 방식이 서로 달라서 "완전히 같은 가중치"가 아니다. 보고서에 이 한계를 명시한다.
- AWQ 저장소 이름은 **(확인 필요)**.
- vLLM BF16은 아래 메모리 추정상 64K가 들어가지 않는다. 그래서 16K 부하 측정에서만 선택 사항으로 둔다.

**두 가지 컨텍스트 설정**

| 설정 | 쓰는 곳 | 값 |
|---|---|---|
| **64K 설정** | Hermes를 붙이는 모든 실행: Ollama 매트릭스의 64K 행, Hermes cron, prefix caching 마이크로 벤치 | Ollama `OLLAMA_CONTEXT_LENGTH=65536`. vLLM `--max-model-len 65536`(이상)과 YaRN |
| **16K 설정** | `load_bench.py`, `latency_bench.py`, `toolcall_bench.py` | Ollama `OLLAMA_CONTEXT_LENGTH=16384`. vLLM `--max-model-len 16384`, YaRN 없음 |

설정을 둘로 나누는 이유:
1. **Hermes는 64K 미만이면 실행을 거부한다**(§0.1). 그래서 Hermes를 붙이는 실행은 두 엔진 모두 65536 이상이어야 한다.
   - Hermes 하한은 64,000이지만 엔진 설정은 2의 거듭제곱인 65536으로 통일한다.
2. 부하 측정은 입력 약 1K, 출력 256토큰이라 64K가 필요 없다.
3. Ollama는 `num_ctx × NUM_PARALLEL`만큼 KV 캐시를 미리 잡는 것으로 알려져 있다 **(확인 필요)**.
   - 64K로 부하를 걸면 Ollama는 슬롯 1~2개밖에 못 만든다. 그러면 비교 결과가 엔진의 처리 능력이 아니라 Ollama의 메모리 선점 방식만 보여 주게 된다.
   - vLLM은 PagedAttention이라 `--max-model-len`이 상한일 뿐이고 미리 잡지 않는다.
4. 정적 YaRN은 짧은 입력의 품질과 성능에 영향을 줄 수 있다고 Qwen 모델 카드에 적혀 있다 **(확인 필요)**. 부하 측정에서는 이 변수를 뺀다.
5. 맥 측정(§5.3)도 32K 이하 프롬프트를 썼다. 16K 설정이 맥 결과와 비교하기 쉽다.

**YaRN 설정 (확인 필요)**
- Qwen3-8B는 모델 카드 기준 기본 컨텍스트가 32,768이고, YaRN을 쓰면 131,072까지 늘어난다.
  - `config.json`의 `max_position_embeddings`는 40,960으로 알려져 있다. Hermes 코드 주석 #100437의 "metadata says 40K"와 일치한다.
  - 어느 쪽이든 65536을 쓰려면 YaRN이 필요하다.
- vLLM: 다음 두 형태 중 쓰는 버전에서 동작하는 쪽을 쓴다 **(확인 필요)**.
  ```
  # 형태 A
  --rope-scaling '{"rope_type":"yarn","factor":2.0,"original_max_position_embeddings":32768}' --max-model-len 65536
  # 형태 B
  --hf-overrides '{"rope_scaling":{"rope_type":"yarn","factor":2.0,"original_max_position_embeddings":32768}}' --max-model-len 65536
  ```
  - factor는 65536 / 32768 = 2.0이다.
  - YaRN 없이 `--max-model-len`만 올리면 vLLM이 기동을 거부할 수 있다. 이것을 우회하는 환경변수(`VLLM_ALLOW_LONG_MAX_MODEL_LEN`)는 품질 보장이 없으므로 쓰지 않는다.
- Ollama: `num_ctx`만 올렸을 때 YaRN이 적용되는지, Modelfile로 rope 설정을 줄 수 있는지 **(확인 필요)**.
  - 적용되지 않으면 맥과 같은 방식(`num_ctx`만 65536)으로 운영하고, 보고서에 "Ollama 64K는 YaRN 미적용일 수 있음"을 적는다.

**24GB GPU 메모리 추정** (계산값이며 세션에서 실측해 비교한다)
- Qwen3-8B 구조: 36층, KV 헤드 8개, head_dim 128
- **KV 캐시(토큰당)** = 2(K, V) × 36 × 8 × 128 × 2바이트(bf16) = 147,456바이트 ≈ **144 KiB**

| 항목 | 16K (16,384토큰) | 64K (65,536토큰) |
|---|---|---|
| KV bf16/f16 (시퀀스 1개) | 2.25 GiB | **9.0 GiB** |
| KV fp8/q8_0 (시퀀스 1개) | 1.1 GiB | 4.5 GiB |

- **AWQ 가중치는 약 6 GiB**로 추정한다.
  - 4bit 선형층이 약 3.6 GiB다.
  - fp16으로 남는 임베딩과 lm_head는 151,936 × 4,096 × 2바이트 × 2개 ≈ 2.3 GiB다.
  - 실제 체크포인트 크기로 다시 확인한다.
- **vLLM 64K, `--gpu-memory-utilization 0.90`**
  - 사용 가능 메모리는 약 24 GiB × 0.90 ≈ 21.6 GiB다.
  - 여기서 가중치 약 6 GiB와 런타임 오버헤드(CUDA 컨텍스트, 활성값, CUDA 그래프) 약 2 GiB(추정)를 빼면, **KV 풀은 약 13.5 GiB(약 94K 토큰)**다.
  - 64K 시퀀스 1개(9 GiB)는 들어간다. Hermes 실제 요청이 10~20K 토큰이면 동시에 4~9개까지 들어간다.
  - 부족하면 `--kv-cache-dtype fp8`로 KV 크기를 절반으로 줄인다.
- **vLLM BF16**: 가중치만 약 15.3 GiB라 KV 풀이 약 4 GiB다. 64K는 불가능하고 16K에서도 시퀀스 1~2개만 들어간다.
- **Ollama Q4_K_M**: 가중치 약 4.9 GiB

| KV 타입 | 64K, PARALLEL=1 | 64K, PARALLEL=2 | 64K, PARALLEL=4 | 16K, PARALLEL=4 | 16K, PARALLEL=8 |
|---|---|---|---|---|---|
| f16 | 약 14 GiB | 약 23 GiB (한계) | 불가 | 약 14 GiB | 약 23 GiB (한계) |
| q8_0 | 약 9.5 GiB | 약 14 GiB | 약 23 GiB (한계) | 약 9.5 GiB | 약 14 GiB |

  - KV가 `num_ctx × PARALLEL`로 미리 잡힌다는 가정이다 **(확인 필요)**.
  - "한계"인 설정은 일부 층이 CPU로 내려갈 수 있다. `ollama ps`의 PROCESSOR 열로 확인한다.

#### 5.4.2 NVIDIA GPU에서 Ollama 서버 운영 기록

**운영 방식**
- `ollama serve`를 환경변수 파일로 기동하고 로그를 파일로 남긴다.
- 헬스체크는 `curl /api/tags`로 한다.
- 컨테이너형 인스턴스에서 Docker를 쓸 수 있으면 `compose.gpu.yaml`의 `ollama` 서비스로 띄운다. 쓸 수 없으면 프로세스로 띄우고 그 사실을 적는다.

**설정 매트릭스**(`ollama_matrix.sh`, 설정마다 재기동)
- `OLLAMA_KV_CACHE_TYPE`: f16, q8_0. q8_0은 `OLLAMA_FLASH_ATTENTION=1`과 함께 쓴다.
- `OLLAMA_CONTEXT_LENGTH`: 16384, 65536
- `OLLAMA_NUM_PARALLEL`: 1, 2, 4, 8
  - §5.4.1 추정에서 명백히 안 들어가는 조합은 빼서 약 10개 설정으로 줄인다.
  - 경계에 걸친 조합 하나는 일부러 넣어서 어떻게 실패하는지 기록한다.
- 설정마다 기록하는 것:
  - `ollama ps`(SIZE, PROCESSOR, CONTEXT), `nvidia-smi` 스냅샷(memory.used)
  - 모델 로드 시간, 짧은 확인 요청 성공 여부
  - **64K 행만 Hermes 스모크 테스트**(`hermes chat -q`로 도구 1회 호출) 결과: ok / stall / error
  - f16과 q8_0 비교로 **#140179(q8_0에서 Hermes 멈춤)가 Linux와 NVIDIA에서도 재현되는지** 확인한다. 맥 결과와 함께 6단계 기여 자료로 쓴다.
- `OLLAMA_KEEP_ALIVE`: 0과 24h를 비교한다.
  - 콜드 로드 시간, 첫 요청 TTFT, 유휴 시간이 지난 뒤 GPU 메모리가 해제되는지(`nvidia-smi`)를 본다.
  - "상시 운영 시 메모리 점유와 첫 응답 지연의 트레이드오프"로 정리한다.
- **운영 설정 선정**: 매트릭스 결과로 두 가지를 고른다.
  - Hermes cron용 64K 설정: GPU에 전부 올라가고 Hermes 스모크 테스트를 통과하는 설정
  - 부하 측정용 16K 설정: f16으로 GPU에 전부 올라가는 가장 큰 `NUM_PARALLEL`

**맥과 같은 조건의 응답 시간**
- `latency_bench.py`를 §5.3과 같은 프롬프트 세트(1K, 8K, 32K / 출력 256 / 콜드와 웜 / 10회)로 실행한다.
- `host` 필드만 다르게 둔다.

**맥과 비교할 수 있게 맞춘 공통 요약 형식** `bench/results/ollama_config_summary.csv`
- 맥 행은 0단계 스파이크와 §5.3 결과를 `summarize.py`로 변환해서 채운다.
- GPU 행은 매트릭스와 latency 결과로 채운다.
```
host,model,kv_type,ctx,num_parallel,flash_attn,keep_alive,
ollama_ps_size_mib,processor,device_mem_used_mib,device_mem_total_mib,power_w_avg,
load_s,ttft_ms_p50,prefill_tok_s,gen_tok_s,hermes_smoke,notes
```
- 모델 상주 크기는 두 환경 모두 `ollama ps`의 SIZE로 비교한다.
- `device_mem_used_mib`의 출처:
  - GPU는 `nvidia-smi`의 memory.used를 쓴다.
  - 맥은 통합 메모리라서 모델 로드 전후 사용 메모리 차이를 쓴다. 출처가 다르다는 점을 notes에 적는다.
- `power_w_avg`는 GPU만 채운다. 맥은 sudo가 필요한 `powermetrics`를 쓰지 않으므로 비워 둔다.

#### 5.4.3 Hermes 전체 흐름: 맥 Ollama vs GPU Ollama vs GPU vLLM

**방법**
- 바꾸는 것은 Hermes 프로필 `cs-study`의 `model` 블록(`base_url`, 모델 이름) 하나뿐이다. 바꾼 뒤 gateway를 재시작한다.
- cron 작업은 고정하지 않은 상태로 두어서 메인 모델을 따라가게 한다(§0.3).
- 순서: GPU Ollama(세션 1) → GPU vLLM(세션 2)
- 매번 `bench.db`를 복원해서 같은 학습 상태에서 시작한다.
- `hermes cron run <id>`로 **각 10회** 수동 실행한다.
- 결과는 실제 운영 채널과 섞이지 않게 테스트용 Discord 채널로 보낸다.
- 맥 Ollama 행은 3단계의 cron 10회 결과 중 `qwen3:8b` 결과를 쓴다.
  - 맥에서 8B가 Hermes로 돌지 못했다면(R1) 맥 행은 비우고 이유를 적는다.

**vLLM 서버 설정(64K)**
- `--max-model-len 65536`과 YaRN(§5.4.1)
- `--gpu-memory-utilization 0.90`
- `--enable-auto-tool-choice --tool-call-parser <Qwen3용 파서>` **(확인 필요)**. Hermes 문서는 `hermes` 파서를 Qwen 2.5용으로 적어 두었다.
- `--served-model-name qwen3-8b`
- thinking 설정은 맥 3단계 설정과 맞춘다.
  - `--reasoning-parser qwen3`를 켰을 때 `content`가 비면, 파서를 끄거나 `enable_thinking: false`를 쓴다. Hermes `integrations/providers.md`에 적힌 대응이다.

**지표**(세 가지 실행 각각)

| 지표 | 정의 | 출처 |
|---|---|---|
| 끝까지 성공한 비율 | 퀴즈가 포함된 메시지가 전달되고 `save_daily_lesson`이 성공한 실행 / 10 | `hermes cron list` 실행 이력, MCP 감사 로그 |
| 실행당 소요 시간 | cron 시작부터 전달까지(p50, p95) | 실행 이력 시각 |
| 실행당 도구 호출 수 | MCP 호출 수와 웹 도구 호출 수 | MCP `tool_calls`, Hermes 실행 기록 **(웹 도구 호출 수를 얻는 방법은 확인 필요)** |
| 실패 단계 | 주제 선택, 검색, 추출, 저장, 전달 중 어디서 실패했는지 | 실행 기록과 감사 로그 |

- 웹 검색과 추출은 세 실행 모두 맥에서 나가므로 터널 지연과는 무관하다. 다만 외부 사이트 응답 시간이 매번 달라서 소요 시간에 섞인다.

**RTT 측정** (`measure_rtt.sh`, 맥에서 실행)
- 측정 시점: 세션 시작(터널 연결 직후)과 세션 끝
- 측정 방법: 맥에서 **터널을 거쳐** 가벼운 HTTP 요청을 30회 보낸다.
  - Ollama는 `/api/version`, vLLM은 `/health`
  - `curl -w '%{time_starttransfer}'`로 첫 바이트까지의 시간을 잰다.
  - Hermes와 같은 경로(SSH 터널, HTTP)를 재는 것이다. 클라우드 인스턴스는 ICMP ping이 막힌 경우가 많아서 HTTP로 잰다.
- 기록: `run_meta.json`의 `network` 항목
  ```json
  "network": {"region": "<리전>", "method": "http-via-ssh-tunnel", "endpoint": "/api/version",
              "start": {"samples": 30, "rtt_ms_p50": 0, "rtt_ms_p95": 0, "measured_at": "..."},
              "end":   {"samples": 30, "rtt_ms_p50": 0, "rtt_ms_p95": 0, "measured_at": "..."}}
  ```
- 세션 시작 값과 끝 값의 p50이 50% 이상 차이 나면 세션 중 네트워크가 불안정했던 것으로 보고 보고서에 적는다.

**소요 시간 비교표에 RTT 영향을 표시하는 방법**
- 실행당 LLM 요청 수를 엔진 서버 로그에서 센다. Hermes는 도구 호출 라운드마다 LLM을 다시 부른다.
  - Ollama는 요청 로그 줄 수, vLLM은 `/metrics`의 완료 요청 카운터 증가분을 쓴다 **(확인 필요)**.
  - 맥 행은 같은 방법으로 세되, RTT는 0으로 둔다.
- **추정 네트워크 오버헤드 = 실행당 LLM 요청 수 × RTT p50**
  - 요청 하나에 왕복 1회가 든다고 가정한다. 스트리밍 응답 토큰은 이어서 흘러오므로 토큰마다 RTT를 더하지 않는다.
  - RTT p50은 세션 시작 값과 끝 값의 평균을 쓴다.
- 비교표에는 원본 값과 보정 값을 둘 다 적는다.

| 실행 | 성공 비율 | 소요 시간 p50(원본) | LLM 요청 수/실행 | RTT p50 | 추정 오버헤드 | 소요 시간 p50(보정) | RTT 영향 |
|---|---|---|---|---|---|---|---|
| 맥 Ollama | | | | 0 | 0 | = 원본 | 없음 |
| GPU Ollama | | | | | | | |
| GPU vLLM | | | | | | | |

- "RTT 영향" 열:
  - 추정 오버헤드가 원본 소요 시간의 **5% 미만이면 "작음"**, 5% 이상이면 **"큼 †"**으로 표시한다.
  - †가 붙은 행은 엔진 비교를 보정 값으로 하고, 원본 값은 참고로만 쓴다.
- 이 보정은 근사다. 엔진 자체 속도는 GPU 안에서 직접 잰 `latency_bench.py`와 `load_bench.py` 결과로 판단한다는 점을 보고서에 명시한다.

#### 5.4.4 vLLM prefix caching on/off (Hermes 실제 프롬프트)

**발견과 가설**
- 발견 1(§0.1): Hermes는 **요청마다 시스템 프롬프트와 전체 도구 스키마를 보낸다.** 로컬 모델에서 첫 응답이 느린 주원인이 이 prefill이다.
- 발견 2(§0.4): Hermes 메모리 문서는 시스템 프롬프트의 메모리 블록을 세션 중에 고정하는 이유를 "LLM의 prefix 캐시를 보존하기 위해서"라고 설명한다.
- cron 1회 실행 안에서 LLM은 도구 호출 라운드마다 다시 호출된다. 각 요청은 `[시스템 프롬프트 + 도구 스키마] + 늘어나는 대화`의 형태다. 그래서 2번째 요청부터는 앞부분이 거의 전부 앞 요청과 같다.
- **H1**: prefix caching을 켜면 **2번째 이후(웜) 요청의 TTFT가 캐시된 앞부분 비율만큼 줄어든다.** 첫 요청(콜드)은 차이가 없다.
- **H2**: 그 결과 Hermes cron 1회의 소요 시간이 "절약된 prefill 시간의 합"만큼 줄어든다. 도구 스키마가 클수록(§5.2 V6 이전 상태) 효과가 크다.
  - 캐시는 큰 스키마의 반복 비용은 줄이지만, 첫 요청 비용과 컨텍스트 점유는 줄이지 못한다. 그래서 툴셋 최소화(V6)와는 서로 보완 관계다.
- **H3**: 동시 사용자가 늘어나도 같은 시스템 프롬프트와 도구 스키마를 공유한다. 그래서 사용자 사이에서도 캐시가 재사용되어 동시성이 높을수록 이득이 커진다.
- 반증 조건: Hermes가 시스템 프롬프트 앞쪽에 매번 바뀌는 값(시각 등)을 넣으면 캐시가 거의 맞지 않는다. 캐시 적중률로 확인한다 **(확인 필요)**.

**방법**(`prefix_cache_bench.py`, 64K 설정)
- 프롬프트 앞부분: Hermes 실제 요청 본문(시스템 프롬프트 + 도구 스키마)
  - 얻는 방법은 **(확인 필요)**: 트래젝터리 저장 또는 vLLM 요청 로그
  - 얻지 못하면 `hermes prompt-size` 결과와 토큰 수를 맞춘 합성 프롬프트를 쓰고 보고서에 명시한다.
- 뒷부분: 짧은 사용자 메시지 20종
- 순서: 콜드 1회 → 웜 20회(동시성 1) → 동시성 4 × 5회
- prefix caching을 켠 상태와 끈 상태를 각각 측정한다. 재기동해서 바꾼다. 옵션 이름과 기본값은 **(확인 필요)**.
- 지표:
  - 콜드와 웜 TTFT p50/p95
  - prefill 처리 속도(tok/s)
  - **prefix 캐시 적중률**: vLLM `/metrics` 스냅샷. 지표 이름은 **(확인 필요)**.
  - 응답 `usage`의 캐시 토큰 수(제공되는 경우)
- E2E 확인: §5.4.3의 vLLM cron 10회(켠 상태)를 기준으로 쓴다. (선택) 끈 상태로 5회를 더 돌려 실행당 소요 시간을 비교한다.
- 참고 측정(시간이 남으면): 같은 프롬프트로 Ollama의 웜 TTFT를 `NUM_PARALLEL` 1과 4에서 잰다. Ollama의 슬롯 단위 프롬프트 캐시가 동시 사용자에서도 맞는지 본다 **(확인 필요)**.

#### 5.4.5 동시 요청 부하: Ollama vs vLLM (16K 설정)

- **부하 매트릭스**
  - 동시 요청 수 1, 2, 4, 8, 16, 32
  - 입력 약 1K / 출력 256 토큰, 고정 프롬프트 풀
  - 동시성마다 요청 64개, 워밍업 8개
- **서버 설정**
  - Ollama: §5.4.2에서 고른 16K 설정(f16, GPU에 전부 올라가는 가장 큰 `NUM_PARALLEL`)
  - vLLM: `--max-model-len 16384`, YaRN 없음, `--gpu-memory-utilization 0.90`, prefix caching은 기본값
  - 부하 프롬프트 풀은 앞부분이 서로 겹치지 않게 만든다. prefix caching의 영향을 이 측정에서 빼기 위해서다.
- **클라이언트**: 두 엔진 모두 같은 `load_bench.py`(asyncio, OpenAI 호환 스트리밍)를 쓴다. vLLM 내장 벤치마크 도구는 교차 검증용으로 선택 사항이다.
- **실행 위치**: `load_bench.py`는 **GPU 인스턴스 안에서 `http://localhost:<port>`로 직접 실행한다.** 터널을 거치지 않으므로 TTFT와 지연에 네트워크가 섞이지 않는다. 결과 파일의 `client_host` 필드로 실행 위치를 남긴다.
- **지표**: TTFT p50/p95, 토큰 간 지연(ITL) p50, 요청당 전체 지연 p50/p95, 전체 출력 처리량(tok/s), 요청 처리량(req/s), 오류율, 동시성별 GPU 메모리와 사용률
- **추가 측정(가능하면)**: §5.1의 도구 호출 하니스를 vLLM 엔드포인트에서 1회 돌려 엔진별 도구 호출 파싱 차이를 본다.

#### 5.4.6 (선택) vLLM 튜닝 트레이드오프 (16K 설정)

- `--max-num-seqs`: 16, 64, 256
- `--gpu-memory-utilization`: 0.80, 0.90, 0.95
- 동시성 16과 32에서 측정한다.
- 지표:
  - 출력 처리량(tok/s)과 TTFT p95
  - 시작 로그의 KV 캐시 용량(토큰 수)
  - 선점(preemption) 횟수(`/metrics`, 지표 이름 **확인 필요**)
- 결과는 "처리량을 올리면 지연이 어떻게 변하는가"를 그래프 하나로 정리한다.

#### 5.4.7 기록 형식

`bench/results/gpu/` 아래에 둔다.

| 파일 | 단위 | 필드 |
|---|---|---|
| `ollama_matrix_<run_id>.jsonl` | 설정 1개 | `host, engine, model, kv_type, ctx, num_parallel, flash_attn, keep_alive, ollama_ps_size_mib, processor, gpu_mem_used_mib, load_s, probe_ok, hermes_smoke, notes` |
| `latency_<host>_<run_id>.jsonl` | 요청 1개 | §5.3과 같은 필드에 `host` 추가 |
| `e2e_<host>_<engine>_<run_id>.jsonl` | cron 실행 1회 | `host, engine, model, ctx, prefix_caching, run_no, ok, failed_stage, duration_s, mcp_calls, web_calls, llm_requests, rtt_ms_p50, est_net_overhead_s, duration_corrected_s` |
| `prefix_<on\|off>_<run_id>.jsonl` | 요청 1개 | `prefix_caching, phase(cold\|warm), concurrency, prompt_tokens, cached_tokens, ttft_ms, e2e_ms` |
| `metrics_<engine>_<phase>_<run_id>.txt` | 구간 끝 | vLLM `/metrics` 원문 스냅샷 |
| `load_<engine>_<run_id>.jsonl` | 요청 1개 | `engine, ctx, client_host, concurrency, req_id, ttft_ms, itl_ms_p50, e2e_ms, out_tokens, ok` |
| `rtt_<session>_<start\|end>_<run_id>.jsonl` | 요청 1개 | `ts, endpoint, rtt_ms`(요약은 `run_meta.json`의 `network`) |
| `gpu_<session>_<run_id>.csv` | 1초 | `nvidia-smi` 출력(아래) |
| `markers_<session>_<run_id>.csv` | 구간 | `ts, phase, event(start\|end), config` |
| `run_meta.json` | 세션 | GPU 모델, 드라이버, CUDA, Ollama/vLLM 버전과 실행 옵션, 리전, `network`(RTT 시작·끝 p50/p95), 시간당 단가, 실제 비용, Hermes 커밋 |

**GPU 기록** `nvidia_smi_log.sh`: 세션 시작부터 끝까지 백그라운드로 돌린다.
```
nvidia-smi --query-gpu=timestamp,utilization.gpu,utilization.memory,memory.used,memory.total,power.draw,temperature.gpu,clocks.sm --format=csv -lms 1000 > gpu_<session>_<run_id>.csv
```
- `markers.csv`의 구간 시각으로 잘라서 설정별, 동시성별로 GPU 메모리 피크와 평균, 사용률, 평균 전력을 낸다.

#### 5.4.8 보고서 구성 `docs/results/05-ollama-vs-vllm.md`

1. **환경과 조건**
   - GPU, 버전, 비용, 두 가지 컨텍스트 설정과 이유, 양자화 차이(Q4_K_M과 AWQ)라는 한계
2. **NVIDIA GPU에서 Ollama로 운영**
   - 설정 매트릭스(GPU 메모리, PROCESSOR, Hermes 동작 여부)
   - KEEP_ALIVE 트레이드오프
   - 맥과 같은 설정 비교(`ollama_config_summary.csv`)
   - GPU Ollama에서 Hermes cron 10회 결과
   - #140179 재현 여부
3. **동시 사용자 증가 가정**
   - 같은 에이전트를 여러 사람이 쓰거나 cron이 겹치는 상황을 가정한다.
   - Ollama의 동시성별 TTFT와 처리량, 그리고 `NUM_PARALLEL`과 메모리 선점 때문에 어디서 포화되는지
4. **vLLM과 비교**
   - 같은 부하에서의 vLLM 결과
   - Hermes 엔드포인트를 vLLM으로 바꿨을 때 cron 10회 결과
   - 맥 Ollama, GPU Ollama, GPU vLLM 3자 비교표
   - 도구 호출 파서 설정 같은 운영상의 차이
5. **튜닝**
   - prefix caching on/off(H1~H3 검증, 캐시 적중률)
   - (선택) `--max-num-seqs`, `--gpu-memory-utilization` 트레이드오프
6. **판단: 언제 vLLM으로 바꾸는가**
   - 지연 목표를 먼저 정한다. 예: 대화형은 TTFT p95 ≤ 1초, 256토큰 응답 전체 p95 ≤ 10초. cron 같은 배치형은 처리량 기준.
   - 엔진별로 "목표를 지키는 최대 동시 요청 수"를 표로 낸다.
   - 동시 사용자 1명당 GPU 메모리, 기동과 설정의 복잡도(모델 형식, 파서, YaRN)도 함께 적는다.
   - 결론은 "동시 요청 N 이하이고 지연 목표 X면 Ollama 유지, 그 이상이면 vLLM" 형태의 기준표로 낸다. 측정에서 빠진 항목은 한계로 적는다.

---

## 6. 리스크와 대응

| # | 리스크 | 영향 | 대응 |
|---|---|---|---|
| R1 | **16GB에서 64K 컨텍스트 부족.** Hermes는 64K 미만을 거부한다. 추정치(0단계에서 실측 필요): qwen3:8b는 KV f16 64K에서 약 9GB + 가중치 약 5GB라 사실상 불가능하다. **qwen3:4b도 KV 구조가 8B와 같아서 4B로 바꿔도 줄어드는 건 가중치 약 2.5GB뿐이다** | 에이전트 실행 불가 또는 스왑 | 대안 순서: ① 8B + `OLLAMA_KV_CACHE_TYPE=q8_0`(약 10GB) → ② q8_0에서 #140179가 재현되면 KV 캐시가 작은 4B급 모델로 운영(0단계에서 `config.json`으로 계산해 선정) → ③ 그래도 안 되면 운영 시간대에 다른 앱 종료. 8B는 직접 호출 벤치마크(16K)에 계속 쓴다. 재현 기록은 6단계 기여 소재로 쓴다 |
| R2 | qwen3:8b 기본 컨텍스트(모델 카드 32K, config 40,960)를 64K로 늘렸을 때의 품질 | 긴 입력에서 품질 저하 | 실제 프롬프트는 20K 미만으로 유지한다(`web_extract` 한도, 도구 최소화). 64K는 하한을 통과하기 위한 설정으로 취급한다. 품질 영향은 **(확인 필요)** |
| R3 | 작은 모델의 도구 호출 불안정(누락, 서술만 함, #66452) | 매일 전송 실패 | D4(서버로 로직 이동), 3단계 개선 변형, 실패해도 메시지는 보내는 동작, 감사 로그로 원인 추적 |
| R4 | 웹 추출의 키 없는 경로가 막히거나 품질이 들쭉날쭉함 | 자료 수집 실패 | SearXNG 검색은 안정적이다. 추출이 실패하면 검색 스니펫과 모델 지식으로 요약하고 "출처 제한"을 표시한다. 문제가 반복되면 Firecrawl 무료 키(월 500)로 바꾸고 ADR에 기록한다. 하루 호출은 검색 2회, 추출 3회로 제한한다 |
| R5 | 맥이 잠자기나 종료 상태라 cron이 실행되지 않음 | 하루 누락 | gateway를 launchd로 등록하고 전원 설정을 조정한다. Hermes에는 놓친 실행을 따라잡는 기능이 있다(`cron.catch_up_missed`). 누락은 운영 기록에 남긴다 |
| R6 | 클라우드 비용 초과 | 예산 위반 | 시간 상한(세션 1 180분 + 세션 2 195분), 누적 $8이면 5단계의 빼는 순서 적용, 런북으로 미리 연습, 종료 직후 스토리지까지 삭제. 예산 $10 |
| R10 | **GPU에서 64K 설정 실패**: vLLM이 `--max-model-len 65536`을 거부하거나 KV 풀이 부족함. Ollama가 일부 층을 CPU로 내림 | Hermes on vLLM 운영 불가 | 기동 전에 §5.4.1 추정으로 확인한다. 대안 순서: ① YaRN 설정 확인 → ② `--kv-cache-dtype fp8` → ③ `--gpu-memory-utilization 0.95` → ④ 그래도 안 되면 vLLM은 16K 부하와 prefix 측정만 하고, Hermes 흐름은 GPU Ollama만 기록하고 원인을 보고서에 적음. Ollama는 `ollama ps`의 PROCESSOR가 100% GPU인 설정만 운영 설정으로 고름 |
| R11 | **YaRN 설정 문제**: vLLM 버전마다 옵션 형태가 다름. Ollama는 적용 여부가 불확실함. 짧은 입력의 품질과 성능이 바뀔 수 있음 | 기동 실패, 비교 왜곡 | 런북에 vLLM 버전을 고정하고, 명령어를 두 형태(`--rope-scaling` / `--hf-overrides`)로 준비한다. 기동 후 `/v1/models`의 최대 길이와 약 40K 토큰 요청으로 확인한다. 부하 측정은 YaRN 없는 16K 설정이라 영향이 없다. Ollama에 적용되지 않으면 그 사실을 보고서에 적는다 |
| R12 | **GPU 세션 시간 초과**: 모델 다운로드 지연, 재기동 반복, cron 실행이 예상보다 길어짐 | 비용 초과, 측정 누락 | 런북 구간마다 상한을 두고 넘으면 다음 구간으로 넘어간다. 스크립트는 모두 맥에서 미리 실행해 본다. 구간이 끝날 때마다 결과를 rsync해서 중간에 종료해도 데이터를 잃지 않게 한다. 빼는 순서는 5단계에 적어 둠 |
| R13 | 컨테이너형 GPU 인스턴스에서 Docker를 못 씀 | `compose.gpu.yaml` 사용 불가 | Ollama와 vLLM을 프로세스로 띄우는 스크립트를 기본으로 하고, compose는 Docker가 되는 환경용으로 둔다. 인스턴스를 고를 때 확인한다 |
| R14 | **SSH 터널 지연과 끊김.** 지연: 리전이 멀면 Hermes의 LLM 요청마다 RTT가 더해져 GPU 행의 소요 시간이 부풀려진다. 끊김: 실행 도중 끊기면 cron이 실패한다 | 3자 비교 왜곡, cron 실패 | 지연: 가능하면 아시아 리전을 고르고, 세션 시작과 끝에 RTT를 측정해 `run_meta.json`에 기록한다. 비교표에 "LLM 요청 수 × RTT" 추정 오버헤드와 보정 값을 같이 적고, 5% 이상이면 † 표시를 한다(§5.4.3). 벤치마크 스크립트는 모두 GPU 인스턴스 안에서 실행해 터널 영향을 뺀다. 끊김: `ServerAliveInterval`을 설정하거나 autossh를 쓴다. 끊김으로 실패한 실행은 `failed_stage=network`로 따로 집계하고, 엔진 비교용 성공 비율은 네트워크 실패를 뺀 10회가 되도록 다시 실행해서 채운다 |
| R7 | 비밀값 유출(봇 토큰 등) | 보안 사고 | `.env`만 쓰고 `.gitignore`에 넣는다. `.env.example`에는 키 이름만 둔다(CI가 값이 든 키를 찾으면 실패). 봇 토큰 등 Hermes 비밀값은 저장소가 아니라 프로필 `.env`(`~/.hermes/profiles/cs-study/.env`)에 둔다. 커밋 전 비밀값 스캔(gitleaks pre-commit 등)도 검토한다 |
| R8 | Hermes 업데이트로 설정 키나 동작이 바뀜 | 재현성 저하 | 기준 커밋과 버전을 `run_meta.json`과 README에 고정한다. 업데이트 전후로 스모크 테스트를 돌린다 |
| R9 | 범위가 커짐 | 일정 지연 | 도구 4개, 주제 60개 이하, Open WebUI 연동은 선택 사항. 각 단계의 완료 기준을 넘는 작업은 이슈로만 남긴다 |
| R15 | **플랫폼별 툴셋 노출**: Hermes 툴셋은 플랫폼마다 따로 설정된다. CLI에서 줄인 설정은 Discord에 적용되지 않아, Discord에는 기본 툴셋 18개(`terminal`, `computer_use`, `code_execution` 등)가 켜져 있었다(0단계에서 발견) | 채팅으로 터미널·화면 제어 도구 실행(허용된 사용자의 계정 탈취나 프롬프트 주입 시), 입력이 약 15K 토큰으로 커져 응답 지연 | Discord는 `web`만 켠다. **MCP 서버 이름이 없는 목록에는 등록된 MCP 서버가 모두 붙으므로 `platform_toolsets.discord: [web, no_mcp]`로 막는다**(1단계에서 확인). 2단계에서 study를 열 때 `[web, mcp-study]`로 바꾼다. 새 플랫폼이나 cron을 붙일 때마다 `tools list --platform <이름>`과 `prompt-size --platform <이름>`으로 확인한다. Hermes 업데이트 후에도 다시 확인한다(R8). `docs/troubleshooting.md` 6번 |
| R16 | **CI가 조용히 안 도는 상태**: 워크플로 파일이 문법상 무효면 job이 하나도 실행되지 않는다. 필수 검사가 없으면 PR 화면에 실패로 드러나지 않는다(0단계에서 발견) | 검사가 있다고 믿고 잘못된 변경을 병합 | `main` 브랜치 보호에 lint/test/docker 세 job을 필수 검사로 건다(적용함). push 전 `actionlint`와 `scripts/ci_local.sh`로 확인한다(`docs/ci-local.md`). `docs/troubleshooting.md` 7번 |

---

## 7. README 목차 초안

1. 한 줄 소개와 데모(Discord 스크린샷 또는 GIF)
2. 프로젝트 목표: 로컬 LLM 인프라 구축, 연동, 측정, 운영
3. **측정 결과 요약**: 핵심 수치 표, 상세 보고서 링크. 후보는 다음과 같다.
   - 도구 호출: 4B와 8B의 호출 누락률, 기준선(B0)에서 가장 좋은 변형으로 바꿨을 때의 변화(3단계)
   - Hermes 전체 흐름: 맥 Ollama, GPU Ollama, GPU vLLM의 끝까지 성공 비율과 실행당 소요 시간 p50
   - GPU Ollama 운영: 64K에서 KV f16과 q8_0의 GPU 메모리, GPU에 전부 올라가는 최대 `NUM_PARALLEL`, #140179 재현 여부
   - 맥과 GPU의 같은 설정 비교: TTFT, 생성 속도(tok/s)
   - prefix caching: Hermes 프롬프트 기준 웜 TTFT p50 변화(켬과 끔), 캐시 적중률
   - 동시 요청: TTFT p95 목표를 지키는 최대 동시 요청 수(Ollama N, vLLM M), 동시성 16에서 출력 처리량 비율
   - 총 GPU 사용 시간과 비용
4. 아키텍처: Mermaid 다이어그램, 구성요소 표, 메모리 예산
5. 빠른 시작
   - 준비물(macOS, Ollama, Docker Desktop, Hermes, Discord 봇)
   - `docker compose up -d`
   - Hermes 프로필 설치
   - cron 등록
6. MCP 서버(`study-mcp`): 도구 명세, 다른 클라이언트에서 붙이기
7. 커리큘럼 데이터 구조와 확장 방법
8. 벤치마크 재현 방법(맥, 클라우드 GPU 런북)
9. 설계 결정(ADR 목록)
10. 트러블슈팅 기록(증상 → 원인 → 해결 → 수치)
11. 오픈소스 기여 내역
12. 한계와 다음 단계
13. 라이선스(MIT), 사용한 오픈소스(Hermes Agent 등)

---

## 8. Git 운영 규칙

### 브랜치 전략
- `main`은 항상 동작하는 상태로 유지한다. 브랜치 보호를 켜서 직접 push를 막고 CI 통과를 필수로 한다.
- 작업 브랜치 이름은 `feat/…`, `fix/…`, `docs/…`, `bench/…`, `infra/…`, `refactor/…`로 한다. Hermes CONTRIBUTING 규칙에 `bench/`, `infra/`를 더했다.
- 혼자 작업해도 **PR로 병합**한다(squash merge). PR 본문에는 무엇을, 왜, 어떻게 테스트했는지 쓴다. 이렇게 하면 PR 이력이 그대로 작업 로그가 된다.
- 단계가 끝날 때마다 annotated 태그(`v0.0`…`v1.0`)를 단다. 태그 메시지에 그 단계의 요약을 적는다.
- GitHub Release는 `v0.1`부터 만든다. `v0.0`은 태그만 있다(2026-12-15, 환경 구성 단계라 배포할 결과물이 없음).

### 커밋 메시지 규칙 (Conventional Commits)
```
<type>(<scope>): <설명>

type: feat | fix | docs | test | refactor | perf | chore | ci | bench
scope: mcp | hermes | curriculum | bench | infra | docs
예) feat(mcp): add submit_quiz_answers with server-side grading
    bench(toolcall): add V2 strict-schema variant results for qwen3:4b
```
본문에는 측정 수치나 관련 이슈 번호를 적는다.

### `.gitignore`
```
# 비밀값
.env
.env.*
!.env.example
*.pem
*.key
# 실제 설정 (example만 커밋). 주석은 패턴과 같은 줄에 쓰면 안 된다
hermes/config.yaml

# 데이터베이스
*.db
*.sqlite
*.sqlite3
*.db-journal
*.db-wal
*.db-shm
data/

# 모델과 대용량 파일
*.gguf
*.safetensors
*.bin
models/
Modelfile.local

# 측정 원본 중 큰 것 (요약 결과는 커밋)
bench/results/**/raw/
*.log

# Python / 도구
__pycache__/
*.pyc
.venv/
.pytest_cache/
.ruff_cache/
.coverage
dist/
build/
*.egg-info/

# OS / 에디터
.DS_Store
.idea/
.vscode/

# SearXNG: searxng/settings.yml은 비밀값 없이 커밋한다. secret_key는 .env의 SEARXNG_SECRET으로 넣는다.
```

---

## 부록: 확인 필요 목록

처리 시점은 [0단계] 또는 [5단계 준비]로 표시했다.

1. [0단계] ~~웹 검색과 추출을 따로 지정하는 정확한 설정 키~~ **확인 완료(2026-12-15)**: `web.search_backend`, `web.extract_backend`, SearXNG 주소는 `SEARXNG_URL`. §0.5와 `docs/results/00-mac-memory-spike.md` §8 참고
2. [0단계] ~~qwen3:8b를 Ollama에서 64K로 설정했을 때의 품질과 실제 메모리 사용량~~ **확인 완료(2026-12-14)**: Ollama가 8B를 학습 컨텍스트 40,960으로 제한해 맥에서는 쓰지 않는다. 8B 64K는 5단계 vLLM에서 검증한다(결과 문서 §6)
3. [0단계] 4B급 비교 모델의 KV 캐시 크기를 계산해서 최종 선정
4. [0단계 → 2단계] 맥에서 gateway를 상시 실행하는 권장 방식(launchd 등). **구조 확인(2026-12-15)**: 호스트당 gateway 하나, 기본 프로필 gateway가 모든 프로필을 처리한다(2단계 작업 목록 참고). launchd 등록 방식 결정은 2단계에서 한다.
5. [0단계] Open WebUI 등 다른 클라이언트가 Streamable HTTP MCP 서버에 붙는 방식
6. [0단계] Hermes를 컨테이너로 실행할 때의 메모리 사용량
7. [5단계 준비] RunPod와 Vast.ai의 GPU 시간당 단가와 스토리지 요금
8. [5단계 준비] vLLM에서 쓸 Qwen3-8B AWQ 모델 저장소 이름과 실제 체크포인트 크기
9. [5단계 준비] **Qwen3 도구 호출 파서**: vLLM `--tool-call-parser`에 Qwen3용으로 무엇을 지정하는지(`hermes` 그대로인지), `--reasoning-parser qwen3`와 Hermes의 `content` 처리가 잘 맞는지
10. [5단계 준비] **YaRN 설정**
    - vLLM: 고정할 버전에서 `--rope-scaling`과 `--hf-overrides` 중 어느 형태인지
    - Qwen3-8B의 `original_max_position_embeddings`와 factor(2.0)
    - Ollama에서 rope 설정을 줄 수 있는지
    - 정적 YaRN이 짧은 입력에 주는 영향(Qwen 모델 카드)
11. [5단계 준비] **vLLM prefix caching 옵션**: 옵션 이름(`--enable-prefix-caching` / `--no-enable-prefix-caching`), 고정할 버전에서의 기본값, `/metrics`의 캐시 적중률과 선점 지표 이름, 응답 `usage`에 캐시 토큰 수가 나오는지
12. [5단계 준비] Ollama가 KV 캐시를 `num_ctx × NUM_PARALLEL`만큼 미리 잡는지, 슬롯별 프롬프트 캐시가 동시 요청에서도 맞는지
13. [5단계 준비] Hermes 실제 요청 본문(시스템 프롬프트 + 도구 스키마)을 얻는 방법(트래젝터리 저장, vLLM 요청 로그 등). Hermes가 시스템 프롬프트 앞쪽에 매번 바뀌는 값을 넣는지
14. [5단계 준비] Hermes 실행 기록에서 실행당 웹 도구 호출 수를 얻는 방법, 엔진 서버 로그나 `/metrics`로 실행당 LLM 요청 수를 세는 방법
15. [5단계 준비] 클라우드 GPU 인스턴스(컨테이너형)에서 Docker를 쓸 수 있는지
