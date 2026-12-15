"""Integration tests through the real MCP client: in memory, over HTTP and over stdio."""

import json
import socket
import sys
import threading
import time
from contextlib import contextmanager

import httpx2
import pytest
import uvicorn
from conftest import TOPICS, quiz
from mcp import Client, StdioServerParameters

from study_mcp.audit import ARGS_MAX_BYTES, AuditMiddleware
from study_mcp.db import reading
from study_mcp.server import create_server, http_options

pytestmark = pytest.mark.anyio

TOOLS = {"get_next_topics", "get_learning_status", "save_daily_lesson", "submit_quiz_answers"}


def data(result):
    assert not result.is_error, result.content
    return json.loads(result.content[0].text)


def audit_rows(service):
    with reading(service.db_path) as conn:
        return conn.execute("SELECT * FROM tool_calls ORDER BY id").fetchall()


@contextmanager
def http_server(service):
    """Same app and options as `study-mcp --transport streamable-http --host 0.0.0.0`."""
    app = create_server(service).streamable_http_app(host="0.0.0.0", **http_options())
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "server did not start"
            time.sleep(0.01)
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        server.should_exit = True
        thread.join(10)


async def test_list_tools(service):
    async with Client(create_server(service)) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == TOOLS
    assert all(t.description for t in tools)


async def test_full_day_flow(service):
    async with Client(create_server(service)) as client:
        topic = data(await client.call_tool("get_next_topics", {"limit": 1}))["topics"][0]
        saved = await client.call_tool(
            "save_daily_lesson",
            {
                "topic_id": topic["topic_id"],
                "summary": "요약",
                "sources": [{"url": "https://example.com/a", "title": "A"}],
                "quiz": quiz(1, 0, 2),
            },
        )
        assert "answer_index" not in saved.content[0].text
        graded = data(
            await client.call_tool("submit_quiz_answers", {"quiz_id": data(saved)["quiz_id"], "answers": "1B 2A 3D"})
        )
        assert (graded["correct"], graded["total"]) == (2, 3)
        assert data(await client.call_tool("get_learning_status", {}))["studied"] == 1
    rows = audit_rows(service)
    assert [r["tool"] for r in rows] == [
        "get_next_topics", "save_daily_lesson", "submit_quiz_answers", "get_learning_status",
    ]  # fmt: skip
    assert all(r["ok"] == 1 and r["error"] is None and r["latency_ms"] > 0 for r in rows)


LESSON = {"topic_id": "os.process", "summary": "요약", "quiz": quiz(0, 1, 2)}


@pytest.mark.parametrize(
    ("tool", "args", "message"),
    [
        ("get_next_topics", {"limit": 0}, "limit"),
        ("get_next_topics", {"limit": 6}, "limit"),
        ("save_daily_lesson", LESSON | {"topic_id": "os.made-up"}, "없는 주제"),
        ("save_daily_lesson", LESSON | {"quiz": []}, "quiz"),
        ("save_daily_lesson", LESSON | {"quiz": quiz(0, 0, 0, 0, 0, 0)}, "quiz"),
        ("save_daily_lesson", LESSON | {"quiz": quiz(4)}, "answer_index"),
        ("save_daily_lesson", LESSON | {"quiz": [quiz(0)[0] | {"choices": ["가", "나", "다"]}]}, "choices"),
        ("save_daily_lesson", LESSON | {"sources": [{"url": "file:///etc/hosts", "title": "x"}]}, "url"),
        ("submit_quiz_answers", {"quiz_id": 1, "answers": "A"}, "퀴즈가 없습니다"),
        ("no_such_tool", {}, "no_such_tool"),
    ],
)
async def test_rejected_calls_explain_why_and_are_logged(service, tool, args, message):
    async with Client(create_server(service)) as client:
        result = await client.call_tool(tool, args)
    assert result.is_error and message in result.content[0].text
    (row,) = audit_rows(service)
    assert (row["tool"], row["ok"]) == (tool, 0) and message in row["error"]
    with reading(service.db_path) as conn:
        assert conn.execute("SELECT count(*) FROM lessons").fetchone()[0] == 0


async def test_long_arguments_are_cut_at_2kb(service):
    async with Client(create_server(service)) as client:
        data(await client.call_tool("save_daily_lesson", LESSON | {"summary": "가" * 5000}))
    (row,) = audit_rows(service)
    assert ARGS_MAX_BYTES - 3 < len(row["args_json"].encode()) <= ARGS_MAX_BYTES


async def test_audit_failure_does_not_break_the_call(service, monkeypatch):
    def broken(self, row):
        raise OSError("disk full")

    monkeypatch.setattr(AuditMiddleware, "_write", broken)
    async with Client(create_server(service)) as client:
        assert data(await client.call_tool("get_next_topics", {}))["topics"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_streamable_http(service, mode):
    """auto is what Hermes uses (2026-07-28 discover); legacy is the initialize handshake."""
    with http_server(service) as url:
        async with Client(f"{url}/mcp", mode=mode) as client:
            assert {t.name for t in (await client.list_tools()).tools} == TOOLS
            assert len(data(await client.call_tool("get_next_topics", {}))["topics"]) == 3
    assert [r["tool"] for r in audit_rows(service)] == ["get_next_topics"]


async def test_healthz_and_host_check(service):
    with http_server(service) as url:
        async with httpx2.AsyncClient() as http:
            health = await http.get(f"{url}/healthz")
            rebound = await http.post(f"{url}/mcp", headers={"Host": "evil.example"}, json={})
    assert health.json() == {"status": "ok", "topics": 49}
    assert rebound.status_code == 421


async def test_stdio(tmp_path):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "study_mcp.server", "--db", str(tmp_path / "study.db"), "--topics", str(TOPICS)],
    )
    async with Client(params) as client:
        assert {t.name for t in (await client.list_tools()).tools} == TOOLS
