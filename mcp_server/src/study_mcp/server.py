"""MCP tools and the stdio / Streamable HTTP entry point."""

from __future__ import annotations

import argparse
import os
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__
from .audit import AuditMiddleware
from .service import StudyError, StudyService

# The container binds 0.0.0.0, which turns off the SDK's automatic Host check, so it is set explicitly.
ALLOWED_HOSTS = ["127.0.0.1:*", "localhost:*"]


class Source(BaseModel):
    url: str = Field(pattern=r"^https?://\S+$", description="http(s) URL")
    title: str


class QuizItem(BaseModel):
    question: str = Field(min_length=1)
    choices: list[str] = Field(min_length=4, max_length=4, description="Exactly 4 choices, without A/B/C/D labels")
    answer_index: int = Field(ge=0, le=3, description="Index of the correct choice: 0=A, 1=B, 2=C, 3=D")
    explanation: str | None = Field(default=None, description="Why the answer is correct")


def create_server(service: StudyService) -> MCPServer:
    mcp = MCPServer("study", version=__version__, middleware=[AuditMiddleware(service.db_path)])

    @mcp.tool()
    def get_next_topics(limit: Annotated[int, Field(ge=1, le=5, description="Number of topics")] = 3) -> dict:
        """Get the CS topics to study next, best first. Use this whenever the user asks what to study."""
        return service.next_topics(limit)

    @mcp.tool()
    def get_learning_status() -> dict:
        """Get study progress per area, weak topics (recent accuracy below 60%) and the review schedule."""
        return service.learning_status()

    @mcp.tool()
    def save_daily_lesson(
        topic_id: Annotated[str, Field(description="topic_id returned by get_next_topics")],
        summary: Annotated[str, Field(min_length=1, description="Lesson summary shown to the user")],
        quiz: Annotated[list[QuizItem], Field(min_length=1, max_length=5, description="Quiz questions, usually 3")],
        sources: Annotated[list[Source], Field(description="Pages used; empty if none")] = (),
    ) -> dict:
        """Save a finished lesson and its quiz. Returns quiz_id. Never show the correct answers to the user."""
        try:
            return service.save_lesson(
                topic_id, summary, [s.model_dump() for s in sources], [q.model_dump() for q in quiz]
            )
        except StudyError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool()
    def submit_quiz_answers(
        quiz_id: int,
        answers: Annotated[str | list[str], Field(description='The user\'s answers as written, e.g. "1B 2A 3C"')],
    ) -> dict:
        """Grade the user's quiz answers. The server grades; do not grade or change the answers yourself."""
        try:
            return service.submit_answers(quiz_id, answers)
        except StudyError as exc:
            raise ToolError(str(exc)) from exc

    @mcp.custom_route("/healthz", methods=["GET"])
    def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "topics": service.check()})

    return mcp


def http_options() -> dict:
    """Stateless JSON responses: every call is independent, so a container restart loses no session."""
    return {
        "stateless_http": True,
        "json_response": True,
        "transport_security": TransportSecuritySettings(allowed_hosts=ALLOWED_HOSTS),
    }


def main() -> None:
    parser = argparse.ArgumentParser(prog="study-mcp")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", default=os.environ.get("STUDY_DB_PATH", "study.db"))
    parser.add_argument("--topics", default=os.environ.get("STUDY_TOPICS_PATH", "curriculum/topics.yaml"))
    args = parser.parse_args()

    mcp = create_server(StudyService(args.db, args.topics))
    if args.transport == "stdio":
        mcp.run()
    else:
        mcp.run("streamable-http", host=args.host, port=args.port, **http_options())


if __name__ == "__main__":
    main()
