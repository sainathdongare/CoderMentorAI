"""Comprehensive authentication, security, and multi-user isolation tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from streamlit.testing.v1 import AppTest

from auth_service import (
    REMEMBER_ME_DAYS,
    SESSION_HOURS,
    _hash_token,
    change_password,
    get_authenticated_user,
    hash_password,
    login_user,
    logout_session,
    register_user,
    verify_password,
)
from database import (
    get_connection,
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


def _register_user(email: str, name: str, password: str, db_path: Path) -> int:
    reg = register_user(name, email, password, password, db_path=db_path)
    assert reg["ok"] is True
    return int(reg["user_id"])


def test_scrypt_hashing_and_constant_time_verify() -> None:
    pw = "StrongPass!123"
    h1 = hash_password(pw)
    h2 = hash_password(pw)
    assert h1.startswith("scrypt$")
    assert h1 != h2  # Random salt per hash
    assert verify_password(pw, h1) is True
    assert verify_password("WrongPass!123", h1) is False


def test_register_duplicate_login_remember_me_and_logout(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_auth_db(tmp_path, monkeypatch)

    # Weak password rejected
    weak = register_user("Alice", "alice@example.com", "weak", "weak", db_path=db_file)
    assert weak["ok"] is False

    # Mismatched passwords rejected
    mismatch = register_user("Alice", "alice@example.com", "Strong!123", "Strong!456", db_path=db_file)
    assert mismatch["ok"] is False

    # Valid registration works with no email configuration or verification step
    reg = register_user("Alice Smith", "alice@example.com", "Strong!123", "Strong!123", db_path=db_file)
    assert reg["ok"] is True
    assert "log in" in reg["message"].lower()

    # Duplicate email rejected (case-insensitive) with required message
    dup = register_user("Alice Two", "ALICE@example.com", "Strong!123", "Strong!123", db_path=db_file)
    assert dup["ok"] is False
    assert dup["error"] == "This account already exists. Please log in."
    assert dup.get("already_exists") is True

    # Immediate login with correct credentials succeeds without email verification
    short_login = login_user("alice@example.com", "Strong!123", remember_me=False, db_path=db_file)
    assert short_login["ok"] is True
    short_token = short_login["session_token"]
    user = short_login["user"]
    assert user["email"] == "alice@example.com"
    assert "password_hash" not in user
    assert "is_email_verified" not in user

    # Remember Me creates a 30-day session vs 24-hour default session
    rm_login = login_user("alice@example.com", "Strong!123", remember_me=True, db_path=db_file)
    assert rm_login["ok"] is True
    rm_token = rm_login["session_token"]

    with get_connection(db_file) as conn:
        short_row = conn.execute(
            "SELECT remember_me, expires_at FROM auth_sessions WHERE session_token_hash = ?",
            (_hash_token(short_token),),
        ).fetchone()
        rm_row = conn.execute(
            "SELECT remember_me, expires_at FROM auth_sessions WHERE session_token_hash = ?",
            (_hash_token(rm_token),),
        ).fetchone()

    now = datetime.now(timezone.utc)
    short_exp = datetime.strptime(short_row["expires_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    rm_exp = datetime.strptime(rm_row["expires_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    assert short_row["remember_me"] == 0
    assert rm_row["remember_me"] == 1
    assert timedelta(hours=SESSION_HOURS - 1) <= (short_exp - now) <= timedelta(hours=SESSION_HOURS + 1)
    assert timedelta(days=REMEMBER_ME_DAYS - 1) <= (rm_exp - now) <= timedelta(days=REMEMBER_ME_DAYS + 1)

    # Session lookup validates server-side
    assert get_authenticated_user(rm_token, db_path=db_file) is not None

    # Logout invalidates session server-side
    logout_session(rm_token, db_path=db_file)
    assert get_authenticated_user(rm_token, db_path=db_file) is None


def test_wrong_password_non_enumeration_and_brute_force_lockout(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_auth_db(tmp_path, monkeypatch)
    _register_user("bob@example.com", "Bob Jones", "BobPass!99", db_file)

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


def test_existing_unverified_user_can_login_without_migration(tmp_path: Path, monkeypatch) -> None:
    """Existing database rows with is_email_verified = 0 must log in cleanly with their password."""
    db_file = _init_auth_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    pw_hash = hash_password("LegacyPass!42")
    with get_connection(db_file) as conn:
        conn.execute(
            """
            INSERT INTO students (
                name, email, password_hash, is_email_verified,
                learning_level, theme, daily_goal, hint_preference,
                created_at, updated_at
            ) VALUES (?, ?, ?, 0, 'Beginner', 'dark', 3, 'Guided', ?, ?)
            """,
            ("Legacy User", "legacy@example.com", pw_hash, now, now),
        )

    res = login_user("legacy@example.com", "LegacyPass!42", db_path=db_file)
    assert res["ok"] is True
    assert res["user"]["email"] == "legacy@example.com"
    assert get_authenticated_user(res["session_token"], db_path=db_file) is not None


def test_change_password_requires_current_and_revokes_other_sessions(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_auth_db(tmp_path, monkeypatch)
    uid = _register_user("cara@example.com", "Cara Lee", "OldPass!123", db_file)

    session_keep = login_user("cara@example.com", "OldPass!123", db_path=db_file)["session_token"]
    session_other = login_user("cara@example.com", "OldPass!123", remember_me=True, db_path=db_file)["session_token"]

    # Wrong current password rejected
    bad_cur = change_password(uid, "Wrong!123", "NewPass!456", "NewPass!456", current_session_token=session_keep, db_path=db_file)
    assert bad_cur["ok"] is False

    # Weak / mismatched / unchanged new password rejected
    weak = change_password(uid, "OldPass!123", "weak", "weak", current_session_token=session_keep, db_path=db_file)
    assert weak["ok"] is False
    mismatch = change_password(uid, "OldPass!123", "NewPass!456", "NewPass!789", current_session_token=session_keep, db_path=db_file)
    assert mismatch["ok"] is False
    same = change_password(uid, "OldPass!123", "OldPass!123", "OldPass!123", current_session_token=session_keep, db_path=db_file)
    assert same["ok"] is False

    # Valid password change succeeds
    changed = change_password(
        uid,
        "OldPass!123",
        "NewPass!456",
        "NewPass!456",
        current_session_token=session_keep,
        db_path=db_file,
    )
    assert changed["ok"] is True

    # Current session stays active; other sessions are revoked
    assert get_authenticated_user(session_keep, db_path=db_file) is not None
    assert get_authenticated_user(session_other, db_path=db_file) is None

    # Old password fails; new password works
    assert login_user("cara@example.com", "OldPass!123", db_path=db_file)["ok"] is False
    assert login_user("cara@example.com", "NewPass!456", db_path=db_file)["ok"] is True


def test_account_isolation_and_ui_auth_flows(tmp_path: Path, monkeypatch) -> None:
    db_file = _init_auth_db(tmp_path, monkeypatch)
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    alice_id = _register_user("alice2@example.com", "Alice", "Alice!1234", db_file)
    bob_id = _register_user("bob2@example.com", "Bob", "Bob!123456", db_file)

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

    assert query_question_bank(alice_id, status="solved", db_path=db_file)["total"] == 1
    assert query_question_bank(bob_id, status="solved", db_path=db_file)["total"] == 0
    assert query_question_bank(alice_id, db_path=db_file)["total"] == query_question_bank(bob_id, db_path=db_file)["total"]

    assert build_mentor_recommendations(alice_id, db_path=db_file)["analytics"]["total_attempted"] == 1
    assert build_mentor_recommendations(bob_id, db_path=db_file)["analytics"]["total_attempted"] == 0

    # Unauthenticated visitor can access Dashboard directly (optional login)
    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=25)
    at.run()
    assert not at.exception
    assert len(at.sidebar.radio) == 1
    assert any("Log In / Sign Up" in b.label for b in at.sidebar.button)

    # Clicking Log In / Sign Up opens the clean authentication portal without email warnings or OTP buttons
    login_btn = next(b for b in at.sidebar.button if "Log In / Sign Up" in b.label)
    login_btn.click().run()
    assert not at.exception
    assert any("Sign in" in s.value for s in at.subheader)
    assert not any("RESEND_API_KEY" in i.value for i in at.info)
    assert not any("Forgot password" in b.label for b in at.button)

    # Log in via UI form redirects to Dashboard with user's name & Log Out button
    at.text_input[0].set_value("alice2@example.com")
    at.text_input[1].set_value("Alice!1234")
    submit_login = next(b for b in at.button if b.label == "Log In")
    submit_login.click().run()
    assert not at.exception
    assert at.session_state["nav_page"] == "Dashboard"
    assert any("Log Out" in b.label for b in at.sidebar.button)

    # Settings shows Change Password (no Resend email section)
    at.sidebar.radio[0].set_value("Settings").run()
    assert not at.exception
    assert any("Change Password" in s.value for s in at.subheader)
    assert not any("Resend" in s.value for s in at.subheader)

    # Logout returns to Guest Mode
    logout_btn = next(b for b in at.sidebar.button if b.label == "Log Out")
    logout_btn.click().run()
    assert not at.exception
    assert any("Log In / Sign Up" in b.label for b in at.sidebar.button)
