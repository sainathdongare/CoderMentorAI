"""Authentication pages (Login and Register) for CodeMentor AI."""

from __future__ import annotations

import streamlit as st

from auth_service import login_user, register_user


def _set_auth_view(view: str) -> None:
    st.session_state["auth_view"] = view
    st.rerun()


def render_auth_page() -> None:
    """Render the responsive authentication portal matching CodeMentor AI's dark theme."""
    qp = st.query_params
    if "auth_view" in qp and qp.get("auth_view") in ("login", "register"):
        if "auth_view" not in st.session_state:
            st.session_state["auth_view"] = str(qp.get("auth_view"))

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

        with st.container(border=True):
            if view == "register":
                _render_register()
            else:
                _render_login()

        if st.button("← Continue without logging in", use_container_width=True, key="auth_guest_back"):
            st.session_state.pop("show_auth_page", None)
            st.session_state.pop("auth_view", None)
            st.session_state.pop("auth_pending_email", None)
            if "auth_view" in st.query_params:
                st.query_params.clear()
            st.rerun()


def _render_login() -> None:
    st.subheader("Sign in to your account")
    st.caption("Access your personal dashboard, progress, and AI Tutor.")

    default_email = st.session_state.get("auth_pending_email", "")
    with st.form("login_form"):
        email = st.text_input("Email address", value=default_email, placeholder="you@example.com")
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
            st.session_state.pop("auth_pending_email", None)
            st.session_state.pop("active_bank_problem_id", None)
            st.session_state.pop("tutor_sessions", None)
            if "auth_view" in st.query_params:
                st.query_params.clear()
            st.rerun()
        else:
            st.error(res["error"])

    if st.button("Create new account", use_container_width=True):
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
            st.success(res["message"])
        else:
            st.error(res["error"])

    if st.button("Back to Log In", use_container_width=True):
        _set_auth_view("login")

