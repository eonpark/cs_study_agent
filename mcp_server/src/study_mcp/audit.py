"""Log every tools/call to the tool_calls table.

This runs as middleware rather than inside each tool so that calls rejected before the tool runs
(bad arguments, unknown tool names) are logged too. Those are the failures stage 3 measures.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import anyio.to_thread

from .db import transaction
from .service import iso, utc_now

logger = logging.getLogger(__name__)

ARGS_MAX_BYTES = 2048
ERROR_MAX_CHARS = 500


def truncate_utf8(text: str, limit: int = ARGS_MAX_BYTES) -> str:
    data = text.encode()
    return text if len(data) <= limit else data[:limit].decode(errors="ignore")


class AuditMiddleware:
    def __init__(self, db_path: Any, now: Callable[[], datetime] = utc_now):
        self._db_path = db_path
        self._now = now

    async def __call__(self, ctx: Any, call_next: Any) -> Any:
        if ctx.method != "tools/call":
            return await call_next(ctx)
        ts, started, error = iso(self._now()), time.perf_counter(), None
        try:
            result = await call_next(ctx)
            error = _result_error(result)
            return result
        except Exception as exc:
            error = str(exc) or type(exc).__name__
            raise
        finally:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            params = ctx.params or {}
            row = (
                ts,
                _client_name(ctx),
                str(params.get("name")),
                truncate_utf8(json.dumps(params.get("arguments") or {}, ensure_ascii=False)),
                int(error is None),
                error and error[:ERROR_MAX_CHARS],
                latency_ms,
            )
            try:
                await anyio.to_thread.run_sync(self._write, row)
            except Exception:  # A lost log line must not fail the tool call.
                logger.exception("could not write audit log")

    def _write(self, row: tuple) -> None:
        with transaction(self._db_path) as conn:
            conn.execute(
                """INSERT INTO tool_calls (ts, client, tool, args_json, ok, error, latency_ms)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                row,
            )


def _client_name(ctx: Any) -> str | None:
    params = ctx.session.client_params
    info = params and params.client_info
    return f"{info.name}/{info.version}" if info else None


def _result_error(result: Any) -> str | None:
    """Text of an is_error result; the SDK may hand over the model or its wire dict."""
    data = result if isinstance(result, dict) else result.model_dump(by_alias=True)
    if not data.get("isError"):
        return None
    return " ".join(c.get("text", "") for c in data.get("content", [])) or "tool error"
