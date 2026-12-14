#!/usr/bin/env python3
"""Join spike_64k.jsonl with the sample_mem.sh CSV and print markdown table rows
for docs/results/00-mac-memory-spike.md.

For each combination the memory CSV is sliced to [epoch_start, epoch_end] of that run,
and compared against the last sample taken before the run started (the baseline).

Usage:
  python3 bench/spike_summary.py bench/results/mac/spike_64k.jsonl bench/results/mac/mem_spike.csv
"""

from __future__ import annotations

import csv
import json
import sys

COLUMNS = [
    "모델",
    "KV",
    "ctx(요청/실제)",
    "ollama ps SIZE (MiB)",
    "GPU %",
    "로드(s)",
    "기준 사용 메모리(MB)",
    "피크 사용 메모리(MB)",
    "증가(MB)",
    "스왑 증가(MB)",
    "swapouts 증가",
    "최악 압력",
    "짧은 요청",
    "도구 호출",
    "긴 프롬프트 토큰",
    "needle",
    "prefill(tok/s)",
    "생성(tok/s)",
    "오류",
]

PRESSURE_RANK = {"normal": 0, "warn": 1, "critical": 2}


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    runs = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
    rows = list(csv.DictReader(open(sys.argv[2], encoding="utf-8")))

    print("| " + " | ".join(COLUMNS) + " |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in runs:
        s, e = r.get("epoch_start", 0), r.get("epoch_end", 0)
        before = [x for x in rows if num(x["epoch"]) is not None and num(x["epoch"]) < s]
        during = [x for x in rows if num(x["epoch"]) is not None and s <= num(x["epoch"]) <= e]
        base = before[-1] if before else None

        def peak(col, during=during):
            vals = [num(x[col]) for x in during if num(x[col]) is not None]
            return max(vals) if vals else None

        def delta(col, base=base, peak=peak):
            p, b = peak(col), (num(base[col]) if base else None)
            return None if p is None or b is None else round(p - b)

        worst = max((x["pressure"] for x in during), key=lambda p: PRESSURE_RANK.get(p, -1), default="")
        ps = r.get("ps_loaded") or {}
        lg = r.get("long") or {}
        tool = r.get("tool") or {}
        cells = [
            r.get("model"), r.get("kv_type"),
            f"{r.get('num_ctx')}/{ps.get('context_length')}",
            ps.get("size_mib"), ps.get("gpu_pct"), r.get("load_s"),
            base["used_mb"] if base else "",
            peak("used_mb"), delta("used_mb"), delta("swap_used_mb"), delta("swapouts"), worst,
            (r.get("short") or {}).get("ok"),
            f"{tool.get('name_ok')}/{tool.get('args_ok')}" if tool else "",
            lg.get("prompt_tokens"), lg.get("needle_ok"),
            lg.get("prefill_tok_s"), lg.get("gen_tok_s"),
            "; ".join(f"{k}: {v[:60]}" for k, v in (r.get("errors") or {}).items()),
        ]
        print("| " + " | ".join("" if c is None else str(c) for c in cells) + " |")
        if not during:
            print(f"<!-- warning: no memory samples between {s} and {e} for {r.get('run_id')} -->")
    return 0


if __name__ == "__main__":
    sys.exit(main())
