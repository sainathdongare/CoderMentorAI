"""Tests for the 42-question Python bank and reference solutions."""

from __future__ import annotations

from code_executor import run_test_cases
from question_bank import DIFFICULTIES, TOPICS, get_all_questions


def test_question_bank_completeness() -> None:
    questions = get_all_questions()
    assert len(questions) >= 40

    found_topics = {q["topic"] for q in questions}
    assert set(TOPICS).issubset(found_topics)

    found_diffs = {q["difficulty"] for q in questions}
    assert set(DIFFICULTIES) == found_diffs

    for q in questions:
        assert q["title"]
        assert q["description"]
        assert q["expected_output"]
        assert len(q["hints"]) == 3
        assert len(q["test_cases"]) >= 2


def test_all_reference_solutions_pass_test_cases() -> None:
    questions = get_all_questions()
    for q in questions:
        suite = run_test_cases(q["solution_code"], q["test_cases"], timeout_seconds=3.0)
        assert suite.passed, f"Question #{q['id']} ({q['title']}) failed: {suite.first_error}"
