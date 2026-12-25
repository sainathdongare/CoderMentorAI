"""Student Profile page for CodeMentor AI."""

from __future__ import annotations

import streamlit as st

from database import get_student, update_student
from progress_tracker import get_dashboard_summary


def render_profile(student_id: int = 1) -> None:
    """Render and allow editing of the student's profile."""
    student = get_student(student_id)
    if not student:
        st.error("Student profile not found.")
        return

    summary = get_dashboard_summary(student_id)

    st.title("Student Profile")
    st.caption("Manage your learner identity and view your current milestones.")

    c1, c2 = st.columns([1.3, 1])
    with c1:
        with st.form("profile_form"):
            name = st.text_input("Full Name", value=student["name"])
            email = st.text_input("Email", value=student.get("email", ""))
            daily_goal = st.slider(
                "Daily Practice Goal (questions/day)",
                min_value=1,
                max_value=15,
                value=int(student.get("daily_goal", 3)),
            )
            submitted = st.form_submit_button("Save Profile", type="primary")
            if submitted:
                if not name.strip():
                    st.error("Name cannot be empty.")
                else:
                    update_student(
                        student_id,
                        name=name.strip(),
                        email=email.strip(),
                        daily_goal=daily_goal,
                    )
                    st.success("Profile updated!")
                    st.rerun()

    with c2:
        st.markdown(
            f"""
            <div class="cm-card">
                <div class="cm-metric-label">Learner Summary</div>
                <p><strong>Name:</strong> {student['name']}</p>
                <p><strong>Level:</strong> {summary['current_level']}</p>
                <p><strong>Solved:</strong> {summary['solved_questions']} / {summary['total_questions']}</p>
                <p><strong>Strongest Topic:</strong> {summary['strongest_topic']}</p>
                <p><strong>Member Since:</strong> {student['created_at']}</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
