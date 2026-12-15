"""Parse quiz answers written by a person (or relayed by a model) and grade them."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

LETTERS = "ABCD"

_NUMBERED = re.compile(r"(\d+)\s*번?\s*[-.:)=]*\s*([A-D])(?![A-Z])")
_SEPARATORS = re.compile(r"[\s,;/'\"\[\]]+")


class AnswerFormatError(ValueError):
    """The answers cannot be read, so nothing is graded."""


def parse_answers(raw: str | Sequence[str], count: int) -> list[int | None]:
    """Return one choice index per question; None marks a question left out.

    Accepts "1B 2A 3C", "1-b, 2-a", "B A C", "BAC" and lists of the same. Anything left over is an error:
    guessing would record a wrong score.
    """
    if not isinstance(raw, str):
        # A blank list entry holds its place, so ["B", "", "C"] skips question 2.
        cells = [unicodedata.normalize("NFKC", a).strip().upper() for a in raw]
        if cells and any(cells) and all(c == "" or (len(c) == 1 and c in LETTERS) for c in cells):
            return _positional(cells, count)
        raw = " ".join(cells)
    text = unicodedata.normalize("NFKC", raw).upper()

    if not any(ch.isdigit() for ch in text):
        letters = _SEPARATORS.sub("", text)
        if not letters or any(ch not in LETTERS for ch in letters):
            raise _format_error(count)
        return _positional(letters, count)

    if _SEPARATORS.sub("", _NUMBERED.sub("", text)):
        raise _format_error(count)
    answers: list[int | None] = [None] * count
    for number, letter in _NUMBERED.findall(text):
        index = int(number) - 1
        if not 0 <= index < count:
            raise AnswerFormatError(f"문항 {number}번이 없습니다. 이 퀴즈는 1~{count}번까지 있습니다.")
        if answers[index] is not None:
            raise AnswerFormatError(f"{number}번 답이 두 번 들어 있습니다.")
        answers[index] = LETTERS.index(letter)
    return answers


def _positional(letters: Sequence[str], count: int) -> list[int | None]:
    if len(letters) > count:
        raise AnswerFormatError(f"답이 {len(letters)}개인데 문항은 {count}개입니다.")
    answers = [LETTERS.index(a) if a else None for a in letters]
    return answers + [None] * (count - len(answers))


def _format_error(count: int) -> AnswerFormatError:
    example = " ".join(f"{i + 1}{LETTERS[i % 4]}" for i in range(count))
    return AnswerFormatError(f'답을 해석할 수 없습니다. A~D로 적어 주세요. 예: "{example}"')


def grade(answers: Sequence[int | None], key: Sequence[int]) -> list[bool]:
    return [a == k for a, k in zip(answers, key, strict=True)]
