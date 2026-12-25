"""Learning Path & AI Learning Mentor Recommendations page for CodeMentor AI."""

from __future__ import annotations

import plotly.express as px
import streamlit as st

from database import get_student, get_topic_performance
from practice_engine import build_mentor_recommendations


def render_weaknesses(student_id: int = 1) -> None:
    """Display topic-wise & difficulty-wise accuracy, weak areas, and AI Learning Mentor roadmaps."""
    student = get_student(student_id) or {"theme": "dark", "learning_level": "Beginner"}
    plotly_template = "plotly_dark" if student.get("theme", "dark") == "dark" else "plotly_white"
    cur_level = str(student.get("learning_level", "Beginner"))

    st.title("Learning Path & AI Mentor")
    st.caption("Personalized recommendations calculated from your real attempts, accuracy, and repeated mistakes.")

    mentor = build_mentor_recommendations(student_id, current_level=cur_level)
    analytics = mentor["analytics"]
    adaptive = mentor["adaptive"]
    topic_rows = get_topic_performance(student_id)

    if analytics["total_attempted"] == 0 and not topic_rows:
        st.info(
            "You haven't attempted any questions yet, so there is no performance data to analyze. "
            "Open **Challenges** or **AI Tutor** to build your personalized roadmap!"
        )
        return

    # KPI Row
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Overall Accuracy", f"{analytics['overall_accuracy']:.0f}%")
    k2.metric("Total Attempted", analytics["total_attempted"])
    k3.metric("Recommended Difficulty", adaptive["recommended_difficulty"])
    k4.metric("Avg Time / Attempt", f"{analytics['avg_time_seconds']:.0f}s")

    st.markdown(f"**AI Learning Mentor Summary:** {mentor['summary']}")
    st.caption(f"🎯 **Adaptive Difficulty:** {adaptive['reason']}")

    # Difficulty-wise Accuracy Chart & Topic-wise Accuracy Chart
    ch1, ch2 = st.columns(2)
    with ch1:
        st.subheader("Difficulty-Wise Accuracy")
        diff_data = analytics["by_difficulty"]
        d_labels = list(diff_data.keys())
        d_accs = [diff_data[d]["accuracy"] for d in d_labels]
        fig_d = px.bar(
            x=d_labels,
            y=d_accs,
            labels={"x": "Difficulty", "y": "Accuracy (%)"},
            color=d_accs,
            color_continuous_scale=["#FFB2B9", "#4CD7F6", "#34D399"],
            range_color=[0, 100],
            template=plotly_template,
        )
        fig_d.update_layout(
            height=240,
            margin=dict(l=16, r=16, t=12, b=16),
            yaxis_range=[0, 105],
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#BCC9CD"),
            coloraxis_showscale=False,
        )
        st.plotly_chart(fig_d, width="stretch")

    with ch2:
        st.subheader("Topic-Wise Accuracy")
        t_rows = analytics["by_topic"]
        if t_rows:
            fig_t = px.bar(
                x=[r["accuracy"] for r in t_rows],
                y=[r["topic"] for r in t_rows],
                orientation="h",
                labels={"x": "Accuracy (%)", "y": "Topic"},
                color=[r["accuracy"] for r in t_rows],
                color_continuous_scale=["#FFB2B9", "#4CD7F6", "#34D399"],
                range_color=[0, 100],
                template=plotly_template,
            )
            fig_t.update_layout(
                height=max(240, len(t_rows) * 44),
                margin=dict(l=16, r=16, t=12, b=16),
                xaxis_range=[0, 105],
                yaxis=dict(automargin=True, title_standoff=14),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font=dict(color="#BCC9CD"),
                coloraxis_showscale=False,
            )
            st.plotly_chart(fig_t, width="stretch")

    # Explainable AI Learning Mentor Action Plans (WHY + numbered steps)
    if mentor["plans"]:
        st.subheader("AI Learning Mentor Roadmaps")
        for plan in mentor["plans"]:
            with st.container(border=True):
                st.markdown(f"#### Focus Topic: **{plan['topic']}** ({plan['accuracy']:.0f}% accuracy)")
                st.markdown(f"**Why recommended:** {plan['why']}")
                for i, step in enumerate(plan["steps"], start=1):
                    st.markdown(f"{i}. {step}")
                if st.button(f"Practice {plan['topic']} Now", key=f"mentor_go_{plan['topic']}", type="primary"):
                    st.session_state["gen_topic"] = plan["topic"]
                    st.session_state["nav_page"] = "Challenges"
                    st.rerun()

    # Repeated Mistakes
    if analytics["repeated_mistakes"]:
        st.subheader("Repeated Mistakes to Revise")
        for rm in analytics["repeated_mistakes"]:
            st.markdown(f"- `{rm['error']}` — occurred **{rm['count']}** time(s)")

    # Recommended Existing Question Bank Problems (linked by ID)
    rec_bank = mentor.get("recommended_bank_problems", [])
    if rec_bank:
        st.subheader("Recommended Problems from Question Bank")
        for rp in rec_bank:
            with st.container(border=True):
                c1, c2 = st.columns([4, 1])
                c1.markdown(f"**`{rp['id']}` · {rp['title']}** ({rp['topic']} · {rp['difficulty']} · `{rp['question_type']}`)")
                if c2.button("Solve", key=f"mentor_bank_{rp['id']}", type="primary", use_container_width=True):
                    st.session_state["active_bank_problem_id"] = rp["id"]
                    st.session_state["nav_page"] = "Challenges"
                    st.rerun()

    # Recommended Bank Questions (Legacy IDE)
    if mentor["suggested_questions"]:
        st.subheader("Recommended Next Coding Challenges")
        for q in mentor["suggested_questions"]:
            with st.container(border=True):
                c1, c2 = st.columns([4, 1])
                c1.markdown(f"**#{q['id']} · {q['title']}** ({q['topic']} · {q['difficulty']})")
                c1.caption(q["description"])
                if c2.button("Practice", key=f"weak_prac_{q['id']}", type="primary", use_container_width=True):
                    st.session_state["selected_question_id"] = q["id"]
                    st.session_state["nav_page"] = "AI Tutor"
                    st.rerun()
