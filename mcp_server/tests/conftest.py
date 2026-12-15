from datetime import datetime, timedelta
from pathlib import Path

import pytest

from study_mcp.service import KST, StudyService

TOPICS = Path(__file__).parents[2] / "curriculum" / "topics.yaml"


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 15, 8, 0, tzinfo=KST)

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def service(tmp_path, clock):
    return StudyService(tmp_path / "study.db", TOPICS, now=clock)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def quiz(*answer_indexes):
    return [
        {"question": f"Q{n}", "choices": ["가", "나", "다", "라"], "answer_index": a, "explanation": None}
        for n, a in enumerate(answer_indexes, 1)
    ]
