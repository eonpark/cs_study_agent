#!/usr/bin/env python3
"""Run one bench/spike_64k.py combination under the abort rules of
docs/results/00-mac-memory-spike.md §4, watching the sample_mem.sh CSV.

Abort (kill the spike run, then `ollama stop <model>`) when any of:
  - pressure stays "critical" for more than --critical-s seconds (default 30)
  - swap_used_mb grows more than --swap-limit-mb above --baseline-swap-mb (default 4096)
  - the whole run takes longer than --max-s seconds (default 1500)

An aborted run is appended to the spike jsonl with errors["중단"] and the numbers at
that moment, so spike_summary.py shows it as a row.

Usage:
  python3 bench/spike_guard.py --csv bench/results/mac/mem_spike.csv --baseline-swap-mb 0 \
      -- --model qwen3:4b --kv q8_0 --notes "..."
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime


def last_rows(path: str, n: int = 120) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))[-n:]


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--baseline-swap-mb", type=float, required=True)
    ap.add_argument("--swap-limit-mb", type=float, default=4096)
    ap.add_argument("--critical-s", type=float, default=30)
    ap.add_argument("--max-s", type=float, default=1500)
    ap.add_argument("--out", default="bench/results/mac/spike_64k.jsonl")
    ap.add_argument("spike_args", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    spike_args = [x for x in a.spike_args if x != "--"]
    model = spike_args[spike_args.index("--model") + 1]
    kv = spike_args[spike_args.index("--kv") + 1]

    t0 = time.time()
    proc = subprocess.Popen([sys.executable, "bench/spike_64k.py", "--out", a.out, *spike_args])
    crit_since = None
    reason = None
    snap: dict = {}
    while proc.poll() is None:
        time.sleep(2)
        rows = [r for r in last_rows(a.csv) if (num(r["epoch"]) or 0) >= t0]
        if rows:
            r = rows[-1]
            snap = r
            swap_up = (num(r["swap_used_mb"]) or 0) - a.baseline_swap_mb
            if r["pressure"] == "critical":
                crit_since = crit_since or num(r["epoch"])
            else:
                crit_since = None
            if crit_since and num(r["epoch"]) - crit_since > a.critical_s:
                reason = f"critical 압력 {num(r['epoch']) - crit_since:.0f}초 지속"
            elif swap_up > a.swap_limit_mb:
                reason = f"스왑 기준 대비 +{swap_up:.0f}MB"
        if time.time() - t0 > a.max_s:
            reason = f"전체 {a.max_s:.0f}초 초과"
        if reason:
            print(f"[guard] ABORT: {reason}", flush=True)
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
            subprocess.run(["ollama", "stop", model], timeout=120)
            rec = {
                "run_id": datetime.now().strftime("%Y-%m-%dT%H-%M-%S") + f"_{model.replace(':', '-')}_{kv}",
                "host": "mac", "engine": "ollama", "model": model, "kv_type": kv,
                "num_ctx": 65536, "epoch_start": int(t0), "epoch_end": int(time.time()),
                "aborted": True,
                "abort_snapshot": {k: snap.get(k) for k in
                                   ("ts", "used_mb", "swap_used_mb", "pressure", "ps_size_mb", "ps_vram_mb")},
                "errors": {"중단": f"{reason} (used {snap.get('used_mb')}MB, swap {snap.get('swap_used_mb')}MB, "
                                  f"pressure {snap.get('pressure')}, 경과 {time.time() - t0:.0f}s)"},
            }
            os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
            with open(a.out, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            return 3
    print(f"[guard] finished rc={proc.returncode} in {time.time() - t0:.0f}s")
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
