"""Exact Stitch-designed Dashboard for CodeMentor AI backed by live SQLite telemetry."""

from __future__ import annotations

import html
import re

import streamlit as st

from database import get_question_bank_counts
from practice_engine import build_mentor_recommendations
from progress_tracker import get_dashboard_summary


_SVG_ROCKET = (
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#4CD7F6" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/>'
    '<path d="m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/>'
    '<path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0"/><path d="M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"/></svg>'
)
_SVG_MORE = (
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">'
    '<circle cx="12" cy="5" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="12" cy="19" r="1.8"/></svg>'
)
_SVG_CODE = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#4CD7F6" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>'
)
_SVG_BOT = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#FFB2B9" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 8V4"/><circle cx="12" cy="3" r="1"/>'
    '<circle cx="9" cy="14" r="1" fill="#FFB2B9"/><circle cx="15" cy="14" r="1" fill="#FFB2B9"/>'
    '<path d="M9 17h6"/></svg>'
)
_SVG_TROPHY = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#FFB873" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6"/><path d="M18 9h1.5a2.5 2.5 0 0 0 0-5H18"/>'
    '<path d="M4 22h16"/><path d="M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22"/>'
    '<path d="M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22"/>'
    '<path d="M18 2H6v7a6 6 0 0 0 12 0V2Z"/></svg>'
)
_SVG_ROUTE = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#4CD7F6" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="6" cy="19" r="3"/><path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15"/>'
    '<circle cx="18" cy="5" r="3"/></svg>'
)
_SVG_BOLT = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#34D399" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>'
)
_SVG_ANALYTICS = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#4CD7F6" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M8 16v-4"/><path d="M12 16V8"/><path d="M16 16v-6"/></svg>'
)
_SVG_SPARKLE = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#FFB2B9" '
    'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/>'
    '<path d="M19 4v2"/><path d="M18 5h2"/></svg>'
)


def _format_mentor_note_html(text: str) -> str:
    """Escape text safely while rendering markdown **bold** spans cleanly as HTML."""
    escaped = html.escape(str(text))
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)


def render_dashboard(student_id: int = 1) -> None:
    """Render the exact Stitch CodeMentor AI dashboard backed by live SQLite data."""
    summary = get_dashboard_summary(student_id)
    bank_counts = get_question_bank_counts(student_id)
    cur_level = str(summary.get("current_level", "Beginner"))
    mentor = build_mentor_recommendations(student_id, current_level=cur_level)

    solved_bank = int(bank_counts.get("solved", 0))
    solved_legacy = int(summary.get("solved_questions", 0))
    solved_count = max(solved_bank, solved_legacy)
    total_count = int(bank_counts.get("total", summary.get("total_questions", 0))) or 1
    overall_pct = round((solved_count / total_count) * 100.0, 1)
    code_lines = int(summary.get("code_lines_written", 0))
    rec = summary.get("recommended_question")
    next_title = html.escape(rec["title"] if rec else "Explore Question Bank")
    next_diff = html.escape(rec["difficulty"] if rec else "Easy")
    mentor_note_html = _format_mentor_note_html(mentor["summary"])
    by_topic = mentor.get("analytics", {}).get("by_topic", [])
    if by_topic:
        w_row = min(by_topic, key=lambda r: (r["accuracy"], -r["attempted"]))
        weakest = f"{w_row['topic']} ({w_row['accuracy']:.0f}% accuracy)"
    else:
        weakest = str(summary.get("weakest_topic", "Not enough data"))
        if weakest == "Not enough data":
            weakest = "Foundations: Data Structures"
    weakest_html = html.escape(weakest)
    level_html = html.escape(cur_level)
    challenge_label = "Challenge Completed" if solved_count == 1 else "Challenges Completed"

    # ==================== TOP UTILITY BAR ====================
    st.markdown(
        f"""
        <span class="cm-dash-page-marker"></span>
        <div class="cm-topbar">
            <div class="cm-topbar-left">
                <span class="cm-dot-live"></span>
                <span class="cm-mono cm-topbar-label">Private Browser Runtime</span>
            </div>
            <div class="cm-topbar-right">
                <span class="cm-topbar-deploy">{_SVG_ROCKET}<span>Deploy</span></span>
                <span class="cm-topbar-more" aria-hidden="true">{_SVG_MORE}</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ==================== GREETING & MASTERY TELEMETRY HEADER ====================
    st.markdown(
        f"""
        <div class="cm-hero-slate">
            <div class="cm-hero-copy">
                <div class="cm-headline cm-hero-heading">Welcome to CodeMentor AI</div>
                <div class="cm-hero-subcopy">
                    Learn programming with your personal AI mentor — completely private and browser-based.
                </div>
            </div>
            <div class="cm-telemetry-box">
                <div class="cm-telemetry-item">
                    <div class="cm-mono cm-telemetry-num">{solved_count}</div>
                    <div class="cm-telemetry-lbl">{challenge_label}</div>
                </div>
                <div class="cm-telemetry-divider"></div>
                <div class="cm-telemetry-item cm-telemetry-mastery">
                    <div class="cm-telemetry-mastery-row">
                        <span class="cm-mono cm-telemetry-num cm-text-cyan">{overall_pct:.0f}%</span>
                        <span class="cm-telemetry-lbl">Mastery</span>
                    </div>
                    <div class="cm-dash-progress-track">
                        <div class="cm-dash-progress-fill" style="width:{min(100.0, max(3.0 if solved_count else 0.0, overall_pct)):.1f}%;"></div>
                    </div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ==================== PRIMARY WORKSPACES (7 / 5 SPLIT) ====================
    w_left, w_right = st.columns([7, 5], gap="medium")

    with w_left:
        with st.container(border=True):
            st.markdown(
                f"""
                <span class="cm-card-anchor"></span>
                <div class="cm-card-head">
                    <div class="cm-card-title-group">
                        <span class="cm-dash-icon">{_SVG_CODE}</span>
                        <span class="cm-headline cm-dash-title">Code Playground</span>
                    </div>
                    <span class="cm-dash-pill cm-text-cyan">Python · Multi-Lang</span>
                </div>
                <div class="cm-dash-body">
                    Write and test code with real-time AI assistance — runs locally in your browser with zero setup.
                </div>
                <div class="cm-dash-codebox">
                    <div class="cm-dash-codehead">
                        <span class="cm-mono">scratchpad.py</span>
                        <span class="cm-mono cm-text-green">Ready</span>
                    </div>
                    <pre class="cm-mono cm-dash-pre"><code>def two_sum(nums, target):
    seen = {{}}
    for idx, val in enumerate(nums):
        if target - val in seen:
            return [seen[target - val], idx]</code></pre>
                </div>
                """,
                unsafe_allow_html=True,
            )
            pg_b, pg_k = st.columns([1.4, 1.6])
            with pg_b:
                if st.button("Open Playground", key="dash_open_pg", icon=":material/terminal:", type="primary"):
                    st.session_state["nav_page"] = "Code Playground"
                    st.rerun()
            with pg_k:
                st.markdown("<div class='cm-mono cm-shortcut-hint'>Cmd + K</div>", unsafe_allow_html=True)

    with w_right:
        with st.container(border=True):
            st.markdown(
                f"""
                <span class="cm-card-anchor"></span>
                <div class="cm-card-head">
                    <div class="cm-card-title-group">
                        <span class="cm-dash-icon">{_SVG_BOT}</span>
                        <span class="cm-headline cm-dash-title">AI Mentor</span>
                    </div>
                    <span class="cm-dash-pill cm-text-pink">Adaptive</span>
                </div>
                <div class="cm-dash-body">
                    Get personalized explanations, code reviews, and debugging hints from your AI programming mentor.
                </div>
                <div class="cm-dash-notebox">
                    <div class="cm-note-title">Recent Mentor Note</div>
                    <div class="cm-note-body">{mentor_note_html}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("Open AI Tutor", key="dash_open_tutor", icon=":material/smart_toy:"):
                st.session_state["nav_page"] = "AI Tutor"
                st.rerun()

    # ==================== SECONDARY LEARNING MODULES ====================
    m_left, m_right = st.columns(2, gap="medium")

    with m_left:
        with st.container(border=True):
            st.markdown(
                f"""
                <span class="cm-card-anchor"></span>
                <div class="cm-card-head">
                    <div class="cm-card-title-group">
                        <span class="cm-dash-icon">{_SVG_TROPHY}</span>
                        <span class="cm-headline cm-dash-title">Practice Challenges</span>
                    </div>
                    <span class="cm-dash-pill cm-mono cm-text-cyan">{total_count}</span>
                </div>
                <div class="cm-dash-body">
                    Solve coding challenges tailored to your skill level with automated test cases.
                </div>
                <div class="cm-dash-nextrow">
                    <span>Next: {next_title}</span>
                    <span class="cm-mono cm-text-green">{next_diff}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("Practice Challenges", key="dash_prac_btn"):
                st.session_state["nav_page"] = "Challenges"
                st.rerun()

    with m_right:
        with st.container(border=True):
            st.markdown(
                f"""
                <span class="cm-card-anchor"></span>
                <div class="cm-card-head">
                    <div class="cm-card-title-group">
                        <span class="cm-dash-icon">{_SVG_ROUTE}</span>
                        <span class="cm-headline cm-dash-title">Learning Path</span>
                    </div>
                    <span class="cm-mono cm-card-meta cm-text-cyan">{level_html}</span>
                </div>
                <div class="cm-dash-body">
                    Follow your personalized programming curriculum from core syntax to algorithms.
                </div>
                <div class="cm-dash-nextrow">
                    <span>{weakest_html}</span>
                    <span class="cm-mono cm-text-muted">{solved_count} / {total_count}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("View Learning Path", key="dash_path_btn"):
                st.session_state["nav_page"] = "Learning Path"
                st.rerun()

    # ==================== TELEMETRY & QUICK ACTIONS FOOTER ====================
    t1, t2, t3 = st.columns(3, gap="medium")

    with t1:
        with st.container(border=True):
            st.markdown(
                f"""
                <span class="cm-card-anchor"></span>
                <div class="cm-footer-head">
                    <span class="cm-footer-title">{_SVG_BOLT}<span>Today's Activity</span></span>
                    <span class="cm-footer-tag">Today</span>
                </div>
                <div class="cm-dash-statline">
                    <span class="cm-text-muted">Code Lines</span>
                    <span class="cm-mono cm-text-green cm-fw-600">{code_lines}</span>
                </div>
                <div class="cm-dash-statline">
                    <span class="cm-text-muted">Challenges</span>
                    <span class="cm-mono cm-text-green cm-fw-600">{solved_count}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with t2:
        with st.container(border=True):
            st.markdown(
                f"""
                <span class="cm-card-anchor"></span>
                <div class="cm-footer-head">
                    <span class="cm-footer-title">{_SVG_ANALYTICS}<span>Learning Stats</span></span>
                    <span class="cm-footer-tag">All Time</span>
                </div>
                <div class="cm-dash-statline">
                    <span class="cm-text-muted">Total Challenges</span>
                    <span class="cm-mono cm-text-cyan cm-fw-600">{total_count}</span>
                </div>
                <div class="cm-dash-statline">
                    <span class="cm-text-muted">Code Lines Written</span>
                    <span class="cm-mono cm-text-cyan cm-fw-600">{code_lines}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

    with t3:
        with st.container(border=True):
            st.markdown(
                f"""
                <span class="cm-card-anchor"></span>
                <div class="cm-footer-head cm-footer-head-tight">
                    <span class="cm-footer-title">{_SVG_SPARKLE}<span>Quick Actions</span></span>
                </div>
                <div class="cm-dash-body cm-dash-body-tight">
                    Calibrate your adaptive curriculum with a 5-minute diagnostic.
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("Take Skill Assessment", key="dash_quick_assess", icon=":material/psychology:", use_container_width=True):
                st.session_state["nav_page"] = "Skill Assessment"
                st.rerun()
