"""Tests verifying Practice & AI Tutor synchronization, quality gating, and progress preservation."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import auth_service
from database import (
    get_public_bank_problem,
    init_db,
    query_question_bank,
    record_bank_progress,
    seed_questions,
)
from question_bank import get_all_questions
from seed_bank import seed_all_batches, validate_bank_item


def _setup_db(tmp_path: Path, monkeypatch) -> Path:
    db_file = tmp_path / "sync_test.db"
    monkeypatch.setenv("CODEMENTOR_DB_PATH", str(db_file))
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    init_db(db_file)
    seed_questions(get_all_questions(), db_path=db_file)
    seed_all_batches(db_path=db_file)
    return db_file


def test_draft_items_hidden_and_vague_descriptions_rejected(tmp_path: Path, monkeypatch) -> None:
    db_file = _setup_db(tmp_path, monkeypatch)

    vague, err = validate_bank_item(
        {
            "title": "Vague Task",
            "description": "Write a program to solve the given problem cleanly.",
            "topic": "Arrays",
            "difficulty": "Easy",
            "question_type": "Coding",
            "sample_tests": [{"input": "1\n", "expected_output": "1"}, {"input": "2\n", "expected_output": "2"}],
        }
    )
    assert vague is None and "vague" in err.lower()

    draft_file = tmp_path / "draft_batch.jsonl"
    draft_item = {
        "id": "CM-DRF-001",
        "title": "Unpublished Draft Item",
        "description": "This draft problem should stay hidden from students until validated.",
        "topic": "Arrays",
        "difficulty": "Easy",
        "question_type": "Conceptual",
        "correct_answer": "Draft explanation.",
        "quality_status": "Draft",
    }
    draft_file.write_text(json.dumps(draft_item) + "\n", encoding="utf-8")
    seed_all_batches(db_path=db_file, files=[draft_file], include_legacy=False)

    assert get_public_bank_problem("CM-DRF-001", db_path=db_file) is None
    assert get_public_bank_problem("CM-DRF-001", include_drafts=True, db_path=db_file) is not None
    listed = query_question_bank(1, search="Unpublished Draft Item", db_path=db_file)
    assert listed["total"] == 0


def test_new_problem_appears_in_both_practice_and_ai_tutor_and_progress_persists(tmp_path: Path, monkeypatch) -> None:
    db_file = _setup_db(tmp_path, monkeypatch)

    # Record progress before re-seeding
    record_bank_progress(student_id=1, problem_id="CM-ARR-101", passed=True, verdict="correct", db_path=db_file)

    # Import a brand-new problem
    new_file = tmp_path / "new_sync.jsonl"
    new_item = {
        "id": "CM-SYN-999",
        "title": "Zeroes Count Challenge Sync",
        "description": "Read N space-separated integers and print how many elements are equal to zero.",
        "topic": "Arrays",
        "difficulty": "Easy",
        "question_type": "Coding",
        "input_format": "One line of space-separated integers.",
        "output_format": "Single integer count of zeroes.",
        "constraints": ["1 <= N <= 1000"],
        "sample_tests": [
            {"input": "0 1 0 2\n", "expected_output": "2"},
            {"input": "1 2 3\n", "expected_output": "0"},
        ],
        "solution_code": "print(input().split().count('0'))\n",
        "quality_status": "Published",
    }
    new_file.write_text(json.dumps(new_item) + "\n", encoding="utf-8")
    seed_all_batches(db_path=db_file, files=[new_file], include_legacy=False)

    # Re-seed with update_existing=True and ensure progress is preserved
    seed_all_batches(db_path=db_file, update_existing=True)
    prog_check = get_public_bank_problem("CM-ARR-101", student_id=1, db_path=db_file)
    assert prog_check is not None and prog_check["status"] == "solved"
    assert len(prog_check["examples"]) >= 2

    # Authenticate as a real verified user (no auth bypass)
    captured: dict[str, str] = {}
    with patch.object(auth_service, "send_verification_email", lambda *a: (captured.update({"otp": a[2]}) or (True, "ok"))):
        auth_service.register_user("Sync Student", "sync@example.com", "SyncPass!123", "SyncPass!123", db_path=db_file)
    auth_service.verify_email_code("sync@example.com", captured["otp"], db_path=db_file)
    login_res = auth_service.login_user("sync@example.com", "SyncPass!123", db_path=db_file)

    # Verify BOTH Practice and AI Tutor can open the exact same newly imported ID
    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=25)
    at.session_state["auth_session_token"] = login_res["session_token"]
    at.session_state["active_bank_problem_id"] = "CM-SYN-999"
    at.run()

    at.sidebar.radio[0].set_value("Challenges").run()
    assert not at.exception
    assert any("CM-SYN-999" in m.value for m in at.markdown)

    at.sidebar.radio[0].set_value("AI Tutor").run()
    assert not at.exception
    assert any("CM-SYN-999" in m.value for m in at.markdown)

