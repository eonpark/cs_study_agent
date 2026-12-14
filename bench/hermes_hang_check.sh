#!/usr/bin/env bash
# Send one query to the Hermes CLI and judge a stall (#140179) by watching the Ollama server log.
#
# Stall = the query is still running and the server log has no new activity line for STALL_S seconds
#         (llama-server logs prefill progress every 512 tokens and generation progress every ~100
#         tokens; GET /api/ps lines are ignored because sample_mem.sh polls it every second),
#         or the query runs longer than MAX_S seconds.
# On a stall: copy the server log and the Hermes profile logs into OUT_DIR, kill the query, exit 3.
#
# Usage: bench/hermes_hang_check.sh <label> <server_log> <out_dir> <query> [profile]
set -uo pipefail
label=$1 server_log=$2 out_dir=$3 query=$4 profile=${5:-cs-study}
STALL_S=${STALL_S:-180}
MAX_S=${MAX_S:-600}
mkdir -p "$out_dir"
out="$out_dir/$label.out"

start=$(date +%s)
echo "[$label] start $(date +%T) query: $query"
# CHAT_EXTRA: extra chat args, e.g. "--reasoning none" (word-split on purpose)
# shellcheck disable=SC2086
"$profile" chat -Q ${CHAT_EXTRA:-} -q "$query" > "$out" 2>&1 &
pid=$!

activity() { grep -vc '"/api/ps"' "$server_log"; }
last_size=$(activity)
last_change=$start
verdict=ok
while kill -0 "$pid" 2>/dev/null; do
  sleep 2
  now=$(date +%s)
  size=$(activity)
  if [[ "$size" != "$last_size" ]]; then last_size=$size; last_change=$now; fi
  if (( now - last_change > STALL_S )); then verdict="stall: server log silent $((now - last_change))s"; break; fi
  if (( now - start > MAX_S )); then verdict="stall: query over ${MAX_S}s"; break; fi
done

end=$(date +%s)
if [[ "$verdict" != ok ]]; then
  echo "[$label] STALL $verdict at $(date +%T)"
  kill -TERM "$pid" 2>/dev/null; sleep 3; kill -KILL "$pid" 2>/dev/null
  cp "$server_log" "$out_dir/${label}_ollama_serve.log"
  home=$("$profile" config path 2>/dev/null | xargs dirname)
  [[ -d "$home/logs" ]] && cp -R "$home/logs" "$out_dir/${label}_hermes_logs"
  echo "{\"label\":\"$label\",\"verdict\":\"$verdict\",\"start\":$start,\"end\":$end}" >> "$out_dir/hang_check.jsonl"
  exit 3
fi
wait "$pid"; rc=$?
echo "{\"label\":\"$label\",\"verdict\":\"ok\",\"rc\":$rc,\"start\":$start,\"end\":$end,\"elapsed_s\":$((end - start))}" >> "$out_dir/hang_check.jsonl"
echo "[$label] done rc=$rc in $((end - start))s"
