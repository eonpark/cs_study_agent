#!/usr/bin/env bash
# macOS memory sampler for local Ollama runs (PLAN.md §5.3).
#
# Usage:
#   bench/sample_mem.sh -o bench/results/mac/mem_<run_id>.csv        # 1s interval until Ctrl-C
#   bench/sample_mem.sh -i 2 -n 30 -o out.csv                         # 30 samples every 2s
#
# Columns (first five match PLAN.md §5.3; the rest are extra detail):
#   epoch,ts,ollama_rss_mb,used_mb,swap_used_mb,pressure,
#   wired_mb,compressed_mb,swapouts,ps_model,ps_size_mb,ps_vram_mb,ps_ctx
#
#   ollama_rss_mb  sum of RSS of every process whose command contains "ollama"
#                  (Metal buffers may not be fully counted here; see wired_mb/used_mb)
#   used_mb        anonymous - purgeable + wired + compressor pages
#                  (close to Activity Monitor's "Memory Used")
#   swap_used_mb   vm.swapusage "used"
#   pressure       kern.memorystatus_vm_pressure_level: normal / warn / critical
#   swapouts       cumulative vm_stat Swapouts counter (compare deltas, not totals)
#   ps_*           from Ollama /api/ps for the first loaded model (empty if none)

set -euo pipefail

interval=1
count=0
out=""
ollama_url="${OLLAMA_URL:-http://127.0.0.1:11434}"

while getopts "i:n:o:" opt; do
  case "$opt" in
    i) interval="$OPTARG" ;;
    n) count="$OPTARG" ;;
    o) out="$OPTARG" ;;
    *) echo "usage: $0 [-i interval_s] [-n count] [-o out.csv]" >&2; exit 2 ;;
  esac
done

header="epoch,ts,ollama_rss_mb,used_mb,swap_used_mb,pressure,wired_mb,compressed_mb,swapouts,ps_model,ps_size_mb,ps_vram_mb,ps_ctx"
pagesize=$(sysctl -n hw.pagesize)

if [[ -n "$out" ]]; then
  mkdir -p "$(dirname "$out")"
  [[ -s "$out" ]] || echo "$header" > "$out"
else
  echo "$header"
fi

trap 'echo "sample_mem: stopped" >&2; exit 0' INT TERM

sample() {
  local epoch ts rss vm anon purg wired comp swapouts used_mb wired_mb comp_mb swap_used lvl pressure ps

  epoch=$(date +%s)
  ts=$(date +%Y-%m-%dT%H:%M:%S%z)

  rss=$(ps -axo rss=,command= | awk 'tolower($0) ~ /ollama/ && $0 !~ /awk/ {s+=$1} END {printf "%.0f", s/1024}')

  vm=$(vm_stat)
  anon=$(echo "$vm" | awk -F: '/Anonymous pages/ {gsub(/[ .]/,"",$2); print $2}')
  purg=$(echo "$vm" | awk -F: '/Pages purgeable/ {gsub(/[ .]/,"",$2); print $2}')
  wired=$(echo "$vm" | awk -F: '/Pages wired down/ {gsub(/[ .]/,"",$2); print $2}')
  comp=$(echo "$vm" | awk -F: '/Pages occupied by compressor/ {gsub(/[ .]/,"",$2); print $2}')
  swapouts=$(echo "$vm" | awk -F: '/Swapouts/ {gsub(/[ .]/,"",$2); print $2}')

  used_mb=$(( (anon - purg + wired + comp) * pagesize / 1048576 ))
  wired_mb=$(( wired * pagesize / 1048576 ))
  comp_mb=$(( comp * pagesize / 1048576 ))

  swap_used=$(sysctl -n vm.swapusage | sed -E 's/.*used = ([0-9.]+)M.*/\1/')

  lvl=$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null || echo 0)
  case "$lvl" in
    1) pressure=normal ;;
    2) pressure=warn ;;
    4) pressure=critical ;;
    *) pressure="unknown($lvl)" ;;
  esac

  ps=$({ curl -s -m 1 "$ollama_url/api/ps" 2>/dev/null || true; } | python3 -I -c '
import json, sys
try:
    m = json.load(sys.stdin).get("models") or []
except Exception:
    m = []
if m:
    x = m[0]
    print("%s,%d,%d,%s" % (x.get("name", ""), x.get("size", 0) // 1048576,
                           x.get("size_vram", 0) // 1048576, x.get("context_length", "")))
else:
    print(",,,")
' 2>/dev/null || echo ",,,")

  echo "$epoch,$ts,$rss,$used_mb,$swap_used,$pressure,$wired_mb,$comp_mb,$swapouts,$ps"
}

n=0
while :; do
  line=$(sample)
  if [[ -n "$out" ]]; then
    echo "$line" >> "$out"
    # short live view on stderr: time, used, swap, pressure, model size
    echo "$line" | awk -F, '{printf "%s used=%sMB swap=%sMB %s model=%s size=%sMB\n", $2, $4, $5, $6, $10, $11}' >&2
  else
    echo "$line"
  fi
  n=$((n + 1))
  if [[ "$count" -gt 0 && "$n" -ge "$count" ]]; then
    break
  fi
  sleep "$interval"
done
