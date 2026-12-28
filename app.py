"""Main Streamlit entry point for CodeMentor AI – Your Personal Adaptive Coding Tutor."""

from __future__ import annotations

from pathlib import Path
import time

from dotenv import load_dotenv
import streamlit as st

from ai_tutor import get_ai_mode
from auth_service import get_authenticated_user, logout_session
from database import get_student, init_db, seed_questions
from pages.assessment import render_assessment
from pages.auth import render_auth_page
from pages.dashboard import render_dashboard
from pages.learn import render_learn, render_playground
from pages.memory import render_memory_page
from pages.practice import render_practice
from pages.settings import render_settings
from pages.weaknesses import render_weaknesses
from question_bank import get_all_questions
from seed_bank import seed_all_batches

load_dotenv(dotenv_path=Path(__file__).resolve().parent / ".env", override=False)

NAV_ITEMS = [
    "Dashboard",
    "Code Playground",
    "AI Tutor",
    "Challenges",
    "Learning Path",
    "Skill Assessment",
    "Memory Manager",
    "Settings",
]


def _bootstrap() -> None:
    """Initialize SQLite schema and ensure the central question_bank is seeded idempotently."""
    if not st.session_state.get("db_initialized"):
        init_db()
        seed_questions(get_all_questions())
        seed_all_batches(include_legacy=True)
        st.session_state["db_initialized"] = True


def _apply_theme_and_css(theme: str) -> None:
    """Inject Google Fonts, custom CSS (keeping @import first), and light/dark theme variables."""
    css_path = Path(__file__).resolve().parent / "assets" / "style.css"
    base_css = css_path.read_text(encoding="utf-8") if css_path.exists() else ""

    if theme == "light":
        vars_css = """
        :root {
            --cm-card-bg: #ffffff;
            --cm-border: rgba(99, 102, 241, 0.18);
        }
        .stApp {
            background-color: #f8fafc;
            color: #0f172a;
        }
        """
    else:
        vars_css = """
        :root {
            --cm-card-bg: #1A1B21;
            --cm-border: #3D494C;
        }
        .stApp {
            background-color: #111318 !important;
            color: #E2E2E9 !important;
        }
        [data-testid="stSidebar"] {
            background-color: #0C0E13 !important;
            border-right: 1px solid #3D494C !important;
        }
        """

    fonts_html = (
        '<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
        '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700'
        '&family=JetBrains+Mono:wght@400;500;600'
        '&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet">'
    )
    st.markdown(fonts_html, unsafe_allow_html=True)
    st.html(f"<style>{base_css}\n{vars_css}</style>")


def main() -> None:
    st.set_page_config(
        page_title="CodeMentor AI – Adaptive Coding Tutor",
        page_icon="🎓",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    _bootstrap()

    # Optional authentication: validate session if present, otherwise allow Guest access
    session_token = st.session_state.get("auth_session_token")
    current_user = get_authenticated_user(session_token)
    if session_token and current_user is None:
        st.session_state.pop("auth_session_token", None)

    # Open the auth portal when explicitly requested
    qp_auth = st.query_params.get("auth_view")
    if (st.session_state.get("show_auth_page") or qp_auth in ("login", "register")) and current_user is None:
        _apply_theme_and_css("dark")
        st.markdown("<style>[data-testid='stSidebar']{display:none;}</style>", unsafe_allow_html=True)
        render_auth_page()
        return

    is_authenticated = current_user is not None
    if is_authenticated:
        student_id = int(current_user["id"])
        student = current_user
    else:
        student_id = 1
        student = get_student(student_id) or {"name": "Guest Learner", "theme": "dark", "learning_level": "Beginner"}
    _apply_theme_and_css(student.get("theme", "dark"))

    if "session_start_ts" not in st.session_state:
        st.session_state["session_start_ts"] = time.time()
    active_mins = max(0, int((time.time() - st.session_state["session_start_ts"]) // 60))

    if "nav_page" not in st.session_state or st.session_state["nav_page"] not in NAV_ITEMS:
        st.session_state["nav_page"] = "Dashboard"

    initials = "".join(part[0] for part in str(student.get("name", "AL")).split()[:2]).upper() or "AL"
    engine_name = "Gemini Flash" if get_ai_mode() == "gemini" else "Rule-Based"
    level_name = student.get("learning_level", "Beginner")

    with st.sidebar:
        st.markdown(
            """
            <div class="cm-sidebar-brand">
                <div class="cm-sidebar-logo">
                    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#002A33" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M22 10L12 5 2 10l10 5 10-5z"/>
                        <path d="M6 12v5c0 1.66 2.69 3 6 3s6-1.34 6-3v-5"/>
                    </svg>
                </div>
                <div class="cm-sidebar-brand-text">
                    <div class="cm-sidebar-title">CodeMentor AI</div>
                    <div class="cm-sidebar-subtitle">Adaptive Tutor</div>
                </div>
            </div>
            <div class="cm-sidebar-section">Main Menu</div>
            """,
            unsafe_allow_html=True,
        )

        selected_page = st.radio(
            "Navigation",
            options=NAV_ITEMS,
            index=NAV_ITEMS.index(st.session_state["nav_page"]),
            label_visibility="collapsed",
        )
        if selected_page != st.session_state["nav_page"]:
            st.session_state["nav_page"] = selected_page
            st.rerun()

        display_name = student["name"] if is_authenticated else "Guest Mode"
        status_line = f"{level_name} · <span class='cm-status-dot'></span> {engine_name}" if is_authenticated else "Not signed in"
        avatar_text = initials if is_authenticated else "GL"
        with st.container(border=True):
            st.markdown(
                f"""
                <span class="cm-sidebar-card-anchor"></span>
                <div class="cm-sidebar-profile">
                    <div class="cm-sidebar-avatar">{avatar_text}</div>
                    <div style="min-width:0;">
                        <div class="cm-sidebar-profile-name">{display_name}</div>
                        <div class="cm-sidebar-profile-status">{status_line}</div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if is_authenticated:
                if st.button("Log Out", key="sidebar_logout_btn", use_container_width=True):
                    logout_session(st.session_state.get("auth_session_token"))
                    for key in (
                        "auth_session_token",
                        "show_auth_page",
                        "active_bank_problem_id",
                        "active_bank_state_id",
                        "selected_question_id",
                        "tutor_sessions",
                        "bank_tutor_chats",
                        "editor_code",
                        "last_run_result",
                        "last_suite_result",
                    ):
                        st.session_state.pop(key, None)
                    st.session_state["nav_page"] = "Dashboard"
                    st.rerun()
            else:
                if st.button("Log In / Sign Up", key="sidebar_login_btn", type="primary", use_container_width=True):
                    st.session_state["show_auth_page"] = True
                    st.session_state["auth_view"] = "login"
                    st.rerun()

    page = st.session_state["nav_page"]
    if page == "Dashboard":
        render_dashboard(student_id)
    elif page == "Code Playground":
        render_playground(student_id)
    elif page == "AI Tutor":
        st.session_state["learn_mode"] = "Challenge Mode"
        render_learn(student_id)
    elif page == "Challenges":
        render_practice(student_id)
    elif page == "Learning Path":
        render_weaknesses(student_id)
    elif page == "Skill Assessment":
        render_assessment(student_id)
    elif page == "Memory Manager":
        render_memory_page(student_id)
    elif page == "Settings":
        render_settings(student_id)


if __name__ == "__main__":
    main()
