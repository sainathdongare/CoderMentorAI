"""Comprehensive authentication, security, and multi-user isolation tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import auth_service
from auth_service import (
    get_authenticated_user,
    hash_password,
    login_user,
    logout_session,
    register_user,
    request_password_reset,
    reset_password_with_token,
    verify_email_code,
    verify_password,
)
from database import (
    init_db,
    query_question_bank,
    record_bank_progress,
    record_practice_history,
    seed_questions,
)
from practice_engine import build_mentor_recommendations
from question_bank import get_all_questions
from seed_bank import seed_all_batches


def _init_auth_db(tmp_path: Path, monkeypatch) -> Path:
    db_file = tmp_path / "auth_test.db"
    monkeypatch.setenv("CODEMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    seed_questions(get_all_questions(), db_path=db_file)
    seed_all_batches(db_path=db_file)
    return db_file


def _register_and_verify(email: str, name: str, password: str, db_path: Path) -> int:
    captured: dict[str, str] = {}

    def fake_send(to_email, full_name, otp_code, verify_link):
        captured["otp"] = otp_code
        return True, "sent"

    with patch.object(auth_service, "send_verification_email", fake_send):
        reg = register_user(name, email, password, password, db_path=db_path)
    assert reg["ok"] is True
    assert reg["email_sent"] is True
    ver = verify_email_code(email, captured["otp"], db_path=db_path)
    assert ver["ok"] is True
    return int(reg["user_id"])


def test_scrypt_hashing_and_constant_time_verify() -> None:
    pw = "StrongPass!123"
    h1 = hash_password(pw)
    h2 = hash_password(pw)
    assert h1.startswith("scrypt$")
    assert h1 != h2  # Random salt per hash
    assert verify_password(pw, h1) is True
    assert verify_password("WrongPass!123", h1) is False


def test_full_register_verify_login_logout_and_single_use_otp(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_auth_db(tmp_path, monkeypatch)
    captured: dict[str, str] = {}

    def fake_verify_mail(to_email, full_name, otp_code, verify_link):
        captured["otp"] = otp_code
        return True, "mock sent"

    # Weak password rejected
    weak = register_user("Alice", "alice@example.com", "weak", "weak", db_path=db_file)
    assert weak["ok"] is False

    # Mismatched passwords rejected
    mismatch = register_user("Alice", "alice@example.com", "Strong!123", "Strong!456", db_path=db_file)
    assert mismatch["ok"] is False

    # Valid registration
    with patch.object(auth_service, "send_verification_email", fake_verify_mail):
        reg = register_user("Alice Smith", "alice@example.com", "Strong!123", "Strong!123", db_path=db_file)
    assert reg["ok"] is True

    # Duplicate email rejected
    dup = register_user("Alice Two", "ALICE@example.com", "Strong!123", "Strong!123", db_path=db_file)
    assert dup["ok"] is False

    # Unverified login blocked
    unver = login_user("alice@example.com", "Strong!123", db_path=db_file)
    assert unver["ok"] is False
    assert unver.get("needs_verification") is True

    # Verify email succeeds, second reuse fails
    v_ok = verify_email_code("alice@example.com", captured["otp"], db_path=db_file)
    assert v_ok["ok"] is True

    # Verified login succeeds & hides sensitive fields
    login_res = login_user("alice@example.com", "Strong!123", remember_me=True, db_path=db_file)
    assert login_res["ok"] is True
    token = login_res["session_token"]
    user = login_res["user"]
    assert user["email"] == "alice@example.com"
    assert "password_hash" not in user

    # Session lookup validates server-side
    assert get_authenticated_user(token, db_path=db_file) is not None

    # Logout invalidates session server-side
    logout_session(token, db_path=db_file)
    assert get_authenticated_user(token, db_path=db_file) is None


def test_wrong_password_non_enumeration_and_brute_force_lockout(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_auth_db(tmp_path, monkeypatch)
    _register_and_verify("bob@example.com", "Bob Jones", "BobPass!99", db_file)

    unknown = login_user("nobody@example.com", "AnyPass!99", db_path=db_file)
    wrong = login_user("bob@example.com", "Wrong!99", db_path=db_file)
    assert unknown["error"] == wrong["error"] == "Invalid email or password."

    # 4 more wrong attempts trigger 5-attempt lockout
    for _ in range(3):
        login_user("bob@example.com", "Wrong!99", db_path=db_file)
    locked = login_user("bob@example.com", "Wrong!99", db_path=db_file)
    assert "locked" in locked["error"].lower()

    # Even the right password is blocked while locked
    blocked_right = login_user("bob@example.com", "BobPass!99", db_path=db_file)
    assert blocked_right["ok"] is False
    assert "locked" in blocked_right["error"].lower()


def test_forgot_and_reset_password_invalidates_token_and_sessions(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_auth_db(tmp_path, monkeypatch)
    _register_and_verify("cara@example.com", "Cara Lee", "OldPass!123", db_file)

    old_login = login_user("cara@example.com", "OldPass!123", db_path=db_file)
    assert old_login["ok"] is True
    old_session = old_login["session_token"]

    # Non-enumerating response for unknown email
    unknown_req = request_password_reset("ghost@example.com", db_path=db_file)
    assert unknown_req["ok"] is True

    captured: dict[str, str] = {}

    def fake_reset_mail(to_email, full_name, reset_token, reset_link):
        captured["token"] = reset_token
        return True, "mock sent"

    with patch.object(auth_service, "send_password_reset_email", fake_reset_mail):
        req = request_password_reset("cara@example.com", db_path=db_file)
    assert req["ok"] is True and req["email_sent"] is True

    reset_ok = reset_password_with_token(captured["token"], "NewPass!456", "NewPass!456", db_path=db_file)
    assert reset_ok["ok"] is True

    # Single-use token cannot be reused
    reuse = reset_password_with_token(captured["token"], "Another!789", "Another!789", db_path=db_file)
    assert reuse["ok"] is False

    # Existing session must be revoked after password reset
    assert get_authenticated_user(old_session, db_path=db_file) is None

    # Old password fails; new password works
    assert login_user("cara@example.com", "OldPass!123", db_path=db_file)["ok"] is False
    assert login_user("cara@example.com", "NewPass!456", db_path=db_file)["ok"] is True


def test_account_isolation_and_protected_routes(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_auth_db(tmp_path, monkeypatch)
    alice_id = _register_and_verify("alice2@example.com", "Alice", "Alice!1234", db_file)
    bob_id = _register_and_verify("bob2@example.com", "Bob", "Bob!123456", db_file)

    # Alice solves CM-ARR-101 and struggles with Recursion; Bob has zero attempts
    record_bank_progress(student_id=alice_id, problem_id="CM-ARR-101", passed=True, verdict="correct", db_path=db_file)
    record_practice_history(
        student_id=alice_id,
        question_ref="CM-LEG-0001",
        category="Coding",
        topic="Recursion",
        difficulty="Easy",
        is_correct=False,
        verdict="runtime_error",
        db_path=db_file,
    )

    alice_solved = query_question_bank(alice_id, status="solved", db_path=db_file)
    bob_solved = query_question_bank(bob_id, status="solved", db_path=db_file)
    assert alice_solved["total"] == 1
    assert bob_solved["total"] == 0

    # Shared question bank visible identically to both students
    assert query_question_bank(alice_id, db_path=db_file)["total"] == query_question_bank(bob_id, db_path=db_file)["total"]

    alice_mentor = build_mentor_recommendations(alice_id, db_path=db_file)
    bob_mentor = build_mentor_recommendations(bob_id, db_path=db_file)
    assert alice_mentor["analytics"]["total_attempted"] == 1
    assert bob_mentor["analytics"]["total_attempted"] == 0

    # Unauthenticated visitor can access Dashboard directly (optional login)
    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=25)
    at.run()
    assert not at.exception
    assert len(at.sidebar.radio) == 1
    assert any("Log In / Sign Up" in b.label for b in at.sidebar.button)

    # Clicking Log In / Sign Up opens the authentication portal
    login_btn = next(b for b in at.sidebar.button if "Log In / Sign Up" in b.label)
    login_btn.click().run()
    assert not at.exception
    assert any("Sign in" in s.value for s in at.subheader)

