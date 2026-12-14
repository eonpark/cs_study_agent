#!/usr/bin/env python3
"""Run the q2 tool question N times through the Hermes CLI (each under bench/hermes_hang_check.sh)
and record per-run metrics as JSON lines.

Per run:
  tool_calls       number of assistant tool calls in the session
  tool_ok          at least one tool result without an error
  tool_errors      tool results that were errors
  tools_used       tool names the model called
  fact_ok          every top-level file in bench/ (checked at run time) appears in the final answer
  elapsed_s        wall time of the query
  llm_requests     /v1/chat/completions requests in the server-log slice
  prefill_s        sum of llama-server "prompt eval time" in the slice
  prompt_tokens_first  first request's task.n_tokens
  output_tokens    sum of llama-server "eval time" tokens in the slice
  reasoning_chars / reasoning_tokens_est
                   reasoning text length; tokens estimated as output_tokens x reasoning share of
                   (reasoning + content + tool-call argument) characters, because Ollama's OpenAI
                   endpoint reports reasoning_tokens as 0

Usage:
  python3 bench/hermes_q2_trials.py --label step1_toolsearch_off --runs 3 \
      --server-log bench/results/mac/hermes/ollama_serve.log --out-dir bench/results/mac/hermes/trials \
      [--extra "--reasoning none"]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import time

QUERY_TMPL = "현재 작업 폴더의 {target} 디렉터리에 어떤 파일이 있는지 도구로 직접 확인해서 파일 이름 목록만 알려줘."
DB = os.path.expanduser("~/.hermes/profiles/cs-study/state.db")


def top_level(target: str) -> tuple[list[str], list[str]]:
    """(top-level file names, top-level directory names) of the target folder."""
    names = [f for f in os.listdir(target) if not f.startswith(".")]
    files = sorted(f for f in names if os.path.isfile(os.path.join(target, f)))
    dirs = sorted(f for f in names if os.path.isdir(os.path.join(target, f)))
    return files, dirs


def session_metrics(sid: str) -> dict:
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    rows = c.execute(
        "select role, content, tool_calls, tool_name, reasoning, reasoning_content from messages "
        "where session_id=? order by rowid", (sid,)).fetchall()
    calls, names, errors, ok_results = 0, [], 0, 0
    r_chars = c_chars = t_chars = 0
    answer = ""
    for role, content, tc, _tn, rs, rc in rows:
        if role == "assistant":
            r_chars += len(rs or "") + len(rc or "")
            c_chars += len(content or "")
            if tc:
                for call in json.loads(tc):
                    fn = call.get("function") or {}
                    calls += 1
                    names.append(fn.get("name"))
                    t_chars += len(str(fn.get("arguments") or ""))
            if content:
                answer = content
        elif role == "tool":
            text = content or ""
            try:
                err = (json.loads(text) or {}).get("error")
            except (ValueError, AttributeError):
                err = text.lstrip().lower().startswith("error")
            if err:
                errors += 1
            else:
                ok_results += 1
    return {"tool_calls": calls, "tools_used": names, "tool_errors": errors, "tool_ok": ok_results > 0,
            "answer": answer, "reasoning_chars": r_chars, "content_chars": c_chars, "toolarg_chars": t_chars}


def score_answer(answer: str, expected: list[str], allowed: tuple = ("results",)) -> dict:
    """correct: every top-level file named and nothing else besides the results/ folder;
    partial: every file named but extra names too (e.g. a recursive listing); wrong: a file missing."""
    missing = [n for n in expected if n not in answer]
    tokens = set(re.findall(r"[\w.-]+\.[A-Za-z0-9]+|[\w-]+(?=/)", answer))
    extra = sorted(t for t in tokens if t not in expected and t not in allowed)
    verdict = "wrong" if missing else ("partial" if extra else "correct")
    return {"fact": verdict, "fact_ok": verdict == "correct", "fact_missing": missing, "fact_extra": extra[:10]}


def log_metrics(text: str) -> dict:
    pe = [(float(a), int(b)) for a, b in re.findall(r"prompt eval time =\s+([\d.]+) ms /\s+(\d+) tokens", text)]
    ev = [(float(a), int(b)) for a, b in re.findall(r"\n[^\n]*\|\s+eval time =\s+([\d.]+) ms /\s+(\d+) tokens", text)]
    first = re.search(r"new prompt, n_ctx_slot = \d+, n_keep = \d+, task.n_tokens = (\d+)", text)
    return {
        "llm_requests": text.count('"/v1/chat/completions"'),
        "prefill_s": round(sum(a for a, _ in pe) / 1000, 1),
        "prefill_tokens": sum(b for _, b in pe),
        "prompt_tokens_first": int(first.group(1)) if first else None,
        "output_tokens": sum(b for _, b in ev),
        "gen_s": round(sum(a for a, _ in ev) / 1000, 1),
        "truncated": "truncating input prompt" in text,
        "num_ctx_seen": sorted(set(re.findall(r"n_ctx_slot = (\d+)", text))),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--target", default="bench", help="folder the question asks about (relative to repo root)")
    ap.add_argument("--server-log", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--extra", default="", help="extra args for `cs-study chat`, e.g. '--reasoning none'")
    ap.add_argument("--rescore", action="store_true", help="recompute tool/fact fields of an existing trials.jsonl")
    a = ap.parse_args()
    if a.rescore:
        path = os.path.join(a.out_dir, "trials.jsonl")
        recs = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
        for r in recs:
            m = session_metrics(r["session_id"])
            r.update({k: m[k] for k in ("tool_calls", "tools_used", "tool_errors", "tool_ok")})
            r.update(score_answer(m["answer"], r["expected_files"], tuple(r.get("allowed_names") or ("results",))))
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in recs)
        return 0
    os.makedirs(a.out_dir, exist_ok=True)
    out_jsonl = os.path.join(a.out_dir, "trials.jsonl")

    for i in range(1, a.runs + 1):
        expected, dirs = top_level(a.target)
        allowed = tuple(dirs) + tuple(a.target.strip("/").split("/"))
        query = QUERY_TMPL.format(target=a.target)
        label = f"{a.label}_r{i}"
        off0 = os.path.getsize(a.server_log)
        env = dict(os.environ, CHAT_EXTRA=a.extra)
        t0 = time.time()
        p = subprocess.run(["bench/hermes_hang_check.sh", label, a.server_log, a.out_dir, query], env=env)
        elapsed = round(time.time() - t0, 1)
        with open(a.server_log, encoding="utf-8", errors="replace") as f:
            f.seek(off0)
            slice_text = f.read()
        out_text = open(os.path.join(a.out_dir, f"{label}.out"), encoding="utf-8", errors="replace").read()
        m = re.search(r"session_id:\s*(\S+)", out_text)
        rec = {"label": a.label, "run": i, "extra": a.extra, "stall": p.returncode == 3,
               "rc": p.returncode, "elapsed_s": elapsed, "session_id": m.group(1) if m else None,
               "expected_files": expected}
        rec.update(log_metrics(slice_text))
        if rec["session_id"]:
            rec.update(session_metrics(rec["session_id"]))
        rec["target"] = a.target
        rec["allowed_names"] = list(allowed)
        rec.update(score_answer(rec.get("answer", "") or "", expected, allowed))
        tot = rec.get("reasoning_chars", 0) + rec.get("content_chars", 0) + rec.get("toolarg_chars", 0)
        rec["reasoning_tokens_est"] = round(rec["output_tokens"] * rec.get("reasoning_chars", 0) / tot) if tot else 0
        rec["answer"] = (rec.get("answer") or "")[:300]
        with open(out_jsonl, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"[{label}] stall={rec['stall']} tool_ok={rec.get('tool_ok')} calls={rec.get('tool_calls')} "
              f"fact={rec['fact']} elapsed={elapsed}s prefill={rec['prefill_s']}s "
              f"out_tok={rec['output_tokens']} reasoning_est={rec['reasoning_tokens_est']} "
              f"tools={rec.get('tools_used')}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
