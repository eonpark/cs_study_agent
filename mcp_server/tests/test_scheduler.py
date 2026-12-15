from datetime import date, timedelta

import pytest

from study_mcp.scheduler import TopicState, area_penalty, due_date, evaluate, next_step, rank

TODAY = date(2026, 12, 15)


def ago(days):
    return TODAY - timedelta(days=days)


def topic(id, level=1, ord=0, **kw):
    return TopicState(id=id, area=id.split(".")[0], level=level, ord=ord, **kw)


def ids(candidates):
    return [c.topic.id for c in candidates]


def score(t, studied=(), area_last=None):
    c = evaluate(t, set(studied), area_last or {}, TODAY)
    return c and c.score


# --- candidates


def test_first_day_offers_only_topics_without_prerequisites():
    topics = [topic("os.a", ord=0), topic("os.b", ord=1, prereqs=("os.a",)), topic("db.a", ord=2)]
    assert ids(rank(topics, {}, TODAY, 3)) == ["os.a", "db.a"]


def test_every_prerequisite_must_be_studied():
    t = topic("db.x", prereqs=("os.a", "db.a"))
    assert score(t, studied={"os.a"}) is None
    assert score(t, studied={"os.a", "db.a"}) == 45


def test_nothing_to_offer_returns_empty_list():
    assert rank([topic("os.a", studied=True, due=TODAY + timedelta(days=1))], {}, TODAY, 3) == []


# --- scores


@pytest.mark.parametrize(("level", "expected"), [(1, 45), (2, 40), (3, 35)])
def test_new_topic_score_by_level(level, expected):
    assert score(topic("os.a", level=level)) == expected


@pytest.mark.parametrize(("overdue", "expected"), [(-1, None), (0, 60), (1, 63), (10, 90), (11, 90), (400, 90)])
def test_review_score_around_due_date_and_cap(overdue, expected):
    assert score(topic("os.a", studied=True, due=ago(overdue))) == expected


@pytest.mark.parametrize(
    ("correct", "total", "expected"), [(5, 9, 30), (3, 5, None), (6, 10, None), (0, 3, 30), (0, 0, None)]
)
def test_weak_is_strictly_below_sixty_percent(correct, total, expected):
    t = topic("os.a", studied=True, due=TODAY + timedelta(days=1), recent_correct=correct, recent_total=total)
    assert score(t) == expected


def test_due_and_weak_add_up():
    c = evaluate(topic("os.a", studied=True, due=TODAY, recent_correct=1, recent_total=3), set(), {}, TODAY)
    assert (c.score, c.reasons) == (90, ["review_due", "weak"])


# --- recent-area penalty


@pytest.mark.parametrize(("days", "expected"), [(0, 15), (1, 12), (4, 3), (5, 0), (6, 0), (-1, 15)])
def test_area_penalty_window(days, expected):
    assert area_penalty(ago(days), TODAY) == expected


def test_area_never_studied_has_no_penalty():
    assert area_penalty(None, TODAY) == 0


def test_penalty_moves_new_topics_to_another_area():
    topics = [topic("os.a", ord=0), topic("db.a", ord=1)]
    assert ids(rank(topics, {}, TODAY, 1)) == ["os.a"]
    assert ids(rank(topics, {"os": ago(1)}, TODAY, 1)) == ["db.a"]


def test_penalty_outweighs_one_level_only_while_recent():
    topics = [topic("os.a", level=1, ord=0), topic("db.a", level=2, ord=1)]
    assert ids(rank(topics, {"os": ago(3)}, TODAY, 1)) == ["db.a"]  # 39 < 40
    assert ids(rank(topics, {"os": ago(4)}, TODAY, 1)) == ["os.a"]  # 42 > 40


def test_review_is_not_penalised_and_beats_every_new_topic():
    review = topic("os.a", level=3, ord=9, studied=True, due=TODAY)
    new = topic("db.a", level=1, ord=0)
    result = rank([new, review], {"os": TODAY}, TODAY, 2)
    assert [(c.topic.id, c.score) for c in result] == [("os.a", 60), ("db.a", 45)]


def test_five_equal_areas_rotate_in_five_days():
    areas = ["os", "net", "db", "dsa", "arch"]
    topics = [topic(f"{a}.{n}", ord=i * 10 + n) for i, a in enumerate(areas) for n in range(2)]
    last, done, visited = {}, set(), []
    for day in range(10):
        today = TODAY + timedelta(days=day)
        pick = rank([t for t in topics if t.id not in done], last, today, 1)[0].topic
        done.add(pick.id)
        last[pick.area] = today
        visited.append(pick.area)
    assert visited == areas * 2


# --- order, limit and area cap


def test_ties_follow_curriculum_order_not_input_order():
    topics = [topic("os.z", ord=0), topic("db.a", ord=1), topic("net.m", ord=2)]
    assert ids(rank(reversed(topics), {}, TODAY, 3)) == ["os.z", "db.a", "net.m"]


def test_at_most_two_topics_per_area():
    topics = [topic(f"os.{n}", ord=n) for n in range(4)] + [topic("db.a", level=3, ord=9)]
    assert ids(rank(topics, {}, TODAY, 3)) == ["os.0", "os.1", "db.a"]
    assert ids(rank(topics[:4], {}, TODAY, 3)) == ["os.0", "os.1"]


# --- review intervals


@pytest.mark.parametrize(
    ("step", "correct", "total", "expected"),
    [
        (0, 3, 3, 1),
        (2, 3, 3, 3),
        (3, 3, 3, 3),  # 14 days repeats
        (2, 2, 3, 2),  # 67% keeps
        (2, 3, 5, 2),  # exactly 60% keeps
        (3, 1, 3, 0),
        (3, 0, 3, 0),
        (0, 0, 1, 0),
    ],
)
def test_next_step(step, correct, total, expected):
    assert next_step(step, correct, total) == expected


def test_due_dates_follow_intervals():
    assert [(due_date(TODAY, s) - TODAY).days for s in range(4)] == [1, 3, 7, 14]
