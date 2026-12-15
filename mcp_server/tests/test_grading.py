import pytest

from study_mcp.grading import AnswerFormatError, grade, parse_answers


@pytest.mark.parametrize(
    "raw",
    [
        "1B 2A 3C", "1b 2a 3c", "1-b, 2-a, 3-c", "1. B\n2. A\n3. C", "1) B 2) A 3) C", "1번 B 2번 A 3번 C",
        "3C 1B 2A", "1B2A3C", "１Ｂ ２Ａ ３Ｃ", "B A C", "b,a,c", "BAC", '["B", "A", "C"]',
        ["B", "A", "C"], ["b ", " a", "c"], ["1B", "2A", "3C"],
    ],
)  # fmt: skip
def test_accepted_formats(raw):
    assert parse_answers(raw, 3) == [1, 0, 2]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("1B 3C", [1, None, 2]), ("B", [1, None, None]), ("2D", [None, 3, None]), (["B", "", "C"], [1, None, 2])],
)
def test_left_out_questions_are_none(raw, expected):
    assert parse_answers(raw, 3) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "   ", [], ["", ""], "모르겠어요", "E", "1E 2A", "1 2 3", "1B 2A 3", "BANANA", "1B A C", "정답은 1B", "1BAD",
     "1B 1C", "0A", "4A", "A B C D", ["A", "B", "C", "D"], ["B", "X"]],
)  # fmt: skip
def test_unreadable_answers_are_refused(raw):
    with pytest.raises(AnswerFormatError):
        parse_answers(raw, 3)


def test_two_digit_numbers_are_not_split():
    with pytest.raises(AnswerFormatError, match="12번"):
        parse_answers("12B", 3)


def test_grade_counts_left_out_as_wrong():
    assert grade([1, None, 2], [1, 0, 3]) == [True, False, False]
