"""My Progress page for CodeMentor AI."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from database import get_learning_progress, get_recent_activity, get_student
from progress_tracker import get_dashboard_summary


def render_progress(student_id: int = 1) -> None:
    """Render detailed student progress, time spent, hints used, and attempt history."""
    student = get_student(student_id) or {"theme": "dark"}
    plotly_template = "plotly_dark" if student.get("theme", "dark") == "dark" else "plotly_white"

    summary = get_dashboard_summary(student_id)
    progress_rows = get_learning_progress(student_id)
    recent = get_recent_activity(student_id, limit=25)

    st.title("My Progress")
    st.caption("Track solved problems, time spent, hints used, and difficulty milestones.")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Solved", f"{summary['solved_questions']} / {summary['total_questions']}")
    c2.metric("Attempted", summary["attempted_questions"])
    c3.metric("Total Hints Used", summary["total_hints"])
    c4.metric("Time Practiced", f"{summary['total_time_seconds']:.0f}s")

    st.divider()

    # Difficulty breakdown chart
    diff_stats: dict[str, dict[str, int]] = {
        "Beginner": {"Solved": 0, "Total": 0},
        "Intermediate": {"Solved": 0, "Total": 0},
        "Advanced": {"Solved": 0, "Total": 0},
    }
    for row in progress_rows:
        d = row["difficulty"]
        if d in diff_stats:
            diff_stats[d]["Total"] += 1
            if row["status"] == "solved":
                diff_stats[d]["Solved"] += 1

    diff_df = pd.DataFrame(
        [
            {"Difficulty": d, "Solved": v["Solved"], "Remaining": v["Total"] - v["Solved"]}
            for d, v in diff_stats.items()
        ]
    )

    ch1, ch2 = st.columns(2)
    with ch1:
        st.subheader("Progress by Difficulty")
        fig = px.bar(
            diff_df,
            x="Difficulty",
            y=["Solved", "Remaining"],
            barmode="stack",
            color_discrete_map={"Solved": "#10b981", "Remaining": "#475569"},
            template=plotly_template,
        )
        fig.update_layout(height=310, margin=dict(l=20, r=20, t=20, b=20))
        st.plotly_chart(fig, width="stretch")

    with ch2:
        st.subheader("Question Status Table")
        attempted_only = [r for r in progress_rows if r["status"] != "not_started"]
        if not attempted_only:
            st.info("No questions attempted yet. Start solving in **Learn Programming**!")
        else:
            df_prog = pd.DataFrame(attempted_only)[
                ["question_id", "title", "topic", "difficulty", "status", "attempts_count", "hints_used", "time_spent_seconds"]
            ]
            df_prog.columns = ["ID", "Title", "Topic", "Difficulty", "Status", "Attempts", "Hints", "Time (s)"]
            st.dataframe(df_prog, width="stretch", hide_index=True, height=270)

    st.subheader("Submission Log")
    if not recent:
        st.info("Your submission log is empty. Submit a solution to record your first attempt.")
    else:
        df_log = pd.DataFrame(recent)[
            ["question_title", "topic", "difficulty", "passed", "passed_cases", "total_cases", "hints_used", "time_spent_seconds", "created_at"]
        ]
        df_log["passed"] = df_log["passed"].map({1: "Passed", 0: "Failed"})
        df_log.columns = ["Question", "Topic", "Difficulty", "Result", "Passed Cases", "Total Cases", "Hints", "Time (s)", "Timestamp"]
        st.dataframe(df_log, width="stretch", hide_index=True)
