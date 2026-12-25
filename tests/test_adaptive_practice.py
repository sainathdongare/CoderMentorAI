"""Tests for the adaptive multi-category programming practice system."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import ai_tutor
from database import get_generated_questions, get_practice_history, init_db, record_practice_history, seed_questions
from practice_engine import (
    QUESTION_CATEGORIES,
    build_mentor_recommendations,
    compute_adaptive_difficulty,
    evaluate_practice_submission,
    generate_adaptive_question,
    validate_generated_question,
)
from question_bank import get_all_questions


def _setup_db(tmp_path: Path, monkeypatch) -> Path:
    db_file = tmp_path / "adaptive.db"
    monkeypatch.setenv("CODEMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    seed_questions(get_all_questions(), db_path=db_file)
    return db_file


def test_all_six_categories_generate_and_persist_without_repeats(tmp_path: Path, monkeypatch) -> None:
    db_file = _setup_db(tmp_path, monkeypatch)
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")

    seen_ids: set[str] = set()
    for cat in QUESTION_CATEGORIES:
        q, _ = generate_adaptive_question(
            student_id=1,
            category=cat,
            topic="Recursion",
            difficulty="Beginner",
            language="Python",
            db_path=db_file,
        )
        assert q["category"] == cat
        assert q["id"] not in seen_ids
        assert len(q["hints"]) == 3
        seen_ids.add(q["id"])

    # Generating again should not reuse the exact same ID
    q_again, _ = generate_adaptive_question(
        student_id=1, category="MCQ", topic="Recursion", difficulty="Beginner", db_path=db_file
    )
    assert q_again["id"] not in seen_ids
    stored = get_generated_questions(1, db_path=db_file)
    assert len(stored) == len(QUESTION_CATEGORIES) + 1


def test_strict_validation_rejects_malformed_questions() -> None:
    bad_title, err1 = validate_generated_question({"title": "Hi", "description": "Valid enough description here."})
    assert bad_title is None and err1

    bad_mcq, err2 = validate_generated_question(
        {
            "title": "MCQ Missing Answers",
            "description": "Which option is correct for O(1) lookup?",
            "category": "MCQ",
            "options": ["O(1)", "O(n)"],
            "correct_answers": ["NotInOptions"],
        }
    )
    assert bad_mcq is None and err2

    bad_pred, err3 = validate_generated_question(
        {
            "title": "Missing Snippet",
            "description": "Predict output of something missing.",
            "category": "Output Prediction",
            "expected_answer": "42",
        }
    )
    assert bad_pred is None and err3


def test_gemini_dynamic_generation_validation_and_malformed_fallback(tmp_path: Path, monkeypatch) -> None:
    db_file = _setup_db(tmp_path, monkeypatch)
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")

    valid_payload = {
        "title": "Reverse Linked List Values",
        "description": "Read space-separated integers and print them reversed as if reversing a linked list.",
        "category": "Coding",
        "language": "Python",
        "topic": "Linked Lists",
        "subtopic": "Pointer Reversal",
        "difficulty": "Intermediate",
        "constraints": ["1 <= n <= 10^4"],
        "examples": [{"input": "1 2 3", "output": "3 2 1", "explanation": "Order reversed"}],
        "starter_code": "nums = input().split()\n",
        "solution_code": "print(' '.join(reversed(input().split())))\n",
        "test_cases": [{"input": "1 2 3\n", "expected_output": "3 2 1"}],
        "evaluation_criteria": "Prints reversed order separated by spaces.",
        "hints": ["Store the elements in order.", "Walk from the end back to the start.", "Join with spaces."],
    }

    with patch.object(ai_tutor, "_call_gemini", return_value=json.dumps(valid_payload)):
        q, note = generate_adaptive_question(
            student_id=1,
            category="Coding",
            topic="Linked Lists",
            difficulty="Intermediate",
            language="Python",
            db_path=db_file,
        )
        assert q["source"] == "gemini"
        assert q["title"] == "Reverse Linked List Values"
        assert "Gemini" in note

    # Malformed Gemini response must safely fall back to curated validated bank
    with patch.object(ai_tutor, "_call_gemini", return_value="{not valid json"):
        q_fb, _ = generate_adaptive_question(
            student_id=1,
            category="Debugging",
            topic="Loops",
            difficulty="Beginner",
            language="Python",
            db_path=db_file,
        )
        assert q_fb["source"] == "curated"
        assert q_fb["category"] == "Debugging"


def test_adaptive_difficulty_and_mentor_recommendations(tmp_path: Path, monkeypatch) -> None:
    db_file = _setup_db(tmp_path, monkeypatch)

    # Record strong Arrays (3/3) and weak Recursion (1/4)
    for _ in range(3):
        record_practice_history(
            student_id=1,
            question_ref="arr_test",
            category="Coding",
            topic="Arrays",
            difficulty="Beginner",
            is_correct=True,
            verdict="correct",
            verification_mode="verified_execution",
            db_path=db_file,
        )
    for i in range(4):
        record_practice_history(
            student_id=1,
            question_ref=f"rec_{i}",
            category="Coding",
            topic="Recursion",
            difficulty="Beginner",
            is_correct=(i == 0),
            verdict="correct" if i == 0 else "runtime_error",
            verification_mode="verified_execution",
            error_type="" if i == 0 else "RecursionError",
            db_path=db_file,
        )

    mentor = build_mentor_recommendations(1, current_level="Beginner", db_path=db_file)
    assert mentor["weak_topics"][0]["topic"] == "Recursion"
    assert mentor["weak_topics"][0]["accuracy"] == 25.0
    assert mentor["plans"][0]["topic"] == "Recursion"
    assert "25%" in mentor["plans"][0]["why"]

    # Smooth adaptive difficulty never jumps Beginner -> Advanced
    up = compute_adaptive_difficulty(mentor["analytics"], topic="Arrays", current_level="Beginner")
    assert up["recommended_difficulty"] == "Intermediate"
    assert up["action"] == "increase"

    down = compute_adaptive_difficulty(mentor["analytics"], topic="Recursion", current_level="Intermediate")
    assert down["recommended_difficulty"] == "Beginner"
    assert down["action"] == "decrease"


def test_evaluation_distinguishes_verified_execution_error_types_and_ai_feedback(tmp_path: Path, monkeypatch) -> None:
    db_file = _setup_db(tmp_path, monkeypatch)
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")

    coding_q = {
        "id": "gen_code_eval",
        "title": "Double Integer",
        "description": "Read an integer and print twice its value.",
        "category": "Coding",
        "language": "Python",
        "topic": "Operators",
        "difficulty": "Beginner",
        "test_cases": [{"input": "5\n", "expected_output": "10"}],
        "hints": ["Multiply by 2."],
        "evaluation_criteria": "Prints 2 * n.",
    }

    # 1. Compilation / Syntax error
    r_syn = evaluate_practice_submission(coding_q, "if True\nprint(10)", student_id=1, db_path=db_file)
    assert r_syn["verification_mode"] == "verified_execution"
    assert r_syn["verdict"] == "compilation_syntax_error"
    assert r_syn["is_correct"] is False

    # 2. Runtime error
    r_rt = evaluate_practice_submission(coding_q, "x = int(input())\nprint(x / 0)", student_id=1, db_path=db_file)
    assert r_rt["verification_mode"] == "verified_execution"
    assert r_rt["verdict"] == "runtime_error"

    # 3. Incorrect output
    r_out = evaluate_practice_submission(coding_q, "x = int(input())\nprint(x + 1)", student_id=1, db_path=db_file)
    assert r_out["verification_mode"] == "verified_execution"
    assert r_out["verdict"] == "incorrect_output"

    # 4. Correct verified solution
    r_ok = evaluate_practice_submission(coding_q, "x = int(input())\nprint(x * 2)", student_id=1, db_path=db_file)
    assert r_ok["verification_mode"] == "verified_execution"
    assert r_ok["verdict"] == "correct"
    assert r_ok["is_correct"] is True

    # 5. Conceptual -> explicitly labeled ai_feedback_only (never verified_execution)
    concept_q = {
        "id": "gen_concept_1",
        "title": "Stack vs Queue",
        "description": "Explain stack vs queue.",
        "category": "Conceptual",
        "language": "Python",
        "topic": "Stacks & Queues",
        "difficulty": "Beginner",
        "expected_answer": "Stack is LIFO last in first out; Queue is FIFO first in first out.",
        "evaluation_criteria": "Mentions LIFO and FIFO.",
        "hints": ["Think plates vs line."],
    }
    r_con = evaluate_practice_submission(
        concept_q,
        "A stack follows LIFO last in first out order, while a queue follows FIFO first in first out order.",
        student_id=1,
        db_path=db_file,
    )
    assert r_con["verification_mode"] == "ai_feedback_only"
    assert r_con["is_correct"] is True

    # History persisted all 5 submissions
    hist = get_practice_history(1, db_path=db_file)
    assert len(hist) == 5

