"""Settings page for CodeMentor AI."""

from __future__ import annotations

import streamlit as st

from ai_tutor import get_ai_mode, test_gemini_connection
from database import get_student, reset_student_progress, update_student
from email_service import get_configured_provider, test_email_connection


def render_settings(student_id: int = 1) -> None:
    """Render application preferences, theme switcher, AI mode status, and data reset."""
    student = get_student(student_id)
    if not student:
        st.error("Student settings not found.")
        return

    st.title("Settings")
    st.caption("Customize appearance, tutor behavior, and local database options.")

    with st.form("settings_form"):
        theme_choice = st.radio(
            "Color Theme",
            options=["dark", "light"],
            index=0 if student.get("theme", "dark") == "dark" else 1,
            format_func=lambda t: "Dark Mode" if t == "dark" else "Light Mode",
            horizontal=True,
        )
        hint_pref = st.selectbox(
            "Tutor Guidance Style",
            options=["Guided", "Minimal Hints", "Detailed Explanations"],
            index=["Guided", "Minimal Hints", "Detailed Explanations"].index(
                student.get("hint_preference", "Guided")
                if student.get("hint_preference", "Guided") in ["Guided", "Minimal Hints", "Detailed Explanations"]
                else "Guided"
            ),
        )
        if st.form_submit_button("Apply Settings", type="primary"):
            update_student(student_id, theme=theme_choice, hint_preference=hint_pref)
            st.success("Settings saved!")
            st.rerun()

    st.divider()
    st.subheader("AI Tutor Engine Status")
    mode = get_ai_mode()
    if mode == "rule_based":
        st.info(
            "**Active Engine:** Local Rule-Based + AST Tutor (Offline Fallback). "
            "Add `GEMINI_API_KEY` to `.env` to enable Gemini Flash."
        )
    else:
        st.success("**Active Engine:** Gemini Flash (Free-Tier SDK) with Rule-Based Fallback")

    if st.button("Test Gemini API Connection"):
        ok, status_msg = test_gemini_connection()
        if ok:
            st.success(status_msg)
        else:
            st.warning(status_msg)

    st.divider()
    st.subheader("Transactional Email Status (Resend)")
    email_provider = get_configured_provider()
    if email_provider:
        st.success(f"**Active Provider:** {email_provider.upper()} (credentials loaded from backend `.env`)")
    else:
        st.info(
            "Resend is not configured yet. Add `RESEND_API_KEY` and `EMAIL_FROM` "
            "(for testing: `CodeMentor AI <onboarding@resend.dev>`) to `.env`."
        )
    test_recipient = st.text_input(
        "Send test email to",
        value=student.get("email", ""),
        placeholder="you@example.com",
        key="settings_test_email_to",
    )
    if st.button("Send Test Email", disabled=not bool(email_provider)):
        ok_mail, mail_msg = test_email_connection(test_recipient)
        if ok_mail:
            st.success(mail_msg)
        else:
            st.warning(mail_msg)

    st.divider()
    st.subheader("Reset Learning Progress")
    st.warning("This will permanently delete all your attempts, topic scores, and tutor chat history.")
    confirm_reset = st.checkbox("I understand and want to reset all my progress.")
    if st.button("Reset All Progress", disabled=not confirm_reset):
        reset_student_progress(student_id)
        st.session_state.pop("active_qid", None)
        st.session_state.pop("last_run_result", None)
        st.session_state.pop("last_suite_result", None)
        st.success("All progress has been reset.")
        st.rerun()
