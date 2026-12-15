#!/usr/bin/env bash
# GitHub Actions CI를 로컬에서 최대한 비슷하게 돌린다.
#
# - 커밋된 내용만 깨끗한 클론으로 가져온다(.env, 커밋 안 한 파일, 로컬 설정이 없는 상태).
# - .github/workflows/ci.yml의 모든 job에 있는 run: 단계를 그대로, 빈 환경변수로 실행한다.
#   GitHub 기본 셸과 같은 bash --noprofile --norc -eo pipefail을 쓴다.
# - actionlint가 설치되어 있으면 워크플로 파일 자체(문법, 식, 컨텍스트)도 검사한다.
#   run: 단계 실행만으로는 워크플로 파일이 GitHub에서 유효한지 알 수 없다.
#
# 사용법: scripts/ci_local.sh [커밋, 기본값 HEAD]
set -euo pipefail

repo=$(git rev-parse --show-toplevel)
ref=$(git -C "$repo" rev-parse "${1:-HEAD}")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

echo "== clean clone of ${ref:0:7}"
git clone -q --no-local "$repo" "$tmp/repo"
git -C "$tmp/repo" checkout -q --detach "$ref"

echo "== workflow lint"
if command -v actionlint >/dev/null 2>&1; then
  (cd "$tmp/repo" && actionlint)
  echo "actionlint ok"
else
  echo "actionlint not installed: workflow file itself is NOT checked (see docs/ci-local.md)"
fi

echo "== python venv (setup-python, setup-uv 대신)"
python3 -m venv "$tmp/venv"
"$tmp/venv/bin/pip" -q --disable-pip-version-check install pyyaml uv

"$tmp/venv/bin/python" - "$tmp/repo/.github/workflows/ci.yml" "$tmp/steps" <<'EOF'
import os, shlex, sys, yaml
wf = yaml.safe_load(open(sys.argv[1]))
out = sys.argv[2]
os.makedirs(out)
n = 0
for job, spec in wf["jobs"].items():
    for step in spec["steps"]:
        if "run" not in step:
            print(f"skip {job}: uses {step.get('uses')}")
            continue
        if "if" in step or "env" in step:
            sys.exit(f"{job}/{step.get('name')}: step 'if'/'env' is not supported by ci_local.sh")
        cwd = shlex.quote(step.get("working-directory", "."))
        with open(os.path.join(out, f"{n:02d}.sh"), "w") as f:
            f.write(f"# {job}: {step.get('name', 'run')}\ncd {cwd}\n{step['run']}")
        n += 1
EOF

# 빈 환경: 로컬 셸의 SEARXNG_SECRET 같은 값이 섞이지 않게 한다.
# 예외는 DOCKER_CONFIG 하나다. docker compose 플러그인을 찾는 데 필요하다(Docker Desktop은 ~/.docker/cli-plugins에 둔다).
clean_env=(env -i HOME="$tmp/home" PATH="$tmp/venv/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin" LANG=C.UTF-8
  DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}" PIP_DISABLE_PIP_VERSION_CHECK=1)
mkdir -p "$tmp/home"
fail=0
for s in "$tmp"/steps/*.sh; do
  name=$(head -1 "$s" | sed 's/^# //')
  if (cd "$tmp/repo" && "${clean_env[@]}" bash --noprofile --norc -eo pipefail "$s"); then
    echo "ok   $name"
  else
    echo "FAIL $name"
    fail=1
  fi
done
exit "$fail"
