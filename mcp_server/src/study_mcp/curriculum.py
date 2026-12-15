"""Load curriculum/topics.yaml, validate the prerequisite graph and sync it to the database."""

from __future__ import annotations

import sqlite3
from collections import Counter
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class CurriculumError(ValueError):
    """The curriculum file is invalid; the server must not start with it."""


class Topic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z]+\.[a-z0-9-]+$")
    title: str = Field(min_length=1)
    level: int = Field(ge=1, le=3)
    prereqs: list[str]
    description: str = Field(min_length=1)

    @property
    def area(self) -> str:
        return self.id.split(".", 1)[0]


class Curriculum(BaseModel):
    model_config = ConfigDict(extra="forbid")

    areas: dict[str, str]
    topics: list[Topic] = Field(min_length=1)


def load(path: str | Path) -> Curriculum:
    try:
        curriculum = Curriculum.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise CurriculumError(f"cannot load {path}: {exc}") from exc
    validate(curriculum)
    return curriculum


def validate(curriculum: Curriculum) -> None:
    """Report every problem except cycles at once; a cycle is reported with its path."""
    topics = curriculum.topics
    ids = {t.id for t in topics}
    problems = [f"duplicate id: {i}" for i, n in Counter(t.id for t in topics).items() if n > 1]
    for t in topics:
        if t.area not in curriculum.areas:
            problems.append(f"{t.id}: unknown area '{t.area}'")
        if t.id in t.prereqs:
            problems.append(f"{t.id}: lists itself as a prerequisite")
        problems += [f"{t.id}: unknown prerequisite '{p}'" for p in t.prereqs if p not in ids]
        problems += [f"{t.id}: prerequisite '{p}' listed twice" for p, n in Counter(t.prereqs).items() if n > 1]
    if problems:
        raise CurriculumError("; ".join(problems))
    try:
        TopologicalSorter({t.id: t.prereqs for t in topics}).prepare()
    except CycleError as exc:
        raise CurriculumError(f"prerequisite cycle: {' -> '.join(exc.args[1])}") from exc


def sync(conn: sqlite3.Connection, curriculum: Curriculum) -> None:
    """Upsert topics. Topics gone from the file become inactive so their history stays valid."""
    conn.execute("UPDATE topics SET active = 0")
    conn.executemany(
        """INSERT INTO topics (id, title, area, level, description, ord, active) VALUES (?, ?, ?, ?, ?, ?, 1)
           ON CONFLICT(id) DO UPDATE SET title = excluded.title, area = excluded.area, level = excluded.level,
             description = excluded.description, ord = excluded.ord, active = 1""",
        [(t.id, t.title, t.area, t.level, t.description, i) for i, t in enumerate(curriculum.topics)],
    )
    conn.execute("DELETE FROM prerequisites")
    conn.executemany(
        "INSERT INTO prerequisites VALUES (?, ?)", [(t.id, p) for t in curriculum.topics for p in t.prereqs]
    )
