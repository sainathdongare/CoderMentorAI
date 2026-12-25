"""Tests for Learn Programming empty/comment guard, valid submission, and Next Question flow."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import auth_service
from database import get_learning_progress, init_db, seed_questions
from pages.learn import get_next_question_id, has_executable_python_code
from question_bank import get_all_questions


def test_has_executable_python_code_helper() -> None:
    assert has_executable_python_code("") is False
    assert has_executable_python_code("   \n\t\n") is False
    assert has_executable_python_code("# only a comment") is False
    assert has_executable_python_code("# line 1\n   # line 2\n") is False
    assert has_executable_python_code("# comment\nprint('hi')") is True
    assert has_executable_python_code("x = 1") is True


def test_get_next_question_id_helper() -> None:
    seq = [1, 2, 5]
    assert get_next_question_id(1, seq) == 2
    assert get_next_question_id(2, seq) == 5
    assert get_next_question_id(5, seq) is None
    assert get_next_question_id(99, seq) is None


def test_learn_flow_empty_comment_valid_and_next_question(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "test_flow.db"
    monkeypatch.setenv("CODEMENTOR_DB_PATH", str(db_file))
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    init_db(db_file)
    seed_questions(get_all_questions(), db_path=db_file)

    captured: dict[str, str] = {}
    with patch.object(auth_service, "send_verification_email", lambda *a: (captured.update({"otp": a[2]}) or (True, "ok"))):
        reg = auth_service.register_user("Flow Student", "flow@example.com", "FlowPass!123", "FlowPass!123", db_path=db_file)
    auth_service.verify_email_code("flow@example.com", captured["otp"], db_path=db_file)
    login_res = auth_service.login_user("flow@example.com", "FlowPass!123", db_path=db_file)
    uid = int(reg["user_id"])

    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=20)
    at.session_state["auth_session_token"] = login_res["session_token"]
    at.run()
    at.sidebar.radio[0].set_value("AI Tutor").run()
    assert not at.exception

    # 1. Empty code -> Run Code & Submit Answer show warning and record 0 attempts
    at.session_state["editor_code"] = "   \n  "
    at.button[0].click().run()  # Run Code
    assert any("Write some Python code first." in w.value for w in at.warning)

    at.session_state["editor_code"] = "   \n  "
    at.button[1].click().run()  # Submit Answer
    assert any("Write some Python code first." in w.value for w in at.warning)
    prog = get_learning_progress(uid, db_path=db_file)
    assert all(p["attempts_count"] == 0 for p in prog)

    # 2. Comment-only code -> Run Code & Submit Answer show warning and record 0 attempts
    at.session_state["editor_code"] = "# Read the name\n# Print greeting\n"
    at.button[0].click().run()  # Run Code
    assert any("Write some Python code first." in w.value for w in at.warning)

    at.session_state["editor_code"] = "# Read the name\n# Print greeting\n"
    at.button[1].click().run()  # Submit Answer
    assert any("Write some Python code first." in w.value for w in at.warning)
    prog = get_learning_progress(uid, db_path=db_file)
    assert all(p["attempts_count"] == 0 for p in prog)

    # 3. Valid code -> Submit Answer passes, keeps code, and shows Next Question button
    valid_solution = "name = input().strip()\nprint(f'Welcome, {name}!')"
    at.session_state["editor_code"] = valid_solution
    at.button[1].click().run()  # Submit Answer
    assert not at.exception
    assert any("All 2/2 test cases passed!" in s.value for s in at.success)
    assert at.session_state["editor_code"] == valid_solution

    next_btns = [b for b in at.button if "Next Question" in b.label]
    assert len(next_btns) == 1

    # 4. Click Next Question -> opens Question #2
    next_btns[0].click().run()
    assert not at.exception
    assert at.session_state["selected_question_id"] == 2

    # 5. On last question in sequence -> shows Back to Practice Questions and navigates there
    at.session_state["practice_sequence_ids"] = [42]
    at.session_state["selected_question_id"] = 42
    at.run()
    q42 = next(q for q in get_all_questions() if q["id"] == 42)
    at.session_state["editor_code"] = q42["solution_code"]
    at.button[1].click().run()  # Submit Answer on Q42
    assert not at.exception
    back_btns = [b for b in at.button if "Back to Challenges" in b.label]
    assert len(back_btns) == 1

    back_btns[0].click().run()
    assert at.session_state["nav_page"] == "Challenges"
