"""Deterministic topic ranking and review intervals (PLAN §2.1). No database or clock access here."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

REVIEW_INTERVALS = (1, 3, 7, 14)  # days; the last one repeats
PASS_PERCENT = 60  # below this a review resets and a topic counts as weak

NEW_BASE = 50
NEW_PER_LEVEL = 5
REVIEW_BASE = 60
REVIEW_PER_DAY = 3
REVIEW_MAX_DAYS = 10
WEAK_BONUS = 30
# Days until an area is fresh again. With 5 areas, one full rotation.
AREA_WINDOW_DAYS = 5
AREA_PENALTY_PER_DAY = 3

MAX_PER_AREA = 2


@dataclass(frozen=True)
class TopicState:
    id: str
    area: str
    level: int
    ord: int
    prereqs: tuple[str, ...] = ()
    studied: bool = False
    due: date | None = None
    # Totals over the last 3 counted quiz attempts.
    recent_correct: int = 0
    recent_total: int = 0

    @property
    def weak(self) -> bool:
        return self.recent_total > 0 and below_pass(self.recent_correct, self.recent_total)


@dataclass(frozen=True)
class Candidate:
    topic: TopicState
    score: int
    reasons: list[str] = field(default_factory=list)  # "new" | "review_due" | "weak"
    overdue_days: int = 0


def below_pass(correct: int, total: int) -> bool:
    return correct * 100 < total * PASS_PERCENT  # integers, so exactly 60% passes


def next_step(step: int, correct: int, total: int) -> int:
    """Perfect score moves on, a pass keeps the interval, anything lower starts over."""
    if correct == total:
        return min(step + 1, len(REVIEW_INTERVALS) - 1)
    return 0 if below_pass(correct, total) else step


def due_date(today: date, step: int) -> date:
    return today + timedelta(days=REVIEW_INTERVALS[step])


def area_penalty(last_studied: date | None, today: date) -> int:
    if last_studied is None:
        return 0
    days = max((today - last_studied).days, 0)
    return AREA_PENALTY_PER_DAY * max(AREA_WINDOW_DAYS - days, 0)


def evaluate(topic: TopicState, studied_ids: set[str], area_last: Mapping[str, date], today: date) -> Candidate | None:
    """Score one topic, or None when it should not be offered today."""
    if not topic.studied:
        if not studied_ids.issuperset(topic.prereqs):
            return None
        # Only new topics are penalised, so a due review (>= 60) always beats a new topic (<= 45).
        score = NEW_BASE - NEW_PER_LEVEL * topic.level - area_penalty(area_last.get(topic.area), today)
        return Candidate(topic, score, ["new"])

    score, reasons, overdue = 0, [], 0
    if topic.due is not None and topic.due <= today:
        overdue = (today - topic.due).days
        score += REVIEW_BASE + REVIEW_PER_DAY * min(overdue, REVIEW_MAX_DAYS)
        reasons.append("review_due")
    if topic.weak:
        score += WEAK_BONUS
        reasons.append("weak")
    return Candidate(topic, score, reasons, overdue) if reasons else None


def rank(topics: Iterable[TopicState], area_last: Mapping[str, date], today: date, limit: int) -> list[Candidate]:
    """Best candidates first, at most MAX_PER_AREA per area, ties in curriculum order."""
    topics = list(topics)
    studied_ids = {t.id for t in topics if t.studied}
    candidates = [c for t in topics if (c := evaluate(t, studied_ids, area_last, today))]
    candidates.sort(key=lambda c: (-c.score, c.topic.ord))
    picked, per_area = [], Counter()
    for c in candidates:
        if len(picked) == limit:
            break
        if per_area[c.topic.area] < MAX_PER_AREA:
            per_area[c.topic.area] += 1
            picked.append(c)
    return picked
