# 문제 해결 기록

항목마다 증상 → 원인 → 확인 방법 → 대응 순서로 적는다.

## 1. 8B에 64K를 요청하면 오류 없이 입력이 잘려 needle 확인이 실패한다

- 발생: 2026-12-14, 0단계 스파이크 테스트 (`docs/results/00-mac-memory-spike.md`)
- 환경: Ollama 0.40.22, `qwen3:8b`(Q4_K_M), M2 Pro 16GB

**증상**
- `OLLAMA_CONTEXT_LENGTH=65536`으로 서버를 띄우고 요청에도 `options.num_ctx=65536`을 넣었다.
- 그런데 약 4만 7천 토큰 프롬프트의 첫 줄에 넣은 코드를 모델이 답하지 못했다. 답은 `The49` 같은 엉뚱한 값이었다.
- API는 오류 없이 정상 응답(HTTP 200)을 돌려줬다.
- 응답의 `prompt_eval_count`는 46,948이 아니라 20,482였다.
- 같은 조건에서 `qwen3:4b`는 46,948토큰을 모두 처리했고 코드를 맞혔다.

**원인**
- Ollama가 모델 메타데이터의 학습 컨텍스트(`qwen3.context_length` = 40,960)를 상한으로 써서, 요청한 65,536 대신 40,960으로 모델을 띄웠다.
- 컨텍스트를 넘는 입력은 잘린다. 처음 `keep`=4토큰만 남기고 그 뒤 앞부분을 버려 컨텍스트의 절반(20,482)으로 줄인다. 첫 줄에 있던 코드가 이때 지워졌다.
- 즉 기억력 실패가 아니라 입력 손실이다.
- `qwen3:4b`는 학습 컨텍스트가 262,144라 65,536을 그대로 받았다.

**확인 방법**
1. `ollama ps`의 CONTEXT 열이나 `/api/ps`의 `context_length`가 요청값(65536)이 아니라 40960이다.
2. 서버 로그에서 실제 실행 인자와 잘림 경고를 본다.
   ```bash
   grep -E "starting llama-server|truncating input prompt" bench/results/mac/ollama_serve_q8_0.log
   # ... llama-server ... -c 40960 ...
   # level=WARN ... msg="truncating input prompt" limit=20482 prompt=46954 keep=4 new=20482
   ```
3. 응답의 `prompt_eval_count`가 보낸 프롬프트 길이보다 훨씬 작다. `bench/spike_64k.py`는 41,000토큰 미만이면 경고를 남긴다.
4. 모델의 학습 컨텍스트는 `curl -s localhost:11434/api/show -d '{"model":"qwen3:8b"}'`의 `model_info` 안 `*.context_length`로 확인한다.

**대응**
- 맥 운영 모델을 학습 컨텍스트가 64K 이상인 `qwen3:4b`로 정했다(결과 문서 §6).
- 8B 64K는 5단계 GPU의 vLLM에서 YaRN(RoPE 확장)으로 검증한다.
- 긴 입력을 보내는 측정은 항상 `prompt_eval_count`와 `ollama ps`의 실제 컨텍스트를 함께 기록한다. 응답이 정상이어도 입력이 잘렸을 수 있다.
- Ollama에서 8B 컨텍스트 상한을 늘리는 방법이 있는지는 확인 필요다.

## 2. tool_search가 켜진 상태에서 4B가 중계 도구 형식을 따르지 못해 도구 호출이 모두 실패하고, 근거 없는 답을 만든다

- 발생: 2026-12-14, 0단계 Hermes 연결 확인 (`docs/results/00-mac-memory-spike.md` §7.3)
- 환경: Hermes v1.0.3(`0d1146454c1f`), `cs-study` 프로필, `qwen3:4b` + Ollama 0.40.22(KV q8_0, 65,536), CLI 기본 도구 19개

**증상**
- "bench 디렉터리에 어떤 파일이 있는지 도구로 확인해서 알려줘"라는 질문 하나에 580초가 걸렸다.
- 도구 호출 13회가 모두 오류로 끝났다.
- 마지막에 "The bench directory contains 3 untracked files."라고 답했다. 당시 실제로는 파일 5개(`hermes_hang_check.sh`, `sample_mem.sh`, `spike_64k.py`, `spike_guard.py`, `spike_summary.py`)와 `results` 폴더가 있었고, 이 답은 어떤 도구 결과에도 근거가 없다.
- 멈춤(#140179)은 아니다. 서버 로그는 계속 늘었고 종료 코드는 0이었다.

**원인**
- Hermes의 `tools.tool_search`(기본 `enabled: auto`)는 일부 도구를 모델에게 바로 보이지 않게 하고 `tool_search` / `tool_describe` / `tool_call` 중계 도구로 대신한다. `tool_call`은 `{"calls": [{"name": ..., "arguments": ...}]}` 형식을 요구한다.
- 4B 모델은 `search_files`나 `terminal`을 직접 부르지 않았다. 대신 `tool_call`에 대상 도구의 인자(`{"path":"bench","pattern":"*",...}`, `{"command":"ls bench"}`)를 그대로 넣었다.
- Hermes는 `tool_call requires 'calls'`, `'search_files' is a directly-listed tool ... Call it directly instead of via tool_call` 오류를 돌려줬다.
- 반복 실패 경고와 같은 호출 차단(steer)도 붙었지만, 모델은 형식을 바꾸지 못하고 같은 호출을 되풀이했다.
- 도구 결과가 하나도 없는 상태에서 턴이 끝나 답을 지어냈다.
- 같은 모델이 Ollama API를 직접 쓰는 테스트(도구 1개, 중계 없음)에서는 도구 호출에 성공했다. 문제는 도구 구조 쪽이다.

**확인 방법**
1. Hermes 오류 로그에서 중계 도구 오류를 찾는다.
   ```bash
   grep "tool_call" ~/.hermes/profiles/cs-study/logs/errors.log | tail
   # ... Tool tool_call returned error ...: {"error": "tool_call requires 'calls' (an array of {name, arguments})"}  [Tool loop warning: repeated_exact_failure_warning; ...]
   ```
2. 세션 기록에서 어시스턴트의 도구 호출 이름이 모두 `tool_call`인지, 인자에 `calls`가 없는지 본다. 이번 기록은 `bench/results/mac/hermes/q2_tool_session.jsonl`.
3. 최종 답의 내용이 도구 결과에 있는지 대조한다. 성공한 도구 결과가 0개인데 구체적인 답이 나왔다면 지어낸 답이다.
4. 설정 확인: `cs-study config get tools.tool_search`

**대응**
- `cs-study config set tools.tool_search.enabled off`로 중계 도구를 껐다. 같은 질문 3회에서 3회 모두 도구 결과를 받았고, 지어낸 답이 없었다(결과 문서 §7.5 1단계).
- **대응 결과: tool_search 끈 뒤 도구 호출 0/13 → 9/9.** 3단계 재측정(고정 폴더, reasoning 3가지 × 3회) 9회 모두 도구 결과를 받았고, 없는 파일을 지어낸 답이 없었다(결과 문서 §7.5).
- 작은 로컬 모델에서는 도구 수 자체를 줄여(운영에 필요한 툴셋만) 중계 도구가 필요 없게 만든다.
- 평가할 때는 응답이 나왔는지만 보지 않는다. 도구 호출 성공 여부와 답의 사실 여부를 함께 기록한다.

## 3. 생성 폭주: 답을 끝내지 않고 수천 토큰을 계속 생성한다

- 발생: 2026-12-14, 0단계 운영 설정 찾기 3단계 재측정 medium 3회차 (`docs/results/00-mac-memory-spike.md` §7.5, §7.6)
- 환경: Hermes v1.0.3, `qwen3:4b`(Qwen3-4B-Thinking-2507), Ollama 0.40.22, reasoning 지정 안 함(medium)

**증상**
- 도구 질문 하나가 600초 상한에 걸려 중단됐다. Hermes 출력은 `Operation interrupted: waiting for model response (538.6s elapsed).`였다.
- 도구 호출은 성공해서 정답 목록을 받은 상태였다. 그다음 요청 하나가 8분 50초 동안 끝나지 않았다.
- 서버는 멈춘 것이 아니라 계속 생성 중이었다. 약 25 tok/s로 13,212토큰까지 갔고(`n_gen = 13212`), 작업 취소로 끝났다.

**원인**
- thinking 전용 모델이 reasoning을 끝내지 않고 계속 생성했다.
- 출력 상한이 없었다. Hermes는 custom(OpenAI 호환) 엔드포인트에 출력 상한(`max_tokens`)을 보내지 않고, 서버 기본값을 따른다(`integrations/providers.md`). Ollama 기본값에도 상한이 없었다.
- Hermes의 반복 감지는 반복이 시작된 뒤 약 130,000자 안에서 동작한다고 문서에 적혀 있다. 이번 폭주는 그 전에 600초 상한에 먼저 걸렸다.

**확인 방법**
1. 멈춤인지 폭주인지 서버 로그로 구분한다. 생성 진행 줄이 계속 늘면 폭주다.
   ```bash
   grep "task <id> | n_gen" bench/results/mac/hermes/trials/s3b_reasoning_medium_r3_ollama_serve.log | tail -3
   # slot print_timing: id  0 | task 8408 | n_gen =  13212, tg =  24.71 t/s, ...
   ```
   서버 로그를 볼 때는 `GET /api/ps` 줄을 빼고 본다. 메모리 기록 스크립트가 1초마다 호출해서, 이 줄 때문에 로그가 계속 늘어 보인다.
2. Hermes `agent.log`에서 해당 요청이 `finish_reason`으로 끝나지 않고 중단됐는지 본다.

**대응**
- 전용 모델 `qwen3-4b-cs`(`ollama/Modelfile.qwen3-4b-cs`)에 `PARAMETER num_predict 8192`를 넣었다.
  - 근거: 정상 완료된 요청의 최대 출력이 5,598토큰(reasoning 포함)이고, 8192는 약 46% 여유다.
  - 정상 q2 1회는 잘리지 않았다(요청별 1,206, 889토큰).
- **상한에 걸리면 Hermes에서는 오류가 아니라 이어 쓰기로 처리된다.** `num_predict 300` 임시 모델로 확인했다.
  - 첫 요청이 300토큰에서 `finish_reason=length`로 끊기자 Hermes가 로그(`API call #1 truncated: finish_reason=length out=300 cap=None`)를 남겼다.
  - 그 뒤 이어 쓰기 요청을 다시 보냈다. 이 요청은 1,741토큰으로 상한을 넘었고, 최종 답에는 reasoning 문장이 섞여 나왔다.
  - 이어 쓰기 요청이 상한을 넘은 이유는 Hermes가 이어 쓰기 때 출력 상한을 따로 보내 덮어쓴 것으로 추정한다(확인 필요).
- 따라서 `num_predict`는 요청 하나의 폭주만 끊는다. 한 턴 전체의 상한은 아니다(이어 쓰기 최대 4회). cron 작업에는 실행 시간 상한을 따로 둔다.
- 측정 스크립트 `bench/hermes_hang_check.sh`는 `/api/ps` 줄을 빼고 활동을 세도록 고쳤다. 그래야 "서버 로그 180초 정지" 조건이 실제로 동작한다.

## 4. SearXNG가 멈춰 있으면 web_search가 실패한다(`web.keyless_fallback: false`)

**증상**
- `web_search`가 0.05초 만에 실패하고, 답에 다음 문장이 나온다.
  `Web search failed: SearXNG at 127.0.0.1:8888 is not running. Start SearXNG with docker-compose up -d ...`
- `agent.log`:
  ```
  WARNING plugins.web.searxng.provider: SearXNG request error: [Errno 61] Connection refused
  WARNING ... agent.tool_executor: Tool web_search returned error (0.05s): {"success": false, "error": "Could not reach SearXNG at http://127.0.0.1:8888: ..."}
  ```
- 같은 설정에서 `web_extract`는 SearXNG가 떠 있어도 "SearXNG is a search-only backend and cannot extract URL content" 오류를 낸다.

**원인**
- `cs-study` 프로필은 `web.keyless_fallback: false`다. 측정 조건을 고정하고 검색어가 외부 서비스로 나가지 않게 하려고 껐다.
- 그래서 SearXNG가 실패하면 외부 키 없는 서비스로 넘어가지 않고, 그대로 실패한다. 이 설정이 의도한 동작이다.
- `web_extract`는 SearXNG가 지원하지 않는다. 키 없는 서비스 순환이 꺼져 추출을 맡을 백엔드가 없다.

**확인 방법**
```bash
docker inspect -f '{{.State.Health.Status}}' searxng      # healthy여야 한다
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8888/healthz   # 200
cs-study config get web | grep -E "search_backend|keyless_fallback"
```

**대응**
- `docker compose up -d`로 SearXNG를 다시 띄운다. 헬스체크가 healthy가 될 때까지 기다린 뒤 다시 질문한다.
- Docker Desktop이 꺼져 있으면 먼저 켠다. 컨테이너는 `restart: unless-stopped`라 Docker가 켜지면 같이 올라온다. 단, 직접 `stop`한 경우에는 자동으로 올라오지 않는다.
- 추출이 필요하면 `web.extract_backend`를 따로 지정한다(결과 문서 §8.6, 결정 필요).
- 근거: `docs/results/00-mac-memory-spike.md` §8.6, `bench/results/mac/searxng/fallback_off_evidence.txt`

