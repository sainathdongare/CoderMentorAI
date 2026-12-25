"""Authentication pages (Login, Register, Verify Email, Forgot & Reset Password) for CodeMentor AI."""

from __future__ import annotations

import streamlit as st

from auth_service import (
    login_user,
    register_user,
    request_password_reset,
    resend_verification_code,
    reset_password_with_token,
    verify_email_code,
)
from email_service import is_email_configured


def _set_auth_view(view: str) -> None:
    st.session_state["auth_view"] = view
    st.rerun()


def render_auth_page() -> None:
    """Render the responsive authentication portal matching CodeMentor AI's dark theme."""
    # Support deep links from verification/reset emails (?auth_view=verify&email=...&code=... or ?auth_view=reset&token=...)
    qp = st.query_params
    if "auth_view" in qp and qp.get("auth_view") in ("login", "register", "verify", "forgot", "reset"):
        if "auth_view" not in st.session_state:
            st.session_state["auth_view"] = str(qp.get("auth_view"))
        if qp.get("email") and "auth_pending_email" not in st.session_state:
            st.session_state["auth_pending_email"] = str(qp.get("email"))
        if qp.get("code") and "auth_pending_code" not in st.session_state:
            st.session_state["auth_pending_code"] = str(qp.get("code"))
        if qp.get("token") and "auth_pending_reset_token" not in st.session_state:
            st.session_state["auth_pending_reset_token"] = str(qp.get("token"))

    view = st.session_state.get("auth_view", "login")

    _, center, _ = st.columns([1, 1.45, 1])
    with center:
        st.markdown(
            """
            <div style="text-align:center;margin:1.5rem 0 1.25rem 0;">
                <div class="cm-sidebar-logo" style="margin:0 auto 0.7rem auto;width:48px;height:48px;border-radius:12px;">
                    <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#002A33" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M22 10L12 5 2 10l10 5 10-5z"/>
                        <path d="M6 12v5c0 1.66 2.69 3 6 3s6-1.34 6-3v-5"/>
                    </svg>
                </div>
                <div style="font-size:1.65rem;font-weight:700;letter-spacing:-0.02em;">CodeMentor AI</div>
                <div style="font-size:0.9rem;color:#BCC9CD;">Your Personal Adaptive Programming Tutor</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if not is_email_configured():
            st.info(
                "Email delivery is not configured yet. To send real verification and password-reset emails, "
                "set `RESEND_API_KEY` + `EMAIL_FROM` (or `SMTP_*`) in your backend `.env` file."
            )

        with st.container(border=True):
            if view == "login":
                _render_login()
            elif view == "register":
                _render_register()
            elif view == "verify":
                _render_verify()
            elif view == "forgot":
                _render_forgot()
            elif view == "reset":
                _render_reset()
            else:
                _render_login()

        if st.button("← Continue without logging in", use_container_width=True, key="auth_guest_back"):
            st.session_state.pop("show_auth_page", None)
            st.session_state.pop("auth_view", None)
            if "auth_view" in st.query_params:
                st.query_params.clear()
            st.rerun()


def _render_login() -> None:
    st.subheader("Sign in to your account")
    st.caption("Access your personal dashboard, progress, and AI Tutor.")

    with st.form("login_form"):
        email = st.text_input("Email address", placeholder="you@example.com")
        password = st.text_input(
            "Password",
            type="password",
            placeholder="Enter your password",
        )
        remember = st.checkbox("Remember me (30 days)")
        submitted = st.form_submit_button("Log In", type="primary", use_container_width=True)

    if submitted:
        with st.spinner("Signing you in..."):
            res = login_user(email, password, remember_me=remember)
        if res["ok"]:
            st.session_state["auth_session_token"] = res["session_token"]
            st.session_state["nav_page"] = "Dashboard"
            st.session_state.pop("show_auth_page", None)
            st.session_state.pop("auth_view", None)
            st.session_state.pop("active_bank_problem_id", None)
            st.session_state.pop("tutor_sessions", None)
            if "auth_view" in st.query_params:
                st.query_params.clear()
            st.rerun()
        else:
            st.error(res["error"])
            if res.get("needs_verification"):
                st.session_state["auth_pending_email"] = email.strip().lower()
                if st.button("Verify Email Now", use_container_width=True):
                    _set_auth_view("verify")

    c1, c2 = st.columns(2)
    if c1.button("Forgot password?", use_container_width=True):
        _set_auth_view("forgot")
    if c2.button("Create new account", use_container_width=True):
        _set_auth_view("register")


def _render_register() -> None:
    st.subheader("Create your account")
    st.caption("Start learning with your own isolated progress and AI Mentor.")

    with st.form("register_form"):
        full_name = st.text_input("Full name", placeholder="e.g., Alex Learner")
        email = st.text_input("Email address", placeholder="you@example.com")
        password = st.text_input(
            "Password",
            type="password",
            placeholder="Min 8 chars, uppercase, lowercase, number & symbol",
        )
        confirm_password = st.text_input(
            "Confirm password",
            type="password",
            placeholder="Re-enter your password",
        )
        submitted = st.form_submit_button("Create Account", type="primary", use_container_width=True)

    if submitted:
        with st.spinner("Creating your account..."):
            res = register_user(full_name, email, password, confirm_password)
        if res["ok"]:
            st.session_state["auth_pending_email"] = res["email"]
            if res.get("email_sent"):
                st.success(res["message"])
            else:
                st.warning(res["message"])
        else:
            st.error(res["error"])

    c1, c2 = st.columns(2)
    if c1.button("Already have a code? Verify Email", use_container_width=True):
        _set_auth_view("verify")
    if c2.button("Back to Log In", use_container_width=True):
        _set_auth_view("login")


def _render_verify() -> None:
    st.subheader("Verify your email")
    st.caption("Enter the 6-digit verification code sent to your email address.")

    default_email = st.session_state.get("auth_pending_email", "")
    default_code = st.session_state.get("auth_pending_code", "")

    with st.form("verify_form"):
        email = st.text_input("Email address", value=default_email, placeholder="you@example.com")
        code = st.text_input("6-digit verification code", value=default_code, max_chars=6, placeholder="123456")
        submitted = st.form_submit_button("Verify Email", type="primary", use_container_width=True)

    if submitted:
        with st.spinner("Verifying code..."):
            res = verify_email_code(email, code)
        if res["ok"]:
            st.success(res["message"])
            st.session_state.pop("auth_pending_code", None)
        else:
            st.error(res["error"])

    c1, c2 = st.columns(2)
    if c1.button("Resend Verification Code", use_container_width=True):
        res = resend_verification_code(default_email)
        if res["ok"]:
            st.info(res["message"])
        else:
            st.error(res["error"])
    if c2.button("Back to Log In", use_container_width=True):
        _set_auth_view("login")


def _render_forgot() -> None:
    st.subheader("Forgot password")
    st.caption("Enter your registered email to receive a single-use password reset link.")

    with st.form("forgot_form"):
        email = st.text_input("Email address", placeholder="you@example.com")
        submitted = st.form_submit_button("Send Reset Link", type="primary", use_container_width=True)

    if submitted:
        with st.spinner("Processing request..."):
            res = request_password_reset(email)
        if res["ok"]:
            st.info(res["message"])
            if not res.get("email_sent") and res.get("email_status"):
                st.caption(res["email_status"])
        else:
            st.error(res["error"])

    c1, c2 = st.columns(2)
    if c1.button("I have a reset token", use_container_width=True):
        _set_auth_view("reset")
    if c2.button("Back to Log In", use_container_width=True):
        _set_auth_view("login")


def _render_reset() -> None:
    st.subheader("Reset your password")
    st.caption("Paste your single-use reset token and choose a strong new password.")

    default_tok = st.session_state.get("auth_pending_reset_token", "")
    with st.form("reset_form"):
        token = st.text_input("Reset token", value=default_tok, placeholder="Paste token from email")
        new_pw = st.text_input(
            "New password",
            type="password",
            placeholder="Min 8 chars, uppercase, lowercase, number & symbol",
        )
        confirm_pw = st.text_input(
            "Confirm new password",
            type="password",
            placeholder="Re-enter new password",
        )
        submitted = st.form_submit_button("Reset Password", type="primary", use_container_width=True)

    if submitted:
        with st.spinner("Updating password..."):
            res = reset_password_with_token(token, new_pw, confirm_pw)
        if res["ok"]:
            st.success(res["message"])
            st.session_state.pop("auth_pending_reset_token", None)
        else:
            st.error(res["error"])

    if st.button("Back to Log In", use_container_width=True):
        _set_auth_view("login")

