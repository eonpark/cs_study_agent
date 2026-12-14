#!/usr/bin/env python3
"""64K context spike test for one (model, KV cache type) combination on a local Ollama server.

PLAN.md stage 0 / risk R1. Ollama only (no Hermes yet).

The KV cache type and flash attention are *server* settings (OLLAMA_KV_CACHE_TYPE,
OLLAMA_FLASH_ATTENTION) and cannot be read back over the API, so pass the values you
started `ollama serve` with as --kv / --flash-attn labels.

Steps (each step's result or error is recorded; a failed step does not stop the run):
  1. load      load the model with num_ctx (default 65536), record load time
  2. ps_loaded /api/ps right after loading: size, size_vram, context_length
  3. short     tiny chat request, thinking off
  4. tool      one tool-calling request (get_next_topics(limit=3)), thinking off
  5. long      ~48K-token prompt with a "needle" in the first line; asks for the needle.
               Exercises the KV cache for real and checks recall past qwen3:8b's 40,960 window.
  6. ps_after  /api/ps after the long request
  7. unload    keep_alive=0 so the next combination starts clean (skip with --keep-loaded)

Output: one JSON line appended to --out, plus a short summary on stdout.

Usage:
  python3 bench/spike_64k.py --model qwen3:4b --kv q8_0 --flash-attn 1 \
      --out bench/results/mac/spike_64k.jsonl
  python3 bench/spike_64k.py --model qwen3:8b --kv f16 --dry-run   # build the prompt only
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

NEEDLE = "AMBER-7421"
TOKENS_PER_LINE_EST = 24  # conservative: Qwen splits digits into single tokens; real count is recorded

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_next_topics",
            "description": "Return the next CS study topic candidates for today, ranked by the server.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "How many candidates to return (1-5)."}
                },
                "required": ["limit"],
            },
        },
    }
]


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def call(url: str, path: str, payload: dict | None, timeout: float) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        url + path,
        data=data,
        headers={"Content-Type": "application/json"},
        method="GET" if payload is None else "POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def ns_to_s(v) -> float | None:
    return None if v is None else round(v / 1e9, 3)


def rate(count, dur_ns) -> float | None:
    if not count or not dur_ns:
        return None
    return round(count / (dur_ns / 1e9), 1)


def build_long_prompt(target_tokens: int) -> tuple[str, int]:
    lines = max(1, target_tokens // TOKENS_PER_LINE_EST)
    body = [f"The secret code is {NEEDLE}. Remember it; you will be asked for it at the end.\n"]
    for i in range(1, lines + 1):
        body.append(
            f"{i:05d} The process scheduler moves task {i} from the ready queue to the CPU core.\n"
        )
    body.append(
        "\nQuestion: What is the secret code mentioned in the very first line? "
        "Answer with the code only."
    )
    return "".join(body), lines


def ps_snapshot(url: str, model: str) -> dict:
    data = call(url, "/api/ps", None, timeout=10)
    for m in data.get("models") or []:
        if m.get("name") == model or m.get("model") == model:
            size = m.get("size") or 0
            vram = m.get("size_vram") or 0
            return {
                "size_mib": size // 1048576,
                "size_vram_mib": vram // 1048576,
                "gpu_pct": round(100 * vram / size, 1) if size else None,
                "context_length": m.get("context_length"),
            }
    return {"loaded": False}


def sysctl(name: str) -> str | None:
    try:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True)
    ap.add_argument("--kv", required=True, choices=["f16", "q8_0", "q4_0"], help="label: server OLLAMA_KV_CACHE_TYPE")
    ap.add_argument("--flash-attn", default="1", help="label: server OLLAMA_FLASH_ATTENTION")
    ap.add_argument("--num-parallel", default="1", help="label: server OLLAMA_NUM_PARALLEL")
    ap.add_argument("--num-ctx", type=int, default=65536)
    ap.add_argument("--target-tokens", type=int, default=48000, help="approx. size of the long prompt")
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--out", default="bench/results/mac/spike_64k.jsonl")
    ap.add_argument("--notes", default="", help="e.g. which other apps were open")
    ap.add_argument("--keep-loaded", action="store_true", help="do not unload the model at the end")
    ap.add_argument("--skip-long", action="store_true", help="skip the long-prompt step")
    ap.add_argument("--dry-run", action="store_true", help="build the long prompt and exit (no server calls)")
    args = ap.parse_args()

    long_prompt, lines = build_long_prompt(args.target_tokens)
    if args.dry_run:
        print(f"long prompt: {lines} filler lines, {len(long_prompt):,} chars, "
              f"~{lines * TOKENS_PER_LINE_EST:,} tokens (estimate)")
        print(long_prompt[:200] + " ... " + long_prompt[-160:])
        return 0

    opts = {"num_ctx": args.num_ctx, "temperature": 0, "seed": 42}
    rec: dict = {
        "run_id": datetime.now().strftime("%Y-%m-%dT%H-%M-%S") + f"_{args.model.replace(':', '-')}_{args.kv}",
        "host": "mac",
        "cpu": sysctl("machdep.cpu.brand_string"),
        "mem_total_mib": int(sysctl("hw.memsize") or 0) // 1048576,
        "macos": platform.mac_ver()[0],
        "engine": "ollama",
        "model": args.model,
        "kv_type": args.kv,
        "flash_attn": args.flash_attn,
        "num_parallel": args.num_parallel,
        "num_ctx": args.num_ctx,
        "notes": args.notes,
        "ts_start": now_iso(),
        "epoch_start": int(time.time()),
        "errors": {},
    }

    def step(name, fn):
        t0 = time.time()
        try:
            out = fn()
            print(f"[{name}] ok ({time.time() - t0:.1f}s)")
            return out
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as e:
            rec["errors"][name] = f"{type(e).__name__}: {e}"
            print(f"[{name}] ERROR {type(e).__name__}: {e}")
            return None

    # server + model identity
    ver = step("version", lambda: call(args.url, "/api/version", None, timeout=5))
    rec["ollama_version"] = (ver or {}).get("version")
    tags = step("tags", lambda: call(args.url, "/api/tags", None, timeout=10))
    for m in (tags or {}).get("models") or []:
        if m.get("name") == args.model:
            rec["model_digest"] = m.get("digest", "")[:12]
            rec["model_file_mib"] = (m.get("size") or 0) // 1048576

    # 1. load
    t_load = time.time()
    r = step("load", lambda: call(args.url, "/api/generate",
                                  {"model": args.model, "prompt": "", "keep_alive": "10m", "options": opts},
                                  timeout=900))
    # an empty-prompt load does not always report load_duration; fall back to wall time
    rec["load_s"] = ns_to_s((r or {}).get("load_duration")) or round(time.time() - t_load, 2)

    # 2. ps after load
    rec["ps_loaded"] = step("ps_loaded", lambda: ps_snapshot(args.url, args.model))

    # 3. short chat
    r = step("short", lambda: call(args.url, "/api/chat", {
        "model": args.model, "stream": False, "think": False, "options": opts,
        "messages": [{"role": "user", "content": "Reply with the single word OK."}],
    }, timeout=600))
    if r:
        rec["short"] = {
            "ok": "ok" in (r.get("message", {}).get("content", "").lower()),
            "total_s": ns_to_s(r.get("total_duration")),
            "gen_tok_s": rate(r.get("eval_count"), r.get("eval_duration")),
        }

    # 4. tool call
    r = step("tool", lambda: call(args.url, "/api/chat", {
        "model": args.model, "stream": False, "think": False, "options": opts, "tools": TOOLS,
        "messages": [
            {"role": "system",
             "content": "You are a study assistant. Use the provided tools when they fit the request."},
            {"role": "user", "content": "오늘 공부할 다음 주제 후보 3개를 조회해 줘."},
        ],
    }, timeout=600))
    if r:
        calls = (r.get("message") or {}).get("tool_calls") or []
        fn = (calls[0].get("function") or {}) if calls else {}
        a = fn.get("arguments") or {}
        if isinstance(a, str):
            try:
                a = json.loads(a)
            except ValueError:
                a = {}
        rec["tool"] = {
            "called": bool(calls),
            "name_ok": fn.get("name") == "get_next_topics",
            "args_ok": str(a.get("limit")) == "3",
            "raw": calls[:1] if calls else (r.get("message") or {}).get("content", "")[:200],
        }

    # 5. long prompt with needle
    if not args.skip_long:
        print(f"[long] sending ~{lines * TOKENS_PER_LINE_EST:,}-token prompt (this can take minutes) ...")
        r = step("long", lambda: call(args.url, "/api/chat", {
            "model": args.model, "stream": False, "think": False,
            "options": {**opts, "num_predict": 256},
            "messages": [{"role": "user", "content": long_prompt}],
        }, timeout=3600))
        if r:
            pec = r.get("prompt_eval_count")
            answer = (r.get("message") or {}).get("content", "")
            rec["long"] = {
                "prompt_tokens": pec,
                "needle_ok": NEEDLE in answer,
                "answer": answer[:300],
                "prefill_s": ns_to_s(r.get("prompt_eval_duration")),
                "prefill_tok_s": rate(pec, r.get("prompt_eval_duration")),
                "gen_tok_s": rate(r.get("eval_count"), r.get("eval_duration")),
                "total_s": ns_to_s(r.get("total_duration")),
            }
            if pec and pec < 41000:
                rec["long"]["warning"] = "prompt shorter than 41K tokens: did not test past 40,960"
            if pec and pec >= args.num_ctx - 64:
                rec["long"]["warning"] = "prompt reached num_ctx: Ollama may have truncated it (needle lost)"

    # 6. ps after long
    rec["ps_after"] = step("ps_after", lambda: ps_snapshot(args.url, args.model))

    rec["ts_end"] = now_iso()
    rec["epoch_end"] = int(time.time())

    # 7. unload
    if not args.keep_loaded:
        step("unload", lambda: call(args.url, "/api/generate",
                                    {"model": args.model, "prompt": "", "keep_alive": 0}, timeout=120))

    import os
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    s = rec.get("ps_loaded") or {}
    lg = rec.get("long") or {}
    print("\n== summary ==")
    print(f"{args.model} kv={args.kv} ctx={args.num_ctx}: "
          f"size={s.get('size_mib')}MiB gpu={s.get('gpu_pct')}% ctx_served={s.get('context_length')} "
          f"load={rec.get('load_s')}s short_ok={(rec.get('short') or {}).get('ok')} "
          f"tool_ok={(rec.get('tool') or {}).get('name_ok')} "
          f"long_tokens={lg.get('prompt_tokens')} needle_ok={lg.get('needle_ok')} "
          f"prefill={lg.get('prefill_tok_s')}tok/s gen={lg.get('gen_tok_s')}tok/s")
    if rec["errors"]:
        print("errors:", json.dumps(rec["errors"], ensure_ascii=False))
    print(f"appended to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
