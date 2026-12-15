from datetime import datetime

import pytest
from conftest import TOPICS, quiz

from study_mcp.db import reading
from study_mcp.service import KST, StudyError, StudyService


def study(service, topic_id="os.process", answers=(0, 1, 2)):
    return service.save_lesson(topic_id, "요약", [], quiz(*answers))


def offered(service, limit=5):
    return {t["topic_id"]: t for t in service.next_topics(limit)["topics"]}


def test_first_day_offers_the_three_first_roots(service):
    assert list(offered(service, 3)) == ["os.process", "net.layers", "db.relational-model"]


def test_lesson_unlocks_dependents_and_moves_to_another_area(service, clock):
    study(service)
    clock.advance(days=1)
    service.submit_answers(1, "ABC")  # perfect, so os.process is not due today
    assert list(offered(service, 1)) == ["net.layers"]
    clock.advance(days=4)  # reviewed on day 1 with a 3-day interval, so it is due again
    assert {"os.process", "os.memory-layout"} <= set(offered(service))


def test_due_review_comes_first_even_in_a_recent_area(service, clock):
    study(service)
    clock.advance(days=1)
    first = service.next_topics(3)["topics"][0]
    assert (first["topic_id"], first["score"], first["reason_text"]) == ("os.process", 60, "오늘 복습 예정")


def test_review_is_due_at_midnight_kst_not_utc(service, clock):
    clock.now = datetime(2026, 12, 15, 23, 59, tzinfo=KST)
    assert study(service)["next_review_date"] == "2026-12-16"
    assert "os.process" not in offered(service)
    clock.advance(minutes=1)  # 2026-12-16 00:00 KST is still 12-15 in UTC
    assert "os.process" in offered(service)


def test_intervals_grow_hold_and_reset(service, clock):
    for answers, expected_days in [("ABC", 3), ("ABC", 7), ("ABD", 7), ("ABC", 14), ("ABC", 14), ("ADD", 1)]:
        quiz_id = study(service)["quiz_id"]
        result = service.submit_answers(quiz_id, answers)
        due = datetime.fromisoformat(result["next_review_date"]).date()
        assert (due - clock.now.date()).days == expected_days, answers
        clock.advance(days=expected_days)


def test_only_the_first_attempt_counts(service):
    quiz_id = study(service)["quiz_id"]
    first = service.submit_answers(quiz_id, "1D 2D 3D")
    again = service.submit_answers(quiz_id, "1A 2B 3C")
    assert (first["counted"], first["correct"]) == (True, 0)
    assert (again["counted"], again["correct"]) == (False, 3)
    assert again["topic_accuracy_percent"] == 0
    assert again["next_review_date"] == first["next_review_date"]
    with reading(service.db_path) as conn:
        assert conn.execute("SELECT count(*), sum(is_first) FROM quiz_attempts").fetchone()[:] == (2, 1)


def test_unreadable_answers_do_not_use_up_the_first_attempt(service):
    quiz_id = study(service)["quiz_id"]
    with pytest.raises(StudyError, match="해석할 수 없습니다"):
        service.submit_answers(quiz_id, "모르겠어요")
    assert service.submit_answers(quiz_id, "ABC")["counted"] is True


def test_results_show_the_right_answer_and_left_out_questions(service):
    result = service.submit_answers(study(service)["quiz_id"], "1A 3D")
    assert [(r["correct"], r["your_answer"], r["right_answer"]) for r in result["results"]] == [
        (True, "A", "A. 가"),
        (False, None, "B. 나"),
        (False, "D", "C. 다"),
    ]


def test_studying_again_without_answering_moves_the_due_date(service, clock):
    study(service)
    clock.advance(days=4)
    assert offered(service)["os.process"]["reason_text"] == "복습 예정일이 3일 지남"
    assert study(service)["next_review_date"] == "2026-12-20"
    assert "os.process" not in offered(service)


def test_weak_uses_the_last_three_counted_attempts(service, clock):
    for answers in ("DDD", "ABC", "ABC"):  # 6 of 9
        service.submit_answers(study(service)["quiz_id"], answers)
        clock.advance(days=1)
    assert service.learning_status()["weak_topics"] == []
    for answers in ("ADD", "ADD"):  # last three: 3 + 1 + 1 of 9
        service.submit_answers(study(service)["quiz_id"], answers)
        clock.advance(days=1)
    assert service.learning_status()["weak_topics"] == [
        {"topic_id": "os.process", "title": "프로세스와 PCB", "accuracy_percent": 56}
    ]


def test_status_counts(service):
    study(service)
    status = service.learning_status()
    assert (status["studied"], status["total"], status["reviews_due_count"]) == (1, 49, 0)
    assert status["areas"][0] == {"area": "운영체제", "studied": 1, "total": 11}


def test_unknown_ids_explain_what_to_do(service):
    with pytest.raises(StudyError, match="비슷한 ID: os.process"):
        study(service, "os.proces")
    with pytest.raises(StudyError, match="퀴즈가 없습니다"):
        service.submit_answers(99, "A")
    with reading(service.db_path) as conn:
        assert conn.execute("SELECT count(*) FROM lessons").fetchone()[0] == 0


def test_records_survive_a_restart(service, clock):
    study(service)
    assert StudyService(service.db_path, TOPICS, now=clock).learning_status()["studied"] == 1
