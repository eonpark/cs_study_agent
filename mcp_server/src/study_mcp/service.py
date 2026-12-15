"""Study records: what each tool does, independent of MCP."""

from __future__ import annotations

import difflib
import json
import sqlite3
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path

from . import curriculum, grading, scheduler
from .db import init_db, reading, transaction

# Korea has no daylight saving, and slim images have no tz database.
KST = timezone(timedelta(hours=9))
RECENT_ATTEMPTS = 3
LIST_LIMIT = 10


class StudyError(ValueError):
    """A request the caller can fix; the message says how."""


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def kst_date(stored: str) -> date:
    return datetime.fromisoformat(stored).astimezone(KST).date()


def day_start(day: date) -> str:
    """UTC timestamp of midnight KST, the moment a review becomes due."""
    return iso(datetime.combine(day, time(), KST))


class StudyService:
    def __init__(self, db_path: str | Path, topics_path: str | Path, now: Callable[[], datetime] = utc_now):
        self.db_path = db_path
        self._now = now
        self._curriculum = curriculum.load(topics_path)
        self.areas = self._curriculum.areas
        init_db(db_path)
        with transaction(db_path) as conn:
            curriculum.sync(conn, self._curriculum)

    def _today(self) -> date:
        return self._now().astimezone(KST).date()

    def check(self) -> int:
        """Number of active topics; raises when the database is unusable."""
        with reading(self.db_path) as conn:
            return conn.execute("SELECT count(*) FROM topics WHERE active = 1").fetchone()[0]

    # --- queries

    def next_topics(self, limit: int = 3) -> dict:
        today = self._today()
        with reading(self.db_path) as conn:
            rows, states = self._topic_states(conn)
            area_last = {
                r["area"]: kst_date(r["last"])
                for r in conn.execute(
                    """SELECT t.area, max(l.studied_at) AS last
                       FROM lessons l JOIN topics t ON t.id = l.topic_id GROUP BY t.area"""
                )
            }
        picked = scheduler.rank(states.values(), area_last, today, limit)
        return {
            "date": today.isoformat(),
            "topics": [
                {
                    "topic_id": c.topic.id,
                    "title": rows[c.topic.id]["title"],
                    "area": self._area(c.topic.area),
                    "level": c.topic.level,
                    "description": rows[c.topic.id]["description"],
                    "score": c.score,
                    "reasons": c.reasons,
                    "reason_text": _reason_text(c),
                    "prerequisites": [rows[p]["title"] for p in c.topic.prereqs],
                }
                for c in picked
            ],
        }

    def learning_status(self) -> dict:
        today = self._today()
        with reading(self.db_path) as conn:
            rows, states = self._topic_states(conn)
        areas = []
        for key, name in self.areas.items():
            mine = [s for s in states.values() if s.area == key]
            areas.append({"area": name, "studied": sum(s.studied for s in mine), "total": len(mine)})
        weak = sorted((s for s in states.values() if s.weak), key=lambda s: s.recent_correct / s.recent_total)
        reviews = sorted((s for s in states.values() if s.due), key=lambda s: (s.due, s.ord))
        return {
            "date": today.isoformat(),
            "studied": sum(a["studied"] for a in areas),
            "total": len(states),
            "areas": areas,
            "weak_topics": [
                {
                    "topic_id": s.id,
                    "title": rows[s.id]["title"],
                    "accuracy_percent": round(100 * s.recent_correct / s.recent_total),
                }
                for s in weak[:LIST_LIMIT]
            ],
            "reviews_due_count": sum(s.due <= today for s in reviews),
            "reviews": [
                {"topic_id": s.id, "title": rows[s.id]["title"], "due_date": s.due.isoformat()}
                for s in reviews[:LIST_LIMIT]
            ],
        }

    def _topic_states(self, conn: sqlite3.Connection) -> tuple[dict, dict[str, scheduler.TopicState]]:
        rows = {r["id"]: r for r in conn.execute("SELECT * FROM topics WHERE active = 1 ORDER BY ord")}
        prereqs: dict[str, list[str]] = {}
        for r in conn.execute("SELECT topic_id, prereq_id FROM prerequisites ORDER BY rowid"):
            prereqs.setdefault(r["topic_id"], []).append(r["prereq_id"])
        studied = {r[0] for r in conn.execute("SELECT DISTINCT topic_id FROM lessons")}
        due = {r["topic_id"]: kst_date(r["due_at"]) for r in conn.execute("SELECT topic_id, due_at FROM reviews")}
        recent = {
            r["topic_id"]: (r["correct"], r["total"])
            for r in conn.execute(
                """SELECT topic_id, sum(correct) AS correct, sum(total) AS total FROM (
                     SELECT l.topic_id, a.correct, a.total,
                            row_number() OVER (PARTITION BY l.topic_id ORDER BY a.answered_at DESC, a.id DESC) AS n
                     FROM quiz_attempts a JOIN quizzes q ON q.id = a.quiz_id JOIN lessons l ON l.id = q.lesson_id
                     WHERE a.is_first = 1
                   ) WHERE n <= ? GROUP BY topic_id""",
                (RECENT_ATTEMPTS,),
            )
        }
        states = {}
        for id_, r in rows.items():
            correct, total = recent.get(id_, (0, 0))
            states[id_] = scheduler.TopicState(
                id=id_,
                area=r["area"],
                level=r["level"],
                ord=r["ord"],
                prereqs=tuple(prereqs.get(id_, ())),
                studied=id_ in studied,
                due=due.get(id_),
                recent_correct=correct,
                recent_total=total,
            )
        return rows, states

    def _area(self, key: str) -> str:
        return self.areas.get(key, key)

    # --- commands

    def save_lesson(self, topic_id: str, summary: str, sources: Sequence[dict], quiz: Sequence[dict]) -> dict:
        now, today = iso(self._now()), self._today()
        with transaction(self.db_path) as conn:
            topic = conn.execute("SELECT id, title FROM topics WHERE id = ? AND active = 1", (topic_id,)).fetchone()
            if topic is None:
                raise StudyError(self._unknown_topic(conn, topic_id))
            lesson_id = conn.execute(
                "INSERT INTO lessons (topic_id, studied_at, summary, sources_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (topic_id, now, summary, _dump(sources), now),
            ).lastrowid
            quiz_id = conn.execute(
                "INSERT INTO quizzes (lesson_id, items_json, created_at) VALUES (?, ?, ?)",
                (lesson_id, _dump(quiz), now),
            ).lastrowid
            # Studying again keeps the step but moves the due date. Otherwise an unanswered quiz
            # would leave the review overdue and the same topic would be offered every day.
            row = conn.execute("SELECT step FROM reviews WHERE topic_id = ?", (topic_id,)).fetchone()
            due = _schedule(conn, topic_id, row["step"] if row else 0, today, now)
        return {
            "lesson_id": lesson_id,
            "quiz_id": quiz_id,
            "topic": topic["title"],
            "question_count": len(quiz),
            "next_review_date": due.isoformat(),
        }

    def submit_answers(self, quiz_id: int, raw: str | Sequence[str]) -> dict:
        now, today = iso(self._now()), self._today()
        with transaction(self.db_path) as conn:
            quiz = conn.execute(
                """SELECT q.items_json, l.topic_id, t.title FROM quizzes q
                   JOIN lessons l ON l.id = q.lesson_id JOIN topics t ON t.id = l.topic_id WHERE q.id = ?""",
                (quiz_id,),
            ).fetchone()
            if quiz is None:
                raise StudyError(f"quiz_id {quiz_id}인 퀴즈가 없습니다. save_daily_lesson이 돌려준 quiz_id를 쓰세요.")
            items = json.loads(quiz["items_json"])
            try:
                answers = grading.parse_answers(raw, len(items))
            except grading.AnswerFormatError as exc:
                raise StudyError(str(exc)) from exc
            marks = grading.grade(answers, [i["answer_index"] for i in items])
            correct, total = sum(marks), len(marks)
            first = not conn.execute("SELECT 1 FROM quiz_attempts WHERE quiz_id = ?", (quiz_id,)).fetchone()
            conn.execute(
                """INSERT INTO quiz_attempts (quiz_id, answered_at, correct, total, answers_json, is_first, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (quiz_id, now, correct, total, _dump(answers), int(first), now),
            )
            topic_id = quiz["topic_id"]
            review = conn.execute("SELECT step, due_at FROM reviews WHERE topic_id = ?", (topic_id,)).fetchone()
            if first:
                step = scheduler.next_step(review["step"], correct, total)
                due = _schedule(conn, topic_id, step, today, now, correct / total)
            else:
                due = kst_date(review["due_at"])
            done, asked = conn.execute(
                """SELECT sum(a.correct), sum(a.total) FROM quiz_attempts a JOIN quizzes q ON q.id = a.quiz_id
                   JOIN lessons l ON l.id = q.lesson_id WHERE a.is_first = 1 AND l.topic_id = ?""",
                (topic_id,),
            ).fetchone()
        return {
            "topic": quiz["title"],
            "correct": correct,
            "total": total,
            "counted": first,
            "results": [
                {
                    "number": n,
                    "correct": ok,
                    "your_answer": None if a is None else grading.LETTERS[a],
                    "right_answer": f"{grading.LETTERS[i['answer_index']]}. {i['choices'][i['answer_index']]}",
                    "explanation": i.get("explanation"),
                }
                for n, (i, a, ok) in enumerate(zip(items, answers, marks, strict=True), 1)
            ],
            "topic_accuracy_percent": round(100 * done / asked),
            "next_review_date": due.isoformat(),
        }

    @staticmethod
    def _unknown_topic(conn: sqlite3.Connection, topic_id: str) -> str:
        known = [r[0] for r in conn.execute("SELECT id FROM topics WHERE active = 1")]
        close = difflib.get_close_matches(topic_id, known, n=3, cutoff=0.5)
        hint = f" 비슷한 ID: {', '.join(close)}." if close else ""
        return f"topic_id '{topic_id}'는 없는 주제입니다.{hint} get_next_topics가 돌려준 topic_id를 그대로 쓰세요."


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _schedule(
    conn: sqlite3.Connection, topic_id: str, step: int, today: date, now: str, score: float | None = None
) -> date:
    due = scheduler.due_date(today, step)
    conn.execute(
        """INSERT INTO reviews (topic_id, last_reviewed_at, interval_days, due_at, step, last_score)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(topic_id) DO UPDATE SET last_reviewed_at = excluded.last_reviewed_at,
             interval_days = excluded.interval_days, due_at = excluded.due_at, step = excluded.step,
             last_score = coalesce(excluded.last_score, last_score)""",
        (topic_id, now, scheduler.REVIEW_INTERVALS[step], day_start(due), step, score),
    )
    return due


def _reason_text(c: scheduler.Candidate) -> str:
    parts = []
    if "new" in c.reasons:
        parts.append("아직 배우지 않은 주제" + (", 선수 주제 학습 완료" if c.topic.prereqs else ""))
    if "review_due" in c.reasons:
        parts.append("오늘 복습 예정" if c.overdue_days == 0 else f"복습 예정일이 {c.overdue_days}일 지남")
    if "weak" in c.reasons:
        percent = round(100 * c.topic.recent_correct / c.topic.recent_total)
        parts.append(f"최근 정답률 {percent}%로 낮음")
    return ", ".join(parts)
