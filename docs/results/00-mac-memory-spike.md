# 00. 맥 64K 컨텍스트 메모리 스파이크 테스트

PLAN.md 0단계와 리스크 R1에 해당한다. Hermes는 64K 미만 컨텍스트를 거부하므로, 16GB 맥에서 어떤 (모델, KV 캐시 타입) 조합이 64K로 동작하는지 먼저 확인한다. 이번 측정은 Ollama 단독이다. Hermes가 아직 없어서 #140179(q8_0에서 Hermes가 멈춤)는 여기서 확인하지 않는다.

## 1. 환경

| 항목 | 값 |
|---|---|
| 기기 | Apple M2 Pro, 통합 메모리 16GB (`hw.memsize` 17179869184) |
| macOS | 14.4.1 |
| Ollama | 0.40.22 (`/Applications/Ollama.app`) |
| 모델 | `qwen3:8b` (8.2B, Q4_K_M, 파일 5.2GB, 학습 컨텍스트 40,960) / `qwen3:4b` (4.0B, Q4_K_M, 파일 2.5GB, 학습 컨텍스트 262,144) |
| 모델 구조 | 둘 다 36층, KV 헤드 8개, head_dim 128 → **KV 캐시 크기가 같다** |
| 측정 일시 | 2026-12-14 20:2x KST 시작, 재부팅 약 5분 뒤 |
| 실행 방식 | Claude Code가 백그라운드로 실행. `sample_mem.sh`와 `ollama serve`를 직접 띄움. Ollama 메뉴바 앱은 종료(osascript quit이 -128로 거부되어 SIGTERM) |
| 사용자가 연 앱 | 터미널(iTerm2)과 Claude Code뿐 |
| 그 외 실행 중이던 앱 | 로그인 자동 실행으로 뜬 Google Chrome(약 1,980MB), KakaoTalk(약 330MB). 위젯과 메뉴바 앱(AlDente, Macs Fan Control, RunCat, IPinside 등)은 상주. 측정을 위해 종료하지 않았다 |
| Claude Code 메모리 | RSS 합계 약 1,875MB (Claude 데스크톱 앱 프로세스들 약 1,540MB + `claude` CLI 약 335MB) |
| 기준 메모리(모델 없음) | 사용 약 9,900MB (wired 약 1,415MB, 압축 약 10MB), 스왑 0MB, 압력 normal, swapouts 0 |
| Hermes | v1.0.3 (2026.9.24), stable 채널, 태그 `v1.0.3`, 커밋 `0d1146454c1f` (2026-12-12). `~/.hermes/hermes-agent`. PLAN.md §0의 기준 커밋 `0978c78`보다 1,639커밋 뒤(조상 관계 확인) |
| Hermes 설치 방식 | 내려받은 `install.sh`(sha256 `834210f0…`)를 읽은 뒤 `--non-interactive --skip-browser --skip-computer-use --no-gateway-service`로 실행. `~/.zprofile`에 PATH 한 줄이 추가됨. 기본 플러그인 4개(google, hermes-mobile-app-connector, qqbot, weixin)가 default 프로필에 자동 설치됨 |
| Hermes 공유 지표(텔레메트리) | **기본값이 꺼져 있음**: `telemetry.shared_metrics.enabled: false`, `send: false` (`hermes_cli/config_defaults.py`, `cli-config.yaml.example`). 명시적으로도 끄기 위해 `hermes config set` / `cs-study config set`으로 default와 cs-study 두 프로필에 `enabled false`, `send false`를 기록했고 `config get telemetry`로 확인. 설치기가 남긴 로컬 설치 기록(`~/.hermes/telemetry/shared_metrics/pending_installs/*.json`)은 수집이 꺼져 있으면 전송 없이 삭제된다고 스크립트 주석에 적혀 있음 |
| 자동 중단 기준 | critical 압력 30초 초과, 스왑이 기준(0MB)보다 4,096MB 넘게 증가, 조합 전체 25분 초과 → `bench/spike_guard.py`가 스크립트를 종료하고 `ollama stop` |

## 2. 고정한 서버 설정

조합마다 바꾸는 것은 `OLLAMA_KV_CACHE_TYPE`뿐이다.

```
OLLAMA_CONTEXT_LENGTH=65536   # 요청에서도 options.num_ctx=65536을 함께 보냄
OLLAMA_NUM_PARALLEL=1         # 슬롯 수만큼 KV가 늘어나는 것을 막음
OLLAMA_MAX_LOADED_MODELS=1
OLLAMA_FLASH_ATTENTION=1      # q8_0에 필요. f16에도 켜서 KV 타입만 바뀌게 함
OLLAMA_KEEP_ALIVE=10m
OLLAMA_KV_CACHE_TYPE=f16 | q8_0
```

## 3. 예상치 (계산, 실측과 비교용)

- KV 캐시(토큰당) = 2 × 36 × 8 × 128 × 2바이트 = 144 KiB
- 64K(65,536토큰)일 때 f16은 9.0 GiB, q8_0은 약 4.8 GiB(요소당 8.5비트)
- 연산 버퍼는 0.5~1 GiB로 가정했다.

| 조합 | 가중치 | KV 64K | 합계 예상 |
|---|---|---|---|
| 4B, q8_0 | 2.3 GiB | 4.8 GiB | 약 7.6~8.1 GiB |
| 8B, q8_0 | 4.9 GiB | 4.8 GiB | 약 10.2~10.7 GiB |
| 4B, f16 | 2.3 GiB | 9.0 GiB | 약 11.8~12.3 GiB |
| 8B, f16 | 4.9 GiB | 9.0 GiB | 약 14.4~14.9 GiB |

- macOS가 GPU(Metal)에 허용하는 작업 메모리에는 상한이 있다. 16GB 기기에서 약 10.7 GiB로 알려져 있다 **(확인 필요)**.
- 이 상한을 넘는 조합은 Ollama가 일부 층을 CPU로 돌릴 수 있다. `ollama ps`의 GPU 비율로 확인한다.
- 기준선 사용 메모리가 이미 크면(측정 전 확인값 약 12.3GB, 그중 압축 약 3.0GB), 가장 가벼운 조합도 스왑이 생길 수 있다.

## 4. 절차

터미널 3개를 쓴다. 저장소 루트에서 실행한다.

0. 무거운 앱(브라우저 탭 다수, IDE, Docker Desktop 등)을 닫고 5분 정도 기다린다. 열어 둔 앱을 §1에 기록한다.
1. Ollama 앱을 종료한다. 앱의 설정이 섞이지 않게 서버를 직접 띄우기 위해서다.
   ```bash
   osascript -e 'quit app "Ollama"'
   pgrep -fl ollama || echo "ollama stopped"
   ```
2. **터미널 A**: 메모리 기록을 시작하고 측정이 끝날 때까지 둔다. 서버를 띄우기 전 60초는 기준선이다.
   ```bash
   mkdir -p bench/results/mac
   bench/sample_mem.sh -o bench/results/mac/mem_spike.csv
   ```
3. **터미널 B**: q8_0 서버를 띄운다.
   ```bash
   OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0 OLLAMA_CONTEXT_LENGTH=65536 \
   OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=10m \
   ollama serve 2>&1 | tee bench/results/mac/ollama_serve_q8_0.log
   ```
4. **터미널 C**: 조합 1과 2를 실행한다. 조합 사이에는 60초를 쉰다.
   ```bash
   python3 bench/spike_64k.py --model qwen3:4b --kv q8_0 --notes "<열린 앱>"
   python3 bench/spike_64k.py --model qwen3:8b --kv q8_0 --notes "<열린 앱>"
   grep -i -E "flash|kv|cache_type|type_k|type_v" bench/results/mac/ollama_serve_q8_0.log | tail -20
   ```
   마지막 명령으로 서버 로그에서 q8_0과 flash attention이 실제로 적용됐는지 확인한다.
5. **터미널 B**: `Ctrl-C`로 서버를 끄고 f16으로 다시 띄운다.
   ```bash
   OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=f16 OLLAMA_CONTEXT_LENGTH=65536 \
   OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_KEEP_ALIVE=10m \
   ollama serve 2>&1 | tee bench/results/mac/ollama_serve_f16.log
   ```
6. **터미널 C**: 조합 3과 4를 실행한다. 8B f16은 가장 무거워서 마지막에 둔다.
   ```bash
   python3 bench/spike_64k.py --model qwen3:4b --kv f16 --notes "<열린 앱>"
   python3 bench/spike_64k.py --model qwen3:8b --kv f16 --notes "<열린 앱>"
   ```
7. 터미널 A와 B에서 `Ctrl-C`로 종료한다. 표 행을 만든다.
   ```bash
   python3 bench/spike_summary.py bench/results/mac/spike_64k.jsonl bench/results/mac/mem_spike.csv
   ```
8. Ollama 앱을 다시 켠다: `open -a Ollama`

**중단 기준과 방법**
- 다음 중 하나가 생기면 그 조합을 중단한다.
  - 터미널 A의 압력이 `critical`로 30초 넘게 유지됨
  - 시스템 입력이 몇 초씩 멈춤
  - 긴 프롬프트 단계가 20분을 넘김
- 중단 방법: 터미널 C에서 `Ctrl-C`를 누르고, `ollama stop <모델>`을 실행하고, 그래도 안 되면 터미널 B에서 `Ctrl-C`를 누른다.
- 중단한 조합은 표의 오류 열에 "중단(이유)"로 적는다.

## 5. 결과

`spike_summary.py` 출력을 붙여 넣는다.

- 기준 사용 메모리는 조합 시작 직전 샘플 값이다. 증가는 피크에서 기준을 뺀 값이다.
- 스왑은 이미 쓰고 있던 양이 있어서 **증가분**으로 본다. 실제 스왑 활동은 swapouts 증가(페이지 수)로 본다.
- 도구 호출 열은 `이름 일치/인자 일치` 형식이다.
- needle 열: 첫 줄에 넣은 코드를 약 48K 토큰 뒤에서 기억하는지 본다. 8B는 이 위치가 학습 범위(40,960)를 넘는다.

<!-- spike_summary.py 출력, 2026-12-14 20:56. 실제 실행 순서: 4B q8_0(무효) → 8B q8_0 → 4B f16 → 4B q8_0 재실행 → 8B f16. 표는 조합 순으로 정렬 -->
| 모델 | KV | ctx(요청/실제) | ollama ps SIZE (MiB) | GPU % | 로드(s) | 기준 사용 메모리(MB) | 피크 사용 메모리(MB) | 증가(MB) | 스왑 증가(MB) | swapouts 증가 | 최악 압력 | 짧은 요청 | 도구 호출 | 긴 프롬프트 토큰 | needle | prefill(tok/s) | 생성(tok/s) | 오류 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| qwen3:4b | q8_0 | 65536/65536 | 7647 | 100.0 | 1.54 | 3846 | 13492.0 | 9646 | 0 | 0 | normal | True | True/True | 46948 | True | 157.4 | 12.0 |  |
| qwen3:8b | q8_0 | 65536/40960 | 7476 | 100.0 | 6.07 | 5495 | 13979.0 | 8484 | 0 | 0 | normal | True | True/True | 20482 | False | 185.0 | 20.6 |  |
| qwen3:4b | f16 | 65536/65536 | 12173 | 80.8 | 9.11 | 6548 | 15078.0 | 8530 | 2221 | 304020 | warn | True | True/True | 46948 | True | 86.2 | 3.3 |  |
| qwen3:8b | f16 | 65536/40960 | 10173 | 90.4 | 7.58 | 5367 | 14416.0 | 9049 | 0 | 0 | normal | True | True/True | 20482 | False | 198.0 | 11.4 |  |

- **생성(tok/s)은 4B와 8B를 직접 비교할 수 없다.** 긴 프롬프트 단계에서 처리한 컨텍스트 길이가 다르기 때문이다. 4B는 46,948토큰을 모두 처리했고, 8B는 20,482토큰으로 잘렸다. 생성 속도는 KV 캐시에 찬 길이가 길수록 느려진다. prefill(tok/s)도 같은 이유로 직접 비교하지 않는다.
- 자동 중단된 조합은 없다. critical 압력 샘플 0개, 전체 최대 스왑 2,221MB(4B f16, 기준 0MB 대비)로 중단 기준(+4,096MB) 아래였다.
- **기준 사용 메모리 열이 측정 전 기준(약 9,900MB)보다 낮다.** 첫 모델 로드 때 macOS가 다른 앱 메모리를 정리·압축한 뒤 낮은 상태로 유지됐기 때문이다(측정 종료 시 4,202MB, 스왑 969MB). 그래서 증가 열보다 **피크 사용 메모리**와 `ollama ps SIZE`를 비교하는 것이 맞다. 16GB(16,384MB)에 대한 피크는 13.5~15.1GB다.
- 원자료: `bench/results/mac/` 의 `spike_64k.jsonl`, `mem_spike.csv`, `ollama_serve_{q8_0,f16}.log`, `run_*.log`, `pids.txt`.

### 조합별 관찰 메모

- **4B, q8_0**: 64K를 그대로 받음(KV 4,896MiB, 37/37층 GPU). 스왑 증가 0, 압력 normal. 약 4만 7천 토큰 뒤에서 첫 줄의 코드를 정확히 답함. prefill 157 tok/s라 4만 7천 토큰 처리에 약 5분. 생성 12 tok/s(긴 컨텍스트가 찬 상태 기준. 짧은 요청에서는 약 50 tok/s).
  - 첫 실행(20:25)은 needle 판정이 무효라 `spike_64k_invalid_needle.jsonl`로 분리했다. 모델이 "Let me analyze…"로 답을 시작했는데 출력 상한이 32토큰이라 코드가 나오기 전에 잘렸다. 상한을 256토큰으로 올리고 재실행했다(20:46). 메모리 수치는 두 실행이 같다(7,647MiB, GPU 100%).
- **8B, q8_0**: **64K를 요청해도 Ollama가 컨텍스트를 40,960으로 낮춰 띄웠다**(`llama-server -c 40960`, KV 3,060MiB). 40,960을 넘는 입력은 경고 없이 잘린다. 서버 로그 `truncating input prompt limit=20482 prompt=46954 keep=4`처럼, 앞 4토큰만 남기고 나머지 앞부분을 버려 2만 482토큰으로 줄였다. 그래서 첫 줄의 코드가 지워졌고 needle 실패는 기억력 문제가 아니라 입력 손실이다. 메모리는 여유(GPU 100%, 스왑 0)지만 **64K 조건 자체를 만족하지 못한다.**
- **4B, f16**: 64K는 받았지만 KV 9,216MiB 때문에 GPU에 31/37층만 올라감(GPU 80.8%). 생성 3.3 tok/s, prefill 86 tok/s로 q8_0 대비 각각 약 1/4, 1/2. 스왑 +2,221MB, 압력 warn. needle은 통과.
- **8B, f16**: 역시 40,960으로 낮춰짐(KV 5,760MiB). 34/37층 GPU(90.4%). needle 실패 이유는 8B q8_0과 같음.
- **서버 로그 확인**: 두 서버 모두 `OLLAMA_KV_CACHE_TYPE`과 flash attention이 적용됐다(`--cache-type-k/v q8_0|f16 --flash-attn on`, `flash_attn = enabled`). Metal 작업 메모리 상한은 로그상 GPU 쪽 약 10.9GB(`MTL0: 31 layers, 9841 MiB used, 1080 MiB free`)로, §3의 약 10.7GiB 추정과 비슷하다.

## 6. 판단 (결과를 본 뒤 작성)

PLAN.md R1의 대안 순서:
1. 8B + q8_0
2. q8_0에서 #140179가 재현되면 KV 캐시가 작은 4B급 모델로 운영
3. 그래도 안 되면 운영 시간대에 다른 앱을 종료

- "동작한다"의 기준: GPU 100%, 스왑 증가 없음 또는 미미함, 짧은 요청·도구 호출·needle 모두 통과
- 운영 모델과 KV 설정 제안 (결정은 아래 칸에 사용자가 적는다):
  - **R1 1순위(8B + q8_0)는 이 설정에서 불가능하다.**
    - 메모리 때문이 아니다. Ollama 0.40.22가 8B를 학습 컨텍스트 40,960으로 낮춰 띄운다. 그래서 Hermes 최소값 64,000을 만족할 수 없다.
    - 40,960을 넘는 입력은 앞부분이 잘려 사라진다.
    - 8B를 64K로 늘리려면 YaRN 같은 RoPE 확장이 필요하다. Ollama에서 이걸 설정할 방법이 있는지는 **확인 필요**다.
    - Hermes가 이 40,960 값을 읽고 거부하는지도 **확인 필요**다. 0단계 Hermes 설치 때 함께 본다.
  - **제안: `qwen3:4b` + KV `q8_0` + flash attention, 컨텍스트 65,536** (R1 2순위)
    - 64K가 학습 범위(262,144) 안이다.
    - 이번 측정에서 "동작한다" 기준을 모두 통과한 유일한 조합이다: GPU 100%, 스왑 증가 0, 압력 normal, 짧은 요청·도구 호출·needle 통과.
    - 원래 R1 2순위의 전제는 "#140179 재현 시"였다. 이번에는 8B 컨텍스트 제한이 근거가 됐다.
  - **남는 위험**
    - **#140179(q8_0 + flash attention에서 Hermes 멈춤)는 아직 확인하지 않았다.** 재현되면 4B f16으로 내려갈 수 있다. 다만 GPU 80.8%, 생성 3.3 tok/s, 스왑 +2.2GB라 실사용이 어렵다. 그 경우 q4_0 KV나 컨텍스트 64K 정확히(65,536 → 64,000~65,536)는 추가 측정이 필요하다.
    - **피크 사용 메모리가 약 13.5GB다.** 브라우저를 많이 열면 여유가 줄어든다. 이 경우 R1 3순위(운영 시간대에 다른 앱 종료)가 보조 수단이 된다.
    - **긴 입력 처리가 느리다.** 약 4만 7천 토큰 prefill에 약 5분이 걸렸다. 실제 Hermes 요청 크기는 `hermes prompt-size`로 확인한 뒤 cron 시간 예산에 반영한다.
  - **8B를 계속 쓰고 싶다면**
    - (a) 맥에서는 4B로 운영하고, 8B 64K는 5단계 GPU의 vLLM에서 YaRN으로 검증한다(PLAN §5.4 그대로).
    - (b) Ollama에서 8B 컨텍스트를 늘리는 방법을 따로 조사한다. 확인 필요이고, 품질 저하 위험(R2)이 있다.
- 결정과 이유 (2026-12-14, 사용자 결정):
  - **운영 모델**: `qwen3:4b`, KV `q8_0`, flash attention, 컨텍스트 65,536
  - **8B**: (a)안. 맥에서는 쓰지 않고, 5단계 GPU의 vLLM에서 YaRN으로 64K를 검증한다.
  - **이유**: 8B는 Ollama가 40,960으로 제한해 Hermes 최소값(64,000)을 넘지 못한다. 4B q8_0만 모든 기준을 통과했다.
- Hermes 연결 후 다시 확인할 것: q8_0 조합에서 #140179 재현 여부(0단계 Hermes 설치 후)

## 7. Hermes 연결과 #140179 확인 (2026-12-14 21:00~21:25)

> 원자료 공개 처리: `bench/results/mac/hermes/prompt_size_cli.json`, `trials/invalid_s3/s3_reasoning_none_r2.out`, `trials/invalid_s3/s3_reasoning_none_r3.out`은 공개를 위해 로컬 홈 경로만 `~`로 치환함, 그 외 내용은 원본 그대로.

### 7.1 설정

- 프로필: `hermes profile create cs-study` → `~/.hermes/profiles/cs-study`
- `model` 블록 (`cs-study config set`으로 기록)
  ```yaml
  model:
    default: qwen3:4b
    provider: custom
    base_url: http://localhost:11434/v1
    context_length: 65536
    ollama_num_ctx: 65536
  ```
- **`context_length`와 `ollama_num_ctx`를 꼭 넣어야 한다.**
  - Hermes는 Ollama `/api/show`의 모델 최대 컨텍스트를 읽어 요청마다 `num_ctx`로 보낸다(`agent/agent_init_ollama.py`).
  - `qwen3:4b`는 이 값이 262,144다. 그대로 두면 서버 설정(65,536)과 상관없이 262K KV(q8_0로도 약 19GB)를 잡으려 한다.
  - 실제 실행에서 서버는 `-c 65536`, KV 4,896MiB, 37/37층 GPU로 떴다(스파이크와 같다).
- Ollama 서버: 스파이크와 같은 환경변수(q8_0, flash attention, 65,536, NUM_PARALLEL=1)로 백그라운드 실행. 로그는 `bench/results/mac/hermes/ollama_serve.log`.

### 7.2 PLAN.md §0 기준 커밋(0978c78)과 설치 버전(v1.0.3) 비교

| 항목 | 결과 |
|---|---|
| `model` 블록(`provider: custom`, `base_url`) | 같음. `guides/local-ollama-setup.md` 변경 없음 |
| 64K 하한 `MINIMUM_CONTEXT_LENGTH = 64_000` | 같음. `agent/model_metadata.py:283`. 거부 코드는 `agent/agent_init.py:1863`(PLAN의 1866에서 3줄 이동) |
| `model.ollama_num_ctx`, `model.context_length` | 있음. 위 7.1처럼 둘 다 써야 함 |
| `mcp_servers` | 같음. `user-guide/features/mcp.md`는 OAuth 토큰 저장 위치 설명만 바뀜(이 프로젝트는 OAuth를 쓰지 않음) |
| cron(`cron.md`, `automate-with-cron.md`), `mirror_delivery`, `attach_to_session`, `enabled_toolsets`, `external_dirs` | 문서 변경 없음, 코드에 키 존재 |
| `hermes prompt-size` | 있음. `--platform`, `--json` 옵션 |
| 새로 알게 된 것 | `tools.tool_search`(기본 `enabled: auto`): 일부 도구를 숨기고 `tool_search`/`tool_describe`/`tool_call` 중계 도구로 대신한다. 아래 7.3의 실패 원인 |

### 7.3 #140179 재현 확인

- 멈춤 판정 기준: 질문이 아직 끝나지 않았는데 Ollama 서버 로그가 180초 동안 늘지 않음(prefill 중에는 512토큰마다 로그가 찍힘), 또는 질문 하나가 600초를 넘김. 스크립트 `bench/hermes_hang_check.sh`.

| 질문 | 결과 | 걸린 시간 | LLM 요청 수 | 비고 |
|---|---|---|---|---|
| q1 간단한 질문("프로세스와 스레드의 차이를 두 문장으로") | 정상 응답 | 80초 | 1 | 첫 요청 10,745토큰, prefill 31.1초(345 tok/s), 생성 888토큰 33.8초(26 tok/s). 생성의 대부분은 reasoning(5,042자 vs 답 123자) |
| q2 도구 호출 필요("bench 디렉터리 파일 목록") | **멈춤 없음, 그러나 도구 호출 13회 모두 실패하고 답을 지어냄** | 580초 | 14 | 아래 설명 |

- **#140179(q8_0 + flash attention에서 멈춤)는 재현되지 않았다.** 두 질문 모두 서버 로그가 계속 늘었고 정상 종료(rc=0)했다.
- **q2의 실제 문제는 도구 호출 형식이다.**
  - 모델이 `search_files`나 `terminal`을 직접 부르지 않고, 중계 도구 `tool_call`에 대상 도구의 인자(`{"path":"bench","pattern":"*",...}`, `{"command":"ls bench"}`)를 그대로 넣었다.
  - Hermes는 `tool_call requires 'calls'`, `'search_files' is a directly-listed tool ... Call it directly` 오류를 돌려줬다. 반복 실패 경고와 차단(steer)도 떴지만 모델이 형식을 고치지 못했다.
  - 13번 실패한 뒤 "The bench directory contains 3 untracked files."라는 근거 없는 답을 냈다.
  - 기록: `bench/results/mac/hermes/q2_tool_session.jsonl`, `q2_tool_hermes_errors.log`
  - 스파이크의 직접 호출 테스트(도구 1개, Ollama API 직접)에서는 4B가 도구 호출에 성공했다. 차이는 Hermes의 도구 19개와 중계 도구 구조다.
- 요청마다의 처리: prefix 캐시가 맞아(f_keep 0.95~0.98) 단계마다 새로 처리한 입력은 505~1,108토큰, prefill 3~6초였다. 시간 대부분은 생성(단계당 385~1,033토큰, 19~51초)이고, 그 대부분이 reasoning이다.
- 메모리(측정 중 `bench/results/mac/hermes/mem.csv`): 모델 7,647MiB GPU 100%, 사용 메모리 피크 14,830MB, 스왑 변화 없음(753MB 유지), 압력 최악 warn.

### 7.4 실제 요청 크기와 첫 응답 예상 시간

| 플랫폼 | 시스템 프롬프트 | 도구 스키마(19개) | 합계 | 토큰(추정) |
|---|---|---|---|---|
| cli | 18,266 B | 35,712 B | 53,978 B | **10,745 (실측, q1 첫 요청 `task.n_tokens`)** |
| discord | 15,297 B | 35,712 B | 51,009 B | 약 10,150 (cli 실측의 바이트당 토큰 비율 약 5.0 B/token으로 환산) |

- 도구 스키마가 전체의 약 2/3다. memory와 user profile은 아직 0 B다.
- 스파이크 prefill 속도(4B q8_0, 157.4 tok/s)로 계산한 첫 응답 prefill 예상: cli 10,745 / 157.4 ≈ **68초**, discord 약 10,150 / 157.4 ≈ **65초**.
- 실측 prefill은 31.1초(345 tok/s)로 예상의 절반이었다. 스파이크 값은 4만 7천 토큰 전체 평균이라, 컨텍스트가 짧은 첫 요청에서는 더 빠르다. 그래서 157.4 tok/s 기준은 보수적인 상한으로 쓴다.
- 첫 응답 전체는 로드 약 8초 + prefill 31초 + 생성 34초 = 실측 80초였다. 이후 단계는 prefix 캐시 덕분에 prefill이 3~6초로 줄고 생성 시간이 대부분을 차지한다.

### 7.5 운영 가능한 설정 찾기 (2026-12-14)

목적은 운영 가능한 설정을 찾는 것이다(정식 비교 실험은 3단계). 같은 도구 질문(q2)을 설정마다 3회 돌리고, 한 번에 변수 하나만 바꾼다.

- 질문: "현재 작업 폴더의 bench 디렉터리에 어떤 파일이 있는지 도구로 직접 확인해서 파일 이름 목록만 알려줘."
- 실행: `bench/hermes_q2_trials.py` → 회차마다 `bench/hermes_hang_check.sh`(멈춤 기준은 §7.3과 같음). 원자료는 `bench/results/mac/hermes/trials/trials.jsonl`, 서버 로그는 `bench/results/mac/hermes/ollama_serve_trials.log`.
- **도구 성공**: 오류가 아닌 도구 결과(`error`가 비어 있음)가 1개 이상이다. 괄호 안은 실패한 호출 수다.
- **답 판정**: 실행 시점의 `bench/` 최상위 파일 목록과 대조한다.
  - 정확: 빠짐 없이 나열했고, `results` 폴더 외에 다른 이름이 없다.
  - 부분: 빠짐은 없지만 다른 이름(하위 폴더 파일 등)도 나열했다.
  - 틀림: 빠진 파일이 있다.
- **reasoning 토큰(추정)**: Ollama의 OpenAI 호환 응답은 `reasoning_tokens`를 0으로 준다. 그래서 서버 로그의 출력 토큰을 reasoning, 답, 도구 인자의 글자 수 비율로 나눠 추정했다.
- **prefill**: 서버 로그의 `prompt eval time` 합계다. 회차가 바뀌어도 시스템 프롬프트가 같아서 서버의 prefix 캐시가 다음 회차에서 재사용된다. 그래서 1회차가 가장 크다.

#### 1단계: `tools.tool_search.enabled: off` (나머지는 §7.1 그대로)

- 도구 22개가 모두 직접 노출된다(기본 19개에 중계 뒤에 있던 도구 포함). `prompt-size`: 시스템 프롬프트 18,493 B, 도구 스키마 44,389 B. 첫 요청은 14,487토큰(§7.3의 10,745에서 증가).

| 회차 | 멈춤 | 도구 성공 | 호출 수(실패) | 호출한 도구 | 답 | LLM 요청 | 첫 요청 토큰 | 전체(s) | prefill(s) | 출력 토큰 | reasoning 토큰(추정) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 아니오 | 성공 | 2(1) | search_files, terminal | 정확 | 3 | 14,487 | 198 | 62.8 | 2,271 | 2,249 |
| 2 | 아니오 | 성공 | 2(1) | search_files, terminal | 정확 | 3 | 14,487 | 265 | 26.2 | 4,960 | 4,938 |
| 3 | 아니오 | 성공 | 1(0) | search_files | 부분(하위 폴더까지 나열) | 2 | 14,487 | 163 | 13.2 | 3,160 | 3,054 |

- **3회 모두 도구 결과를 받았고, 지어낸 답은 없었다.** §7.3에서는 13회 중 성공 0회였다.
- 실패한 호출 2건은 모두 `search_files`에 `pattern:"*"`를 넣어 ripgrep 정규식 오류(`(?:*)`)가 난 경우다. 모델이 바로 `terminal`의 `ls bench`로 바꿔 성공했다. 3회차는 `target:"files"`를 붙여 성공했지만, 하위 폴더 파일 43개까지 나열했다.
- 시간은 163~265초이고 대부분 생성(reasoning)이다. 출력 토큰의 약 97~99%가 reasoning으로 추정된다.
- **다음 단계 유지 판단**: tool_search 끔을 유지한다. 도구 호출 성공 0/13 → 3/3, 지어낸 답이 없어짐. 단, 첫 요청이 약 3,700토큰 늘었고 이것은 2단계에서 도구를 줄여 되돌린다.

#### 2단계: 1단계 + 툴셋을 `web`, `file`만 남김

- PLAN D5 기준으로 운영(cron)에 필요한 툴셋은 `web`과 study MCP다. study MCP는 1단계에서 만들기 때문에 아직 없다. **q2에 답하려면 파일 조회 도구가 필요해서, MCP 자리에 셸이 없는 `file` 툴셋을 임시로 남겼다.** MCP가 생기면 `file`을 빼고 MCP로 바꾼다.
- 적용: `cs-study tools disable browser terminal code_execution vision image_gen tts skills todo memory session_search connections clarify delegation cronjob computer_use mobile_device` (CLI 플랫폼).
- `prompt-size`(`bench/results/mac/hermes/prompt_size_step2.txt`): 시스템 프롬프트 12,078 B(skills 인덱스 0 B), 도구 스키마 6,981 B(6개). 1단계는 18,493 B + 44,389 B였다. **첫 요청은 14,487 → 4,035토큰**이 됐다.

| 회차 | 멈춤 | 도구 성공 | 호출 수(실패) | 호출한 도구 | 답 | LLM 요청 | 첫 요청 토큰 | 전체(s) | prefill(s) | 출력 토큰 | reasoning 토큰(추정) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 아니오 | 성공 | 2(1) | search_files, search_files | 부분(하위 폴더까지 나열) | 3 | 4,035 | 105 | 16.5 | 2,484 | 2,248 |
| 2 | 아니오 | 성공 | 2(1) | search_files, search_files | 부분(하위 폴더까지 나열) | 3 | 4,035 | 155 | 9.2 | 4,327 | 4,210 |
| 3 | 아니오 | 성공 | 2(1) | search_files, search_files | 부분(하위 폴더까지 나열) | 3 | 4,035 | 159 | 10.5 | 4,417 | 4,303 |

- 3회 모두 도구 결과를 받았고, 지어낸 답은 없었다. 매번 첫 `search_files`(`pattern:"*"`)가 정규식 오류로 실패한 뒤, 두 번째 호출에서 성공했다.
- **답은 3회 모두 "부분"이다.** `terminal`(`ls`)이 없어지자 `search_files`의 재귀 목록(하위 폴더 파일 포함)을 그대로 나열했다. 나열한 이름은 실제로 있는 파일이라 근거 없는 답은 아니다. 다만 질문이 뜻한 "bench 바로 아래 파일 목록"과는 다르다. 이것은 q2가 `ls` 성격의 질문이라 생긴 결과다. 운영에서는 이 도구 대신 MCP 도구를 쓴다.
- 시간은 105~159초(1단계 163~265초)다. prefill은 9~17초로 줄었고, 남은 시간 대부분은 reasoning 생성(출력 토큰의 약 90~97%)이다.
- **다음 단계 유지 판단**: 툴셋 축소를 유지한다. 첫 요청 토큰이 72% 줄고 시간도 짧아졌으며, 도구 성공률은 1단계와 같다(3/3). 3단계는 남은 시간의 대부분인 reasoning을 다룬다.

#### 3단계: 2단계 + reasoning 조정

**Hermes가 Ollama에 실제로 보내는 값** (#167031 관련)
- 확인 방법: Ollama를 `OLLAMA_DEBUG_LOG_REQUESTS=1`로 다시 띄워 요청 본문을 저장했다. 나머지 서버 설정은 같다. 짧은 질문을 세 방식으로 보냈다. 요약은 `bench/results/mac/hermes/reasoning_capture/request_fields.json`이고, 본문 원본(시스템 프롬프트 포함)은 임시 폴더라 확인 후 지웠다.

| Hermes 설정 | 요청에 들어간 값 | 짧은 질문의 결과 |
|---|---|---|
| 지정 안 함(1·2단계 상태) | `reasoning_effort: "medium"` | reasoning 1,434자, 답 "OK", 출력 170토큰 |
| `--reasoning none` | `reasoning_effort: "none"`, `think: false` | reasoning 0자. 그러나 **답 본문에 추론 문장이 그대로 들어감**("Okay, the user said ... OK"), 출력 85토큰 |
| `--reasoning low` | `reasoning_effort: "low"` | reasoning 1,276자, 답 "OK", 출력 159토큰 |

- 세 경우 모두 `options.num_ctx: 65536`이 함께 간다(§7.1 설정이 적용됨).
- **#167031에 적힌 대로, 지정하지 않으면 `medium`이 기본으로 간다.**
- **`qwen3:4b`는 Qwen3-4B-Thinking-2507이다**(`/api/show`의 `general.finetune: Thinking`, `general.version: 2507`). 생각을 끄는 스위치가 없는 thinking 전용 모델이다.
  - 그래서 `think: false`를 보내도 생각을 멈추지 않는다. Ollama가 생각 부분을 분리하지 않을 뿐이라 추론이 답 본문으로 흘러나온다.
  - `low`도 `medium`과 거의 같았다. 이 모델에는 노력 단계가 없는 것으로 보인다.

##### 3단계 첫 측정 (무효)

> **무효.** 질문 대상 `bench/`의 내용이 회차마다 바뀌었다(`bench/results/` 아래 결과 파일 증가). 그래서 답 판정을 회차끼리 비교할 수 없다. 또 같은 설정의 medium 대조 회차가 없었다. 기록은 지우지 않고 `bench/results/mac/hermes/trials/trials_s3_invalid.jsonl`(각 줄에 `invalid: true`와 이유)과 `trials/invalid_s3/`로 옮겼다. 위의 "Hermes가 Ollama에 실제로 보내는 값" 확인은 질문 대상과 무관하므로 유효하다.

**q2 3회: `--reasoning none`** (무효)

| 회차 | 멈춤 | 도구 성공 | 호출 수(실패) | 호출한 도구 | 답 | LLM 요청 | 첫 요청 토큰 | 전체(s) | prefill(s) | 출력 토큰 | reasoning 토큰(추정) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 아니오 | 성공 | 2(1) | search_files, search_files | 틀림 | 3 | 4,035 | 183 | 7.0 | 5,196 | 0 |
| 2 | 아니오 | 성공 | 2(1) | search_files, search_files | 틀림 | 3 | 4,035 | 252 | 17.2 | 6,549 | 0 |
| 3 | 아니오 | 성공 | 2(1) | search_files, search_files | 틀림 | 3 | 4,035 | 278 | 11.2 | 7,391 | 0 |

**q2 3회: `--reasoning low`** (무효)

| 회차 | 멈춤 | 도구 성공 | 호출 수(실패) | 호출한 도구 | 답 | LLM 요청 | 첫 요청 토큰 | 전체(s) | prefill(s) | 출력 토큰 | reasoning 토큰(추정) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 아니오 | 성공 | 2(1) | search_files, search_files | 틀림 | 3 | 4,035 | 184 | 11.7 | 4,781 | 4,647 |
| 2 | 아니오 | 성공 | 2(1) | search_files, search_files | 틀림 | 3 | 4,035 | 147 | 9.0 | 4,039 | 3,910 |
| 3 | 아니오 | 성공 | 2(1) | search_files, read_file | 정확 | 3 | 4,035 | 143 | 13.9 | 3,853 | 3,830 |

- **none**
  - 추론이 답 본문으로 나와 답 길이가 20,113~31,042자가 됐다. 출력 토큰은 5,196~7,391로 2단계(medium)보다 많고, 시간도 183~278초로 더 길다. reasoning 토큰(추정) 0은 분리된 reasoning이 없다는 뜻일 뿐이다.
  - 최종 목록에서는 최상위 파일 2~4개가 빠졌다.
- **low**
  - 시간 143~184초, 출력 3,853~4,781토큰으로 2단계(105~159초, 2,484~4,417토큰)와 비슷하거나 조금 많다.
  - 답은 정확 1회, 틀림 2회다. 틀린 2회는 하위 폴더 파일을 나열하다 최상위 파일이 빠졌다.
- **주의(혼동 요인)**
  - `bench/results/` 아래 파일이 회차마다 늘었다. 그래서 뒤 단계일수록 `search_files` 재귀 목록이 길어지고, 최상위 파일이 묻히기 쉽다.
  - 3단계의 "틀림"에는 이 영향이 섞여 있다. 2단계의 "부분"과 3단계의 "틀림" 차이를 reasoning 설정 탓으로만 볼 수는 없다.
  - 3단계에서 확실히 말할 수 있는 것은 출력 토큰과 시간이 줄지 않았다는 점이다.
- (무효가 된 판단) reasoning은 지정하지 않음(medium)으로 되돌린다. 확정 판단은 아래 재측정에 있다.

##### 3단계 재측정 (고정 테스트 폴더)

- 질문 대상을 내용이 바뀌지 않는 `bench/fixtures/q2_listing/`으로 바꿨다. 최상위 파일 6개(`db_btree.md`, `helper.py`, `net_tcp.md`, `os_process.md`, `quiz_001.json`, `scores.csv`)와 하위 폴더 `archive/`(파일 2개)가 있다.
  - 정확: 최상위 파일 6개만 나열(폴더 이름 `archive`는 허용)
  - 부분: `archive/` 안의 파일까지 나열
- 같은 서버 세션에서 기록하지 않는 준비 질문을 1회 보낸 뒤 medium → none → low 순서로 각 3회 돌렸다. 설정은 2단계 그대로다(tool_search 끔, 툴셋 `web`·`file`).
- 서버 로그는 `bench/results/mac/hermes/ollama_serve_s3b.log`, 메모리는 `mem_s3b.csv`.

**medium (지정 안 함)**

| 회차 | 멈춤 | 도구 성공 | 호출 수(실패) | 호출한 도구 | 답 | LLM 요청 | 첫 요청 토큰 | 전체(s) | prefill(s) | 출력 토큰 | reasoning 토큰(추정) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 아니오 | 성공 | 1(0) | search_files | 부분(하위 폴더까지 나열) | 2 | 4,039 | 101 | 3.3 | 2,991 | 2,968 |
| 2 | 아니오 | 성공 | 2(1) | search_files, search_files | 부분(하위 폴더까지 나열) | 3 | 4,039 | 121 | 5.1 | 3,482 | 3,454 |
| 3 | 예 | 성공 | 2(1) | search_files, search_files | 틀림 | 3 | 4,039 | 606 | 4.7 | 1,810 | 1,787 |

**none (`--reasoning none`)**

| 회차 | 멈춤 | 도구 성공 | 호출 수(실패) | 호출한 도구 | 답 | LLM 요청 | 첫 요청 토큰 | 전체(s) | prefill(s) | 출력 토큰 | reasoning 토큰(추정) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 아니오 | 성공 | 1(0) | search_files | 부분(하위 폴더까지 나열) | 2 | 4,039 | 145 | 4.0 | 4,064 | 0 |
| 2 | 아니오 | 성공 | 2(1) | search_files, search_files | 부분(하위 폴더까지 나열) | 3 | 4,039 | 181 | 13.9 | 4,955 | 0 |
| 3 | 아니오 | 성공 | 2(1) | search_files, search_files | 부분(하위 폴더까지 나열) | 3 | 4,039 | 173 | 11.2 | 4,792 | 0 |

**low (`--reasoning low`)**

| 회차 | 멈춤 | 도구 성공 | 호출 수(실패) | 호출한 도구 | 답 | LLM 요청 | 첫 요청 토큰 | 전체(s) | prefill(s) | 출력 토큰 | reasoning 토큰(추정) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 아니오 | 성공 | 2(1) | search_files, search_files | 부분(하위 폴더까지 나열) | 3 | 4,039 | 268 | 19.8 | 7,120 | 7,091 |
| 2 | 아니오 | 성공 | 1(0) | read_file | 정확 | 2 | 4,039 | 62 | 5.5 | 1,663 | 1,650 |
| 3 | 아니오 | 성공 | 1(0) | search_files | 부분(하위 폴더까지 나열) | 2 | 4,039 | 99 | 6.2 | 2,804 | 2,780 |

- **medium 3회차는 멈춤이 아니라 생성 폭주다. 600초 상한에 걸려 중단됐다.**
  - 두 번째 도구 호출로 정답 목록(9개)을 받은 뒤, 다음 요청 하나에서 모델이 답을 끝내지 않고 8분 50초 동안 약 25 tok/s로 13,212토큰을 계속 생성했다(서버 로그 `n_gen = 13212`, 작업 취소로 종료).
  - 표의 출력 토큰(1,810)은 완료된 요청만 센 값이라 이 13,212토큰이 빠져 있다.
  - Hermes는 custom 엔드포인트에 출력 상한(`max_tokens`)을 보내지 않는다. 반복 감지는 약 130,000자부터 동작한다(`integrations/providers.md`). 그래서 이 정도의 폭주는 막지 못한다.
  - 기록: `trials/s3b_reasoning_medium_r3_ollama_serve.log`, `trials/s3b_reasoning_medium_r3_hermes_logs/`
- **none**: 3회 모두 추론이 답 본문으로 나와 답 길이가 16,950~21,049자였다. 목록 자체는 하위 폴더 파일까지 포함한 "부분"이다. 시간은 145~181초로 medium의 정상 회차(101~121초)보다 길다.
- **low**: 63~268초, 출력 1,663~7,120토큰으로 편차가 크다. 정확 1회, 부분 2회.
- 도구 호출은 9회 모두 성공했다. 답에 없는 파일을 지어낸 경우는 없었다.
- 세 설정 모두 "부분"이 많은 이유는 `search_files`가 하위 폴더까지 재귀로 나열하기 때문이다(2단계와 같음).
- **멈춤 판정 보완**
  - 이번에 확인해 보니 `sample_mem.sh`가 1초마다 부르는 `GET /api/ps`가 서버 로그에 계속 기록된다. 그래서 "서버 로그 180초 정지" 조건은 지금까지 실제로는 걸릴 수 없었고, 600초 상한만 동작했다.
  - 지금까지의 판정은 그대로 유효하다. 모든 회차에서 서버가 실제로 요청을 처리하고 있었다(prefill·생성 진행 로그 확인).
  - `bench/hermes_hang_check.sh`는 `/api/ps` 줄을 빼고 세도록 고쳤다.
- **reasoning 확정 근거**: 지정 안 함(medium)으로 확정한다. none은 답 본문 오염과 지연으로 제외했다. low는 3회로는 medium과 시간·정확도 차이가 구별되지 않았다(범위가 겹침). 생성 폭주는 reasoning 값이 아니라 출력 상한으로 다뤄야 한다.

#### 메모리 (1~3단계 첫 측정, `bench/results/mac/hermes/mem_trials.csv`. 재측정은 아래 추가)

- 모델 7,647MiB, GPU 100%. 사용 메모리 피크 14,940MB.
- **스왑이 407MB에서 시작해 최대 6,371MB까지 늘었다.** critical 압력 샘플이 1개(21:50:11) 있었다.
- 측정 중 Mattermost가 새로 실행되어 있었다. Claude Code와 Chrome도 계속 실행 중이었다.
- 스파이크(§5)와 달리 이 측정에는 스왑 자동 중단 기준을 두지 않았다. 멈춤 기준만 적용했다.
- 이 상태(다른 앱 실행 중)에서 4B q8_0 운영은 스왑을 크게 쓴다. R1 3순위(운영 시간대에 다른 앱 종료)가 실제로 필요할 수 있다.
- **3단계 재측정**(`mem_s3b.csv`): 사용 메모리 피크 15,018MB, 스왑 1,055MB에서 최대 6,411MB, critical 샘플 2개. 앱 구성은 첫 측정과 같았다(Chrome, KakaoTalk, Mattermost, Claude 실행 중). 같은 결론이다.

#### 운영 설정 (reasoning까지 확정, 2026-12-14)

| 항목 | 후보 값 | 근거 |
|---|---|---|
| 모델 | `qwen3:4b`(Qwen3-4B-Thinking-2507), KV q8_0, flash attention, 65,536 | §6 결정 그대로 |
| Hermes `model` | `context_length: 65536`, `ollama_num_ctx: 65536` | 빼면 262K를 요청함(§7.1) |
| `tools.tool_search.enabled` | `off` | 켜면 도구 호출 0/13 성공, 끄면 3/3(1단계) |
| 툴셋 | `web` + study MCP (MCP 전까지 임시로 `file`) | 첫 요청 14,487 → 4,035토큰, 시간 단축(2단계). PLAN D5와 같음 |
| reasoning | 지정 안 함(`medium`) **확정** | none은 답 오염과 지연, low는 3회로 medium과 구별 안 됨(3단계 재측정) |

- **남은 문제와 다음 후보**
  - 단계당 시간의 대부분은 thinking 전용 모델의 reasoning 생성이다(q2 한 번에 약 2,500~4,400토큰, 100~160초).
  - non-thinking 모델(Qwen3-4B-Instruct-2507) 비교는 PLAN.md §5.1(3단계 측정)에 비교 모델 후보로 넣었다.
  - **생성 폭주(3단계 재측정 medium 3회차, 13,212토큰)에 대한 출력 상한이 없다.** Hermes는 custom 엔드포인트에 `max_tokens`를 보내지 않는다. 후보는 Ollama 쪽 상한(Modelfile `PARAMETER num_predict`)이다. 값과 적용 방법은 확인 필요다. cron 작업에는 실행 시간 상한도 함께 둔다.
  - cron 한 번에 LLM 요청이 몇 번인지에 따라 1회 실행이 수 분이 걸릴 수 있다. 2단계 cron 시간 예산에 반영한다.
- `search_files`에 `pattern:"*"`를 넣으면 정규식 오류가 난다(전 단계 공통). 운영에서는 `file` 툴셋을 쓰지 않으므로 MCP 도구 설명을 명확히 쓰는 것으로 대응한다.
- Hermes CLI 실행 중 Hermes가 자동으로 띄운 gateway 프로세스(`--sessions-only --idle-exit`, default 프로필)가 측정 뒤에도 남아 있었다(RSS 약 180MB). 유휴 시 스스로 종료하는 설정이라 그대로 두었다.

### 7.6 출력 상한 (2026-12-15)

- 전용 모델 `qwen3-4b-cs`를 `ollama/Modelfile.qwen3-4b-cs`로 만들었다. `FROM qwen3:4b`, `num_ctx 65536`, `num_predict 8192`이고, 템플릿과 샘플링 기본값은 그대로 물려받는다.
- **`num_predict` 8192의 근거**
  - `num_predict`는 요청 하나의 출력 상한이고, thinking 모델에서는 reasoning 토큰도 포함한다.
  - 0단계 Hermes 실행에서 완료된 요청 75개의 출력 토큰(서버 로그 `eval time`)은 최대 5,598, 로그별 p95 2,911 이하, p50 809~1,160이었다.
  - 폭주한 요청은 13,212토큰 이상이었다.
  - 8192는 정상 최대치보다 약 46% 여유가 있다. 폭주는 약 20~25 tok/s 기준 5.5~7분 안에 끊는다.
- `cs-study` 프로필의 `model.default`를 `qwen3-4b-cs`로 바꿨다(나머지 `model` 키는 그대로).
- **정상 답 확인 (q2 1회, 고정 폴더)**: 멈춤 없음, 도구 성공, 166초. 요청별 출력은 1,206, 889토큰으로 상한에 걸리지 않았다. 답 판정은 이전과 같은 "부분"(하위 폴더까지 나열)이다.
- **상한에 걸렸을 때 Hermes에서 보이는 모습**
  - 확인 방법: `num_predict 300`인 임시 모델(`qwen3-4b-cs-cuttest`)로 간단한 질문을 보냈다. 확인 후 모델은 삭제했다.
  - 1번째 요청이 정확히 300토큰에서 끊겼다(`finish_reason=length`).
  - Hermes는 이것을 오류로 내지 않고 `API call #1 truncated: finish_reason=length out=300 cap=None`을 로그에 남긴 뒤 **스스로 이어 쓰기 요청을 다시 보냈다.**
  - 2번째 요청은 상한 300을 넘는 1,741토큰을 생성하고 정상 종료(`finish_reason=stop`)했다.
  - 최종 답에는 reasoning 문장이 답 본문에 섞여 나왔다(응답 길이 8,844자). 세션 기록에는 사용자 질문이 두 번 이어 붙어 저장됐다(`Repaired 1 message-alternation violations`).
  - 즉 사용자에게는 오류가 아니라 **추론이 섞인 긴 답**으로 보인다.
  - 2번째 요청이 300을 넘은 이유는 확인 필요다. Hermes가 이어 쓰기 때 출력 상한을 따로 보내 `num_predict`를 덮어쓴 것으로 추정한다(`agent/turn_truncation.py`의 이어 쓰기·`max_tokens` 상향 로직).
  - 기록: `bench/results/mac/hermes/cuttest/`
- **결론**
  - `num_predict`는 요청 하나의 폭주는 끊지만, Hermes의 이어 쓰기(최대 4회) 때문에 한 턴 전체의 상한은 되지 않는다.
  - cron 작업에는 실행 시간 상한을 따로 둔다(2단계에서 설정).

## 8. Docker와 SearXNG (2026-12-15)

### 8.1 환경

| 항목 | 값 |
|---|---|
| Docker Desktop | 4.26.1 (Engine 24.0.7) |
| Docker VM 메모리 | 측정 시점 15.6 GiB(`docker info`의 `MemTotal` 16,758,542,336 바이트). 이후 제한 적용(2026-12-15): **4.08 GiB**(아래 8.2) |
| SearXNG 이미지 | `searxng/searxng:2026.12.12-24d2ed53d`(측정 당시 `latest`와 같은 이미지, `sha256:c4fbafcb…`) |
| 컨테이너 설정 | `compose.yaml`: `127.0.0.1:8888` → 8080, `mem_limit: 512m`, `/healthz` 헬스체크(30초 간격), 설정 파일은 읽기 전용 마운트 |
| 비밀값 | `server.secret_key`는 `settings.yml`에 두지 않는다. `.env`의 `SEARXNG_SECRET`을 환경변수로 넣는다(SearXNG `settings_defaults.py`가 `SEARXNG_SECRET`을 읽음). `.env`는 커밋 제외, 권한 600 |

### 8.2 Docker Desktop 메모리 4GB 제한 확인 방법

1. 현재 값 확인: `docker info --format '{{.MemTotal}}'`
   - 4GB로 제한되면 약 4,1xx,xxx,xxx 바이트(약 3.8~3.9 GiB)가 나온다. VM 커널 예약분만큼 4GiB보다 조금 작다.
2. 변경(사용자가 직접): Docker Desktop → Settings → Resources → Advanced → Memory limit을 4 GB로 → Apply & restart
3. 변경 뒤 1번을 다시 실행해 값이 바뀌었는지 확인하고, `docker compose up -d`로 SearXNG가 다시 healthy가 되는지 본다.

**적용 결과 (2026-12-15)**

| 항목 | 값 |
|---|---|
| Docker Desktop 설정(`settings-store.json`) | `memoryMiB: 4352`(4.25 GiB), `swapMiB: 4096`, `cpus: 10` |
| `docker info` `MemTotal` | 4,376,485,888 바이트 = **4.08 GiB** (이전 15.6 GiB) |
| SearXNG | 재시작 후 healthy, JSON 검색 결과 28건, 146 MiB / 512 MiB |

- 설정값이 4096 MiB가 아니라 4352 MiB다. 위 1번의 예상(약 3.8~3.9 GiB)은 4096 MiB 기준이었다. 예산 계산은 PLAN 목표인 **4 GiB**로 하고, 실제 VM 상한은 4.08 GiB로 기록한다.
- 변경 직후 Docker 데몬이 응답하지 않았다(`docker info`가 끝나지 않음, 이후 `Cannot connect to the Docker daemon`). Docker Desktop을 종료(`osascript quit`, 30초 안에 종료됨)하고 다시 실행하니 약 10초 뒤 응답했다.

### 8.3 JSON API와 엔진

- `curl "http://127.0.0.1:8888/search?q=process+vs+thread&format=json"` → 결과 25건(duckduckgo, google cse). 헬스체크 healthy.
- 처음 기동 때 `wikipedia`, `wikidata` 엔진이 `general.contact_url`(`SEARXNG_CONTACT_URL`)이 없어 등록되지 않았다. 이 값은 Wikimedia API 요청에 연락처로 붙는다.
- **켬(같은 날)**: `searxng/settings.yml`의 `general.contact_url`에 이메일 대신 이 저장소 URL(`https://github.com/eonpark/cs_study_agent`)을 넣었다. 재기동 뒤 두 엔진 오류가 사라졌다. 남은 등록 실패(`ahmia`, `torch`)는 Tor 검색 엔진이라 무관하다.
- CS 검색어 3개 확인(`bench/results/mac/searxng/wikipedia_engine_check.txt`)

| 검색어 | 결과 | Wikipedia 문서 | wikidata 정보상자 |
|---|---|---|---|
| `deadlock` | 20 | wikipedia 엔진 결과 1위(`en.wikipedia.org/wiki/Deadlock`) | 있음 |
| `Completely Fair Scheduler` | 20 | 1위·5위가 Wikipedia(google cse 경유) | 있음(Wikipedia 링크 포함) |
| `B-tree` | 20 | 10위가 Wikipedia(google cse 경유) | 있음(Wikipedia 링크 포함) |

  - 세 검색어 모두 결과에 Wikipedia가 섞여 나왔다. 다만 wikipedia 엔진 자체 결과는 `deadlock` 1건이다. 나머지 둘은 google cse가 돌려준 Wikipedia URL과 wikidata 정보상자다. wikipedia 엔진은 제목이 정확히 맞는 문서 1건만 돌려준다.
  - JSON 응답의 `infoboxes`는 Hermes가 쓰지 않는다(`results`만 사용). Hermes 쪽에서 보이는 것은 결과 목록의 Wikipedia URL이다.
  - 이번 측정 중 duckduckgo는 `CAPTCHA`로 응답하지 않았다(`unresponsive_engines`). 검색 엔진 구성이 회차마다 달라질 수 있다는 뜻이다.

### 8.4 Hermes 연결

- 설정 키(PLAN 부록 1번 확인 완료)
  - 검색: `web.search_backend`
  - 추출: `web.extract_backend`
  - SearXNG 주소: `.env`의 `SEARXNG_URL`
  - 근거: Hermes v1.0.3 `user-guide/features/web-search.md` "Pair SearXNG with an extract provider"
- `cs-study` 프로필
  - `web.search_backend: searxng`, 프로필 `.env`에 `SEARXNG_URL=http://127.0.0.1:8888`
  - `extract_backend`는 비워 뒀다. PLAN 결정(SearXNG + 키 없는 추출)대로 추출은 키 없는 공용 추출 서비스 순환을 쓴다.
  - 처음에는 `web.keyless_fallback`, `web.keyless_rescue`가 기본값(true)이라, SearXNG가 실패하면 외부 키 없는 서비스로 넘어갈 수 있었다. 그래서 아래처럼 로그로 SearXNG 사용을 확인했다. 이후 `keyless_fallback`을 껐다(§8.6).
- **web_search 1회 호출 성공**
  - 질문 "web_search 도구로 'Linux CFS scheduler'를 검색해서 결과 제목 3개와 URL만 알려줘."
  - 결과: 도구 호출 `web_search {"query":"Linux CFS scheduler","limit":3}`, 도구 0.94초, 전체 57초
  - 답: Wikipedia CFS 문서와 커널 문서 2건의 제목과 URL
  - Hermes `agent.log`: `Web search via searxng: 'Linux CFS scheduler' (limit: 3)`, `SearXNG search 'Linux CFS scheduler': 10 results (from 27 raw, limit 10)`
  - 기록: `bench/results/mac/searxng/hermes_web_search_evidence.txt`, `hermes_web_search_answer.txt`

### 8.5 메모리 실측 (`docker stats`, `bench/results/mac/searxng/docker_stats.csv`)

| 구간 | 샘플 | 컨테이너 메모리 (MiB) | CPU 최대 |
|---|---|---|---|
| 유휴(30초) | 10 | 125.1 | 0.9% |
| 검색 10건 연속 | 2 | 126.1~126.7 | 15.9% |
| 직후(15초) | 5 | 126.2 | 0.8% |

- `mem_limit` 512MiB의 약 25%다. 검색 부하에도 거의 늘지 않았다.
- 맥 쪽 Docker 프로세스 RSS: VM 프로세스(`com.apple.Virtualization.VirtualMachine`) 약 601MB, Docker 관련 프로세스 합계 약 749MB.
- VM 메모리 한도(측정 당시 15.6 GiB, 이후 4.08 GiB로 제한)와 별개로, 실제 점유는 VM 안에서 쓰는 만큼만 늘어난다. 4GB 제한은 상한을 묶는 설정이다.
- 운영 예산(PLAN: Docker 전체 4GB 이내)에서 SearXNG는 약 0.13 GiB를 쓴다. 남은 몫은 1단계 `study-mcp`가 쓴다.

### 8.6 `web.keyless_fallback` 끄기 (2026-12-15)

- **이유**: SearXNG가 실패할 때 외부 키 없는 서비스(Exa, Parallel, Firecrawl, Keenable)로 조용히 넘어가면 두 가지 문제가 생긴다.
  - 측정 조건이 회차마다 달라진다.
  - 검색어가 외부로 나간다.
- **설정**: `cs-study config set web.keyless_fallback false`
  - `web.keyless_rescue`(지정 백엔드 실패 시 그 호출만 키 없는 서비스로 재시도)는 설정값이 true로 남아 있다. Hermes 기본 설정 주석에 "keyless_fallback이 false면 꺼진다"고 되어 있고, 아래 실패 회차에서 재시도 로그가 없었다.
- **결과** (`bench/results/mac/searxng/fallback_off_*.out`, `fallback_off_evidence.txt`)

| 회차 | 조건 | 도구 결과 | 사용자에게 보인 답 | 전체 시간 |
|---|---|---|---|---|
| 1 | SearXNG 실행 중, `web_search` 'deadlock' | 성공. `Web search via searxng`, 10건 | Wikipedia `Deadlock` 문서 등 제목·URL 2개 | 39초 |
| 2 | SearXNG 정지(`docker compose stop searxng`), `web_search` 'B-tree' | **0.05초 만에 실패**. `SearXNG request error: [Errno 61] Connection refused` → `{"success": false, "error": "Could not reach SearXNG at http://127.0.0.1:8888: ..."}` | "Web search failed: SearXNG at 127.0.0.1:8888 is not running. Start SearXNG with `docker-compose up -d` ..." | 49초 |
| 3 | SearXNG 실행 중, `web_extract` Wikipedia URL | **실패**. "SearXNG is a search-only backend and cannot extract URL content. Set web.extract_backend to ..." | 추출 백엔드를 지정하라는 안내 | 73초 |

- 실패는 조용하지 않았다. 도구가 `success: false`를 돌려줬고, 모델도 지어낸 결과 없이 실패를 그대로 전했다. 세 회차 구간의 `agent.log`에 `keyless`나 `rescue` 줄은 0건이었다(외부로 넘어간 흔적 없음).
- **영향: `web_extract`가 이제 동작하지 않는다.** PLAN의 "SearXNG 검색 + 키 없는 추출" 구성에서, 추출이 키 없는 서비스 순환에 기대고 있었기 때문이다. 추출이 필요하면 다음 중 하나를 정해야 한다(결정 필요).
  - `web.extract_backend`를 지정한다. 키가 있는 서비스를 쓰거나, 해당 서비스의 무료 등급을 `web.provider_tier`로 고정한다. 이 경우 추출할 URL은 외부로 나간다.
  - 추출 없이 검색 결과 요약(snippet)만 쓴다.


## 9. Discord 연결 (2026-12-15)

### 9.1 설정과 gateway 구조

- 비밀값은 `~/.hermes/profiles/cs-study/.env`에만 둔다: `DISCORD_BOT_TOKEN`, `DISCORD_ALLOWED_USERS`(숫자 사용자 ID 1개), `DISCORD_HOME_CHANNEL`(채널 ID). 키 이름은 Hermes 문서 `user-guide/messaging/discord.md`와 같다.
- Developer Portal
  - Privileged Intents: Message Content, Server Members(둘 다 문서상 필수)
  - 권한: View Channels, Send Messages, Embed Links, Attach Files, Read Message History(최소), Create Public Threads, Send Messages in Threads, Add Reactions(권장)
- **gateway는 호스트당 하나다(Hermes v1.0.3).**
  - `cs-study gateway run`은 "Profile 'cs-study' does not get a gateway of its own"으로 거부된다.
  - 기본 프로필에서 띄운 `hermes gateway run`이 `profiles/` 아래 모든 프로필을 한 프로세스에서 처리한다(multiplexing, 기본값). 로그: `✓ discord connected (profile: cs-study)`, `Cron scheduler will tick 2 profile(s): ['default', 'cs-study']`
  - 이번에는 서비스로 등록하지 않고 백그라운드 프로세스로만 띄웠다. 상시 실행(launchd) 방식은 2단계에서 정한다(PLAN 2단계).
  - 기본 프로필에는 Discord 토큰과 cron 작업이 없다. 기본 프로필의 모델 설정은 외부 API 모델이라, 기본 프로필로 들어오는 메시지가 생기지 않게 한다.
- 처음 시작할 때 Discord용 Python 패키지가 자동 설치됐다(`Platform 'Discord' dependencies missing — attempting install...`, 약 8초). Opus 코덱이 없어 음성 재생은 꺼진다(이 프로젝트에서는 쓰지 않음).
- 허용되지 않은 사용자: 문서 근거로만 확인했다. 처리 순서의 1단계가 `DISCORD_ALLOWED_USERS` 확인이다. 허용 목록, 승인된 페어링, `DISCORD_ALLOW_ALL_USERS`/`GATEWAY_ALLOW_ALL_USERS`(기본 false) 중 하나에 해당하지 않으면 거부된다(`discord.md` "Discord Gateway Model", 환경변수 표).

### 9.2 연결 결과와 걸린 시간

| 항목 | 결과 | 시간 |
|---|---|---|
| gateway 시작 → Discord 연결(첫 실행) | `Connected as csbot#2731` | 약 13초(패키지 설치 8초 포함) |
| gateway 재시작 → Discord 연결 | 같음 | 약 5초(시작 로그 기준), 프로세스 실행부터 약 10초 |
| 홈 채널 테스트 메시지(`cs-study send --to discord`) | `success: true`, 사용자 수신 확인 | 3.2초 |
| 멘션 질문 답장 | 수신(아래 9.3) | 236초, 338초 |
| 멘션 질문 답장(툴셋 축소 후, 한국어) | 수신(아래 9.6) | 40.1초 |

- 홈 채널 첫 시도는 `404 Unknown Channel`로 실패했다. `DISCORD_HOME_CHANNEL`에 채널 ID가 아니라 서버(길드) ID가 들어 있었다(`docs/troubleshooting.md` 5번).
- 근거: `bench/results/mac/discord/discord_test_evidence.txt`

### 9.3 멘션 테스트 응답 시간

두 질문이 17초 간격으로 들어왔다. Ollama는 한 번에 요청 하나만 처리하므로(`OLLAMA_NUM_PARALLEL=1`) 뒤 요청은 앞 요청이 끝날 때까지 기다렸다. 생각 토큰은 세션에 저장된 reasoning 텍스트를 같은 모델 토크나이저로 센 값이다(Ollama `raw` 프롬프트의 `prompt_eval_count`).

| 질문 | 요청 | 대기 | 입력(새로 처리 / 전체) | prefill | 생각 토큰 | 본문 토큰 | 생성(토큰, 시간, 속도) | Discord까지 |
|---|---|---|---|---|---|---|---|---|
| "프로세스와 스레드의 차이를 두 문장으로 설명해 줘." | #1 | 약 86초 | 11,633 / 15,066 | 41.9초 | 2,335 | 39 | 2,377, 106.8초, 22.2 tok/s | **235.9초** |
| "답좀" | #1 | 0 | 15,010 / 15,011 | 51.5초 | 1,140 | 0(도구 호출 20) | 1,176, 51.1초, 23.0 tok/s | |
| | `clarify` 대기 | | | | | | 90.7초(시간 초과) | |
| | #2 | 약 59초 | 1,248 / 16,258 | 7.4초 | 1,567 | 9 | 1,579, 72.7초, 21.7 tok/s | **338.4초** |

- 시간의 대부분은 **생각 토큰 생성**이다. 두 문장 답(본문 39토큰)에 생각 2,335토큰, 생성 107초가 걸렸다.
- **입력이 CLI보다 약 3.7배 크다**(CLI 4,108토큰 → Discord 15,011토큰). 원인은 플랫폼별 툴셋이다. §7.5에서 줄인 툴셋(web, file)은 `cli` 플랫폼에만 적용됐다. `discord` 플랫폼에는 기본값 18개(`terminal`, `browser`, `computer_use`, `code_execution`, `delegation`, `cronjob` 등)가 켜져 있다(`cs-study tools list --platform discord`). 그래서 첫 요청 prefill이 약 50초다.
- 대화형 응답 시간 개선은 3단계에서 한다(PLAN §5.1 Instruct-2507 비교 목적에 추가). Discord 플랫폼 툴셋은 보안 문제라 이번 단계에서 바로 줄였다(§9.6).
- 덧붙여 응답 직후 Hermes가 세션 제목 생성 요청을 같은 Ollama로 보낸다. 앞 요청이 처리 중이라 30초 제한에 걸려 실패했다(`Title generation failed: Request timed out`, Ollama 로그의 `500 | 29.99s`). 답장에는 영향이 없다.

### 9.4 `clarify` 동작 ("답좀")

- 모델이 첫 요청에서 `clarify` 도구를 불렀다: `{"questions":[{"question":"What specific question or task would you like help with?"}]}`
- gateway가 Discord에 확인 카드를 1건 보냈고, 90초(`agent.clarify_timeout` 기본값) 동안 답을 기다렸다. 답이 없어 `"outcome": "timed_out"`이 모델에 돌아갔다.
- 모델은 두 번째 요청에서 본문으로 같은 질문("What specific task would you like help with?")을 다시 보냈다.
- **"Hermes needs your input"이 두 번 보인 이유**
  - 로그상 `clarify` 호출과 카드 전송은 1건이다.
  - Hermes Discord 어댑터(`plugins/platforms/discord/adapter.py` `send_clarify`)는 카드 한 건에 같은 제목을 두 번 넣는다. 메시지 본문 첫 줄 `❓ **Hermes needs your input**`과 임베드 제목 `❓ Hermes needs your input`이다. 그래서 메시지 한 건 안에 제목이 두 번 보인다.
  - 따라서 사용자가 받은 것은 (1) 제목이 두 번 들어간 확인 카드 1건과 (2) 90초 뒤 본문으로 다시 물은 답장 1건이다. Discord 화면에서도 카드 한 장 안에 제목이 두 번 보인 것으로 확인했다(사용자 확인).
- cron에서는 `clarify`가 항상 꺼진다(Hermes `cron/scheduler.py`). 그래도 작업 정의에서 명시적으로 빼고, 스킬에 "되묻지 말고 진행"을 넣는다(PLAN 2단계).

### 9.5 한국어 응답

- 첫 테스트 답은 영어였다. 질문은 한국어였지만 Hermes 기본 정체성 문서(`SOUL.md`)에 언어 지시가 없었다.
- 대응: Hermes의 정식 방법인 프로필 `SOUL.md`(시스템 프롬프트 1번 자리, `user-guide/features/personality.md`, `configuration.mdx` "Context Files")에 "항상 한국어로 답한다"는 `## Language` 절을 추가했다.
  - 기본 문구는 그대로 두고 덧붙였다. 저장소 사본: `hermes/cs-study/SOUL.md`
  - `display.language`는 Hermes가 내보내는 고정 문구(승인 안내 등)만 번역하고, 모델 답의 언어는 바꾸지 않는다.
- CLI 확인(같은 질문, 1회): 한국어로 답했다. 31초. `bench/results/mac/discord/cli_korean_check.out`
- Discord 확인(1회, §9.6의 도구 축소 후): 한국어로 답했다. 질문은 "멀티 프로세스와 멀티스레드의 차이를 두 문장으로 설명해 줘."로 9.3의 질문과 표현이 조금 다르다.
  - 답: "멀티 프로세스는 각 프로세스가 독립적인 메모리 공간을 가지며, 프로세스 간 통신이 복잡합니다. 멀티스레드는 같은 프로세스 내에서 여러 스레드가 공유 메모리 공간을 사용하여 병렬 처리를 효율적으로 수행할 수 있습니다."
  - 시간과 토큰은 §9.6 표

### 9.6 Discord 툴셋 축소 (보안, 2026-12-15)

- 문제: §7.5에서 줄인 툴셋은 `cli` 플랫폼에만 적용됐다. Discord에는 기본 툴셋 18개가 켜져 있어, 허용된 사용자라도 채팅으로 `terminal`, `computer_use`, `code_execution`, `browser`, `delegation`, `cronjob` 등을 부를 수 있었다(`docs/troubleshooting.md` 6번).
- 대응: Discord에는 `web`만 남겼다. `file`도 뺐다. study MCP는 2단계에서 추가한다(1단계에서 `[web, no_mcp]`로 바꿈, `01-study-mcp.md` §4).
  - `cs-study tools disable --platform discord <web 외 17개>` → 프로필 `config.yaml`의 `platform_toolsets.discord: [web]`
  - 확인: `cs-study tools list --platform discord`에서 `web`만 enabled
- 프롬프트 크기(`cs-study prompt-size --platform discord --json`, 바이트 기준)

| | 시스템 프롬프트 | 도구 스키마 | 합계 |
|---|---|---|---|
| 축소 전 | 15,824 B | 21개, 43,472 B | 59,296 B |
| 축소 후 | 9,368 B | 2개, 1,879 B | **11,247 B (−81%)** |
| 참고: CLI(file, web) | 12,644 B | 6,981 B | 19,625 B |

- 실제 Discord 요청의 입력 토큰(Hermes `API call` 로그의 `in=`, Ollama `task.n_tokens`)

| | 입력 토큰 | prefill | 생각 토큰 | 본문 토큰 | 생성(토큰, 시간, 속도) | Discord까지 |
|---|---|---|---|---|---|---|
| 축소 전(9.3, 첫 질문) | 15,066(대기 포함, 새로 처리 11,633) | 41.9초 | 2,335 | 39 | 2,377, 106.8초, 22.2 tok/s | 235.9초 |
| 축소 후(9.5 한국어 확인) | **2,834 (−81%)** | **8.0초** | 약 1,140 | 80 | 1,222, 31.0초, 39.4 tok/s | **40.1초** |

- 입력이 15,011토큰("답좀" 첫 요청, 대화 기록 없음)에서 2,834토큰으로 약 81% 줄었다. CLI(file, web) 4,108토큰보다도 작다.
- gateway에서 축소가 적용됐다는 근거
  - gateway 시작 로그에는 프로필별 도구 목록이 나오지 않는다. 시작 로그의 `19 tool schema(s) materialized`는 기본 프로필의 사전 준비 단계라 근거가 되지 않는다.
  - 대신 실제 요청의 입력 크기가 축소 후 `prompt-size`(web만)와 맞고, 축소 전 15K와는 크게 다르다. 이번 답장은 도구를 부르지 않았다(`tool_calls` 0, `tool_turns=0`).
- 같은 4B 모델인데 생성 속도가 22 → 39 tok/s로 올랐다. 생성 중 참조하는 컨텍스트(KV 캐시)가 15K → 3K로 줄어든 영향으로 본다. 대기 없이 바로 처리된 점도 차이다.
- 근거: `bench/results/mac/discord/prompt_size_discord_before.json`, `prompt_size_discord_after.json`, `prompt_size_cli_now.json`, `discord_test_evidence.txt`(마지막 절)
