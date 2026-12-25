"""Reusable problem-description UI component shared by Practice and AI Tutor.

Guarantees identical problem content, typography, badges, examples, and metadata
across both sections while letting each page keep its own interactive controls.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

_DIFF_BADGE_MAP = {
    "Easy": "cm-badge-beginner",
    "Beginner": "cm-badge-beginner",
    "Medium": "cm-badge-intermediate",
    "Intermediate": "cm-badge-intermediate",
    "Hard": "cm-badge-advanced",
    "Advanced": "cm-badge-advanced",
}


def render_problem_description(
    problem: dict[str, Any],
    *,
    show_hints: bool = True,
    show_metadata: bool = True,
    compact: bool = False,
) -> None:
    """Render a consistent, coding-platform-style problem description for any question_bank item."""
    pid = str(problem.get("id", ""))
    title = str(problem.get("title", "Untitled Problem"))
    diff = str(problem.get("difficulty", "Easy"))
    diff_cls = _DIFF_BADGE_MAP.get(diff, "cm-badge-beginner")
    topic = str(problem.get("topic", "General"))
    subtopic = str(problem.get("subtopic", "") or "")
    qtype = str(problem.get("question_type", "Coding"))
    qstatus = str(problem.get("quality_status", "Published"))
    status = str(problem.get("status", "unsolved"))

    status_icon = "✅ Solved" if status == "solved" else ("🟡 Attempted" if status == "attempted" else "⚪ Unsolved")

    heading = f"#### `{pid}` · {title}" if compact else f"### `{pid}` · {title}"
    st.markdown(f"{heading}  —  {status_icon}")

    sub_label = f" · {subtopic}" if subtopic and subtopic != topic else ""
    st.markdown(
        f"<div style='margin-bottom:0.65rem;'>"
        f"<span class='cm-badge {diff_cls}'>{diff}</span>"
        f"<span class='cm-badge cm-badge-topic'>{topic}{sub_label}</span>"
        f"<span class='cm-tag-pill'>{qtype}</span>"
        f"<span class='cm-tag-pill' style='margin-left:0.35rem;opacity:0.85;'>{qstatus}</span>"
        f"</div>",
        unsafe_allow_html=True,
    )

    # B. Problem Description
    st.markdown("**Problem Description**")
    st.write(str(problem.get("description", "")))

    # C. Input / D. Output Format
    inp_fmt = str(problem.get("input_format") or "").strip()
    out_fmt = str(problem.get("output_format") or "").strip()
    if inp_fmt or out_fmt:
        c_in, c_out = st.columns(2)
        if inp_fmt:
            with c_in:
                st.markdown("**Input Format**")
                st.caption(inp_fmt)
        if out_fmt:
            with c_out:
                st.markdown("**Output Format**")
                st.caption(out_fmt)

    # E. Constraints
    constraints = problem.get("constraints") or []
    if constraints:
        st.markdown("**Constraints**")
        st.markdown(" ".join(f"`{c}`" for c in constraints))

    # F. Examples (prefer rich examples with explanations; fall back to sample_tests)
    examples = problem.get("examples") or []
    if not examples and problem.get("sample_tests"):
        for tc in problem["sample_tests"]:
            examples.append(
                {
                    "input": str(tc.get("input", "")),
                    "output": str(tc.get("expected_output", "")),
                    "explanation": str(tc.get("explanation", "")),
                }
            )

    if examples:
        st.markdown("**Examples**")
        for idx, ex in enumerate(examples, start=1):
            with st.expander(f"Example {idx}", expanded=(idx <= 2 and not compact) or idx == 1):
                ec1, ec2 = st.columns(2)
                with ec1:
                    st.caption("Input")
                    st.code(str(ex.get("input", "")).rstrip("\n") or "(none)", language="text")
                with ec2:
                    st.caption("Output")
                    st.code(str(ex.get("output", "")).rstrip("\n") or "(empty)", language="text")
                exp_text = str(ex.get("explanation") or "").strip()
                if exp_text:
                    st.markdown(f"**Explanation:** {exp_text}")

    # G. Additional Clarification / Edge Cases
    clarification = str(problem.get("clarification") or "").strip()
    if clarification:
        st.markdown("**Clarifications & Edge Cases**")
        st.caption(clarification)

    # H. Progressive Hints (collapsed so answers are never spoiled upfront)
    hints = problem.get("hints") or []
    if show_hints and hints:
        with st.expander("Progressive Hints", expanded=False):
            labels = ["Hint 1 (Conceptual)", "Hint 2 (Approach)", "Hint 3 (Implementation)"]
            for i, h in enumerate(hints[:3]):
                st.markdown(f"- **{labels[i]}:** {h}")

    # I. Related Metadata
    if show_metadata:
        langs = ", ".join(problem.get("supported_languages") or ["Python"])
        source = problem.get("source", "CodeMentor AI Original")
        lic = problem.get("license", "CodeMentor-Original")
        st.caption(f"Languages: **{langs}** · Source: {source} (`{lic}`)")

