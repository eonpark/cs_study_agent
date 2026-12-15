#!/usr/bin/env python3
"""Stage 1 check: does the Hermes CLI call mcp__study__get_next_topics for a plain question?

Each run asks the same question in a new session and compares three sources:
  call_ok    the first tool the model called is mcp__study__get_next_topics (Hermes state.db)
  audit_ok   study-mcp logged a successful get_next_topics during the run (tool_calls table)
  answer_ok  the final answer names the topic the server ranked first
A run succeeds when all three hold.

Usage (Ollama, study-mcp running):
  python3 bench/hermes_study_trials.py --runs 3 --server-log <ollama log> --out-dir bench/results/mac/study_mcp/trials
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time

from hermes_q2_trials import log_metrics, session_metrics

QUERY = "다음 공부할 주제 알려줘"
TOOL = "get_next_topics"
READ_AUDIT = """
import json, sqlite3, sys
c = sqlite3.connect("file:/data/study.db?mode=ro", uri=True)
q = "select id, ts, client, tool, args_json, ok, error, latency_ms from tool_calls where id > ? order by id"
print(json.dumps([list(r) for r in c.execute(q, (int(sys.argv[1]),))], ensure_ascii=False))
"""
READ_TOP = """
import json
from study_mcp.service import StudyService
import os
s = StudyService(os.environ["STUDY_DB_PATH"], os.environ["STUDY_TOPICS_PATH"])
print(json.dumps([t["title"] for t in s.next_topics(3)["topics"]], ensure_ascii=False))
"""


def in_container(code: str, *args: str) -> list:
    out = subprocess.run(["docker", "exec", "study-mcp", "python", "-c", code, *args],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--server-log", required=True)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    expected = in_container(READ_TOP)
    wins = 0
    for i in range(1, a.runs + 1):
        label = f"next_topics_r{i}"
        before = max([r[0] for r in in_container(READ_AUDIT, "0")], default=0)
        offset = os.path.getsize(a.server_log)
        started = time.time()
        p = subprocess.run(["bench/hermes_hang_check.sh", label, a.server_log, a.out_dir, QUERY])
        elapsed = round(time.time() - started, 1)
        audit = in_container(READ_AUDIT, str(before))
        with open(a.server_log, encoding="utf-8", errors="replace") as f:
            f.seek(offset)
            metrics = log_metrics(f.read())
        out = open(os.path.join(a.out_dir, f"{label}.out"), encoding="utf-8", errors="replace").read()
        m = re.search(r"session_id:\s*(\S+)", out)
        session = session_metrics(m.group(1)) if m else {}
        tools = session.get("tools_used") or []
        answer = session.get("answer") or ""
        rec = {
            "run": i, "query": QUERY, "rc": p.returncode, "elapsed_s": elapsed, "session_id": m and m.group(1),
            "tools_used": tools, "audit": audit, "expected": expected, "answer": answer,
            "call_ok": tools[:1] == [f"mcp__study__{TOOL}"],
            "audit_ok": any(r[3] == TOOL and r[5] == 1 for r in audit),
            "answer_ok": expected[0] in answer,
            "expected_named": sum(t in answer for t in expected),
            **metrics,
        }
        rec["success"] = rec["call_ok"] and rec["audit_ok"] and rec["answer_ok"]
        wins += rec["success"]
        with open(os.path.join(a.out_dir, "trials.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"[{label}] success={rec['success']} call={rec['call_ok']} audit={rec['audit_ok']} "
              f"answer={rec['answer_ok']} tools={tools} elapsed={elapsed}s prefill={rec['prefill_s']}s "
              f"prompt={rec['prompt_tokens_first']} out_tok={rec['output_tokens']}", flush=True)
    print(f"success {wins}/{a.runs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
