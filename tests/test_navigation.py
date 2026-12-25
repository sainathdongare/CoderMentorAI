"""Tests for single custom sidebar navigation and all 7 page renders."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import auth_service
from app import NAV_ITEMS
from database import init_db, seed_questions
from question_bank import get_all_questions
from seed_bank import seed_all_batches


def _login_test_session(tmp_path: Path, monkeypatch) -> str:
    db_file = tmp_path / "nav_test.db"
    monkeypatch.setenv("CODEMENTOR_DB_PATH", str(db_file))
    init_db(db_file)
    seed_questions(get_all_questions(), db_path=db_file)
    seed_all_batches(db_path=db_file)
    captured: dict[str, str] = {}
    with patch.object(auth_service, "send_verification_email", lambda *a: (captured.update({"otp": a[2]}) or (True, "ok"))):
        auth_service.register_user("Nav Tester", "nav@example.com", "NavPass!123", "NavPass!123", db_path=db_file)
    auth_service.verify_email_code("nav@example.com", captured["otp"], db_path=db_file)
    res = auth_service.login_user("nav@example.com", "NavPass!123", db_path=db_file)
    return str(res["session_token"])


def test_sidebar_auto_navigation_disabled() -> None:
    config_file = Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml"
    assert config_file.exists()
    content = config_file.read_text(encoding="utf-8")
    assert "showSidebarNavigation = false" in content


def test_all_seven_navigation_pages_load_without_errors(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    token = _login_test_session(tmp_path, monkeypatch)
    app_path = str(Path(__file__).resolve().parent.parent / "app.py")
    at = AppTest.from_file(app_path, default_timeout=25)
    at.session_state["auth_session_token"] = token
    at.run()
    assert not at.exception
    assert len(at.sidebar.radio) == 1

    radio = at.sidebar.radio[0]
    assert list(radio.options) == NAV_ITEMS
    assert len(NAV_ITEMS) == 7

    for page_name in NAV_ITEMS:
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception, f"Page '{page_name}' raised an exception: {at.exception}"
        assert len(at.title) >= 1 or len(at.markdown) >= 1, f"Page '{page_name}' rendered blank"
