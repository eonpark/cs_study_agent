# cs_study_agent

Hermes Agent 위에서 로컬 LLM으로 도는 CS 공부 도우미. 학습 상태를 보고 다음 주제를 고르고, 자료를 모아 요약하고, 매일 퀴즈를 보내고, 답을 채점해 기록한다.

> 작성 중이다. 설계는 [PLAN.md](PLAN.md)에 있다. 1단계(학습 기록 MCP 서버)까지 끝났고, 다음은 2단계(매일 전송)다.

## 목차

1. [소개와 데모](#1-소개와-데모)
2. [프로젝트 목표](#2-프로젝트-목표)
3. [측정 결과 요약](#3-측정-결과-요약)
4. [아키텍처](#4-아키텍처)
5. [빠른 시작](#5-빠른-시작)
6. [MCP 서버 (study-mcp)](#6-mcp-서버-study-mcp)
7. [커리큘럼 데이터](#7-커리큘럼-데이터)
8. [벤치마크 재현](#8-벤치마크-재현)
9. [설계 결정 (ADR)](#9-설계-결정-adr)
10. [트러블슈팅 기록](#10-트러블슈팅-기록)
11. [오픈소스 기여](#11-오픈소스-기여)
12. [한계와 다음 단계](#12-한계와-다음-단계)
13. [라이선스](#13-라이선스)

## 1. 소개와 데모

(작성 예정: Discord 화면)

## 2. 프로젝트 목표

로컬 LLM 인프라를 구축하고, 에이전트와 연동하고, 측정하고, 운영하는 과정을 기록한다.

## 3. 측정 결과 요약

| 항목 | 결과 | 보고서 |
|---|---|---|
| 맥 16GB에서 64K 컨텍스트 (모델 × KV 타입) | `qwen3:4b` + KV q8_0만 기준 통과 | [00-mac-memory-spike](docs/results/00-mac-memory-spike.md) |
| Hermes 운영 설정 (tool_search, 툴셋, reasoning, 출력 상한) | 같은 문서 §7 | [00-mac-memory-spike §7](docs/results/00-mac-memory-spike.md) |
| Hermes CLI + 4B 모델의 `get_next_topics` 호출 | 3/3 성공, `study-mcp` 메모리 약 60 MiB | [01-study-mcp](docs/results/01-study-mcp.md) |

(이후 단계 결과를 추가한다.)

## 4. 아키텍처

(작성 예정: 구성도, 구성요소 표, 메모리 예산. 초안은 [PLAN.md](PLAN.md) §1)

## 5. 빠른 시작

(작성 예정)

- 준비물: macOS, Ollama, Docker Desktop, Hermes Agent, Discord 봇
- 운영 모델 만들기: `ollama create qwen3-4b-cs -f ollama/Modelfile.qwen3-4b-cs`
- SearXNG와 study-mcp 띄우기: `cp .env.example .env`, `.env`에 `SEARXNG_SECRET` 입력(예: `openssl rand -hex 32`), `docker compose up -d --build`
- Hermes에 study-mcp 연결: [hermes/config.example.yaml](hermes/config.example.yaml)의 `platform_toolsets`와 `mcp_servers`를 프로필 설정에 합친다. 확인은 `cs-study mcp test study`, 그다음 `cs-study chat`에서 "다음 공부할 주제 알려줘"
- Hermes 프로필 웹 검색: `web.search_backend: searxng`, `web.keyless_fallback: false`, 프로필 `.env`에 `SEARXNG_URL=http://127.0.0.1:8888`
- push 전 CI 확인: `actionlint`, `scripts/ci_local.sh`(커밋된 내용만 깨끗한 클론에서 실행). 자세한 내용은 `docs/ci-local.md`
- Discord 연결
  - 봇 만들기와 토큰 발급: [Discord Developer Portal](https://discord.com/developers/applications), 절차는 [Hermes Discord 문서](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/discord)
  - Bot 페이지에서 Message Content Intent와 Server Members Intent를 켠다.
  - 권한: View Channels, Send Messages, Embed Links, Attach Files, Read Message History, Create Public Threads, Send Messages in Threads, Add Reactions
  - 프로필 `.env`(`~/.hermes/profiles/cs-study/.env`)에 `DISCORD_BOT_TOKEN`, `DISCORD_ALLOWED_USERS`(숫자 사용자 ID), `DISCORD_HOME_CHANNEL`(채널 ID, 서버 ID 아님)을 넣는다. 저장소 `.env`나 `.env.example`에는 넣지 않는다.
  - Discord 도구 제한: `cs-study tools list --platform discord`로 확인하고 `web` 외에는 `cs-study tools disable --platform discord <이름...>`으로 끈다(CLI 설정은 Discord에 적용되지 않는다). 그다음 `config.yaml`의 `platform_toolsets.discord`에 `no_mcp`를 넣는다. `tools disable`이 이 값을 지우므로 항상 마지막에 확인한다(`docs/troubleshooting.md` 6번)
  - 한국어 응답: `cp hermes/cs-study/SOUL.md ~/.hermes/profiles/cs-study/SOUL.md`
  - gateway 실행: `hermes gateway run`(기본 프로필에서 실행하면 `cs-study`도 함께 처리한다. `cs-study gateway run`은 거부된다)
  - 확인: `cs-study send --to discord "테스트"`, 채널에서 봇을 멘션해 질문

## 6. MCP 서버 (study-mcp)

학습 기록을 SQLite에 저장하고, 다음 주제 추천과 퀴즈 채점을 모델 대신 서버 코드로 처리한다.

| 도구 | 하는 일 |
|---|---|
| `get_next_topics` | 선수 관계, 복습 주기, 정답률, 최근 공부한 영역으로 점수를 매겨 후보를 준다 |
| `get_learning_status` | 영역별 진도, 취약 주제, 복습 일정 |
| `save_daily_lesson` | 요약, 출처, 퀴즈를 저장하고 `quiz_id`를 준다 |
| `submit_quiz_answers` | `"1B 2A 3C"` 같은 답을 채점하고 다음 복습일을 정한다 |

- 주소: `http://127.0.0.1:8765/mcp`(Streamable HTTP), 상태 확인: `/healthz`
- 개발: `cd mcp_server && uv run pytest`, stdio 실행은 저장소 루트에서 `uv run --project mcp_server study-mcp`
- 모든 호출은 `tool_calls` 테이블에 남는다. 점수와 복습 규칙은 [PLAN.md](PLAN.md) §2.1

## 7. 커리큘럼 데이터

[curriculum/topics.yaml](curriculum/topics.yaml)에 5개 영역 49개 주제와 선수 관계가 있다. 고친 뒤 `docker compose restart study-mcp`로 반영한다. 선수 관계에 사이클이 있으면 서버가 시작하지 않는다.

## 8. 벤치마크 재현

- 맥 64K 메모리 스파이크: [docs/results/00-mac-memory-spike.md](docs/results/00-mac-memory-spike.md) §4

## 9. 설계 결정 (ADR)

- [0001: MCP 전송 방식](docs/adr/0001-mcp-transport.md)
- [0002: 주제 결정과 채점은 서버 코드가 한다](docs/adr/0002-server-decides-topics-and-grades.md)

## 10. 트러블슈팅 기록

[docs/troubleshooting.md](docs/troubleshooting.md)

## 11. 오픈소스 기여

(작성 예정)

## 12. 한계와 다음 단계

(작성 예정)

## 13. 라이선스

MIT. [LICENSE](LICENSE) 참고. 사용한 오픈소스: [Hermes Agent](https://github.com/NousResearch/hermes-agent) (MIT), [Ollama](https://github.com/ollama/ollama) (MIT).
