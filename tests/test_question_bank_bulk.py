"""Tests for the preloaded bulk question bank, privacy, pagination, and idempotency."""

from __future__ import annotations

import json
from pathlib import Path

from database import (
    get_adjacent_bank_problem_ids,
    get_bank_problem_for_grading,
    get_public_bank_problem,
    get_question_bank_counts,
    init_db,
    query_question_bank,
    record_bank_progress,
    record_practice_history,
    seed_questions,
)
from practice_engine import build_mentor_recommendations
from question_bank import get_all_questions
from seed_bank import BANK_DIFFICULTIES, BANK_QUESTION_TYPES, BANK_TOPICS, seed_all_batches, validate_bank_item


def _init_temp_db(tmp_path: Path, monkeypatch) -> Path:
    db_file = tmp_path / "bulk_test.db"
    monkeypatch.setenv("CODEMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    seed_questions(get_all_questions(), db_path=db_file)
    return db_file


def test_bulk_seed_idempotent_and_covers_all_topics_and_types(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_temp_db(tmp_path, monkeypatch)

    first = seed_all_batches(db_path=db_file)
    assert first["inserted_new"] >= 100
    assert first["invalid_rejected"] == 0
    assert first["duplicates_rejected"] == 0

    counts = first["counts"]
    assert set(counts["by_difficulty"].keys()) == set(BANK_DIFFICULTIES)
    assert set(counts["by_type"].keys()) == set(BANK_QUESTION_TYPES)
    assert set(counts["by_topic"].keys()) == set(BANK_TOPICS)

    # Second run must insert 0 new rows and reject all as duplicates
    second = seed_all_batches(db_path=db_file)
    assert second["inserted_new"] == 0
    assert second["duplicates_rejected"] == first["inserted_new"]
    assert second["counts"]["total"] == counts["total"]


def test_validation_rejects_bad_items_and_duplicates(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_temp_db(tmp_path, monkeypatch)

    bad_coding, err1 = validate_bank_item(
        {
            "title": "Only One Test Case",
            "description": "A coding problem missing a second sample test case.",
            "topic": "Arrays",
            "difficulty": "Easy",
            "question_type": "Coding",
            "sample_tests": [{"input": "1\n", "expected_output": "1"}],
        }
    )
    assert bad_coding is None and "2 sample_tests" in err1

    batch_file = tmp_path / "custom_batch.jsonl"
    valid_item = {
        "id": "CM-TST-001",
        "title": "Valid Custom Conceptual Item",
        "description": "Explain why hash tables provide fast average-case lookups.",
        "topic": "Hashing",
        "difficulty": "Easy",
        "question_type": "Conceptual",
        "correct_answer": "Hash functions map keys to buckets directly in O(1) average time.",
        "explanation": "Buckets reduce linear scanning.",
    }
    dup_item = dict(valid_item, id="CM-TST-002")
    invalid_item = {"title": "x", "description": "short"}
    batch_file.write_text(
        "\n".join(json.dumps(x) for x in (valid_item, dup_item, invalid_item)),
        encoding="utf-8",
    )

    rep = seed_all_batches(db_path=db_file, files=[batch_file], include_legacy=False)
    assert rep["inserted_new"] == 1
    assert rep["duplicates_rejected"] == 1
    assert rep["invalid_rejected"] == 1


def test_public_queries_hide_answers_and_hidden_tests(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_temp_db(tmp_path, monkeypatch)
    seed_all_batches(db_path=db_file)

    page1 = query_question_bank(1, question_type="Coding", page=1, page_size=10, db_path=db_file)
    assert len(page1["items"]) == 10
    assert page1["total_pages"] >= 2

    for item in page1["items"]:
        assert "hidden_tests" not in item
        assert "solution_code" not in item
        assert "correct_answer" not in item

    pub = get_public_bank_problem("CM-FUND-004", student_id=1, db_path=db_file)
    assert pub is not None
    assert "hidden_tests" not in pub
    assert "solution_code" not in pub
    assert "correct_answer" not in pub

    # Backend-only grading helper retains hidden tests and solution
    priv = get_bank_problem_for_grading("CM-FUND-004", db_path=db_file)
    assert priv is not None
    assert len(priv["hidden_tests"]) >= 1
    assert priv["solution_code"]


def test_pagination_status_navigation_and_mentor_links(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_temp_db(tmp_path, monkeypatch)
    seed_all_batches(db_path=db_file)

    # Mark one solved and verify status filters + adjacent IDs
    record_bank_progress(student_id=1, problem_id="CM-FUND-004", passed=True, verdict="correct", db_path=db_file)
    solved_res = query_question_bank(1, status="solved", db_path=db_file)
    assert solved_res["total"] == 1
    assert solved_res["items"][0]["id"] == "CM-FUND-004"

    prev_id, next_id = get_adjacent_bank_problem_ids("CM-FUND-004", db_path=db_file)
    assert prev_id is not None and next_id is not None
    assert prev_id < "CM-FUND-004" < next_id

    # Weak Recursion history -> mentor links directly to existing Recursion bank problem IDs
    record_practice_history(
        student_id=1,
        question_ref="rec_fail",
        category="Coding",
        topic="Recursion",
        difficulty="Easy",
        is_correct=False,
        verdict="runtime_error",
        db_path=db_file,
    )
    mentor = build_mentor_recommendations(1, current_level="Beginner", db_path=db_file)
    rec_bank = mentor["recommended_bank_problems"]
    assert len(rec_bank) >= 1
    assert all(r["topic"] == "Recursion" for r in rec_bank)
    assert all(r["id"].startswith("CM-") for r in rec_bank)

