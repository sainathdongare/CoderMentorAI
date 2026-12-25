"""Tests for SQLite database persistence and progress tracking."""

from __future__ import annotations

from pathlib import Path

from database import (
    add_tutor_message,
    get_learning_progress,
    get_question_by_id,
    get_questions,
    get_student,
    get_topic_performance,
    get_tutor_messages,
    init_db,
    record_attempt,
    reset_student_progress,
    seed_questions,
    update_student,
)
from progress_tracker import get_dashboard_summary
from question_bank import get_all_questions


def test_db_init_seed_and_persistence(tmp_path: Path) -> None:
    db_file = tmp_path / "test_cm.db"
    init_db(db_file)
    seed_questions(get_all_questions(), db_path=db_file)

    student = get_student(1, db_path=db_file)
    assert student is not None
    assert student["learning_level"] == "Beginner"

    questions = get_questions(db_path=db_file)
    assert len(questions) >= 40

    q1 = get_question_by_id(1, db_path=db_file)
    assert q1 is not None
    assert q1["topic"] == "Variables"

    # Record a failed attempt, then a passed attempt
    record_attempt(
        student_id=1,
        question_id=1,
        submitted_code="print('wrong')",
        passed=False,
        passed_cases=0,
        total_cases=2,
        error_message="",
        hints_used=1,
        time_spent_seconds=12.5,
        db_path=db_file,
    )
    record_attempt(
        student_id=1,
        question_id=1,
        submitted_code=q1["solution_code"],
        passed=True,
        passed_cases=2,
        total_cases=2,
        hints_used=1,
        time_spent_seconds=8.5,
        db_path=db_file,
    )

    progress = get_learning_progress(1, db_path=db_file)
    q1_prog = next(p for p in progress if p["question_id"] == 1)
    assert q1_prog["status"] == "solved"
    assert q1_prog["attempts_count"] == 2
    assert q1_prog["hints_used"] == 1

    topic_perf = get_topic_performance(1, db_path=db_file)
    assert len(topic_perf) == 1
    assert topic_perf[0]["topic"] == "Variables"
    assert topic_perf[0]["solved_count"] == 1

    summary = get_dashboard_summary(1, db_path=db_file)
    assert summary["solved_questions"] == 1
    assert summary["attempted_questions"] == 1

    # Tutor conversation persistence
    add_tutor_message(1, 1, "student", "Help me", hint_level=0, db_path=db_file)
    add_tutor_message(1, 1, "tutor", "Here is a clue", hint_level=1, db_path=db_file)
    msgs = get_tutor_messages(1, 1, db_path=db_file)
    assert len(msgs) == 2

    # Profile update & reset
    updated = update_student(1, name="Sam", theme="light", db_path=db_file)
    assert updated["name"] == "Sam"
    assert updated["theme"] == "light"

    reset_student_progress(1, db_path=db_file)
    assert get_topic_performance(1, db_path=db_file) == []
    assert get_tutor_messages(1, 1, db_path=db_file) == []
