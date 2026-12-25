"""Interactive Skill Assessment page for CodeMentor AI."""

from __future__ import annotations

import streamlit as st

from code_executor import get_available_languages
from database import get_student, update_student

ASSESSMENT_QUESTIONS = [
    {
        "id": 1,
        "level": "Beginner",
        "topic": "Variables & Types",
        "prompt": "What is the primary difference between `=` and `==` in most programming languages?",
        "options": [
            "`=` checks equality, `==` assigns a value",
            "`=` assigns a value, `==` compares two values for equality",
            "Both perform the exact same operation",
            "`==` is only used for strings",
        ],
        "answer_index": 1,
    },
    {
        "id": 2,
        "level": "Beginner",
        "topic": "Loops",
        "prompt": "How many times does a loop `for i in range(0, 5)` (or `for (int i = 0; i < 5; i++)`) execute?",
        "options": ["4 times", "5 times", "6 times", "Infinite times"],
        "answer_index": 1,
    },
    {
        "id": 3,
        "level": "Intermediate",
        "topic": "Algorithms",
        "prompt": "What is the time complexity of Binary Search on a sorted array of `n` elements?",
        "options": ["O(1)", "O(log n)", "O(n)", "O(n^2)"],
        "answer_index": 1,
    },
    {
        "id": 4,
        "level": "Intermediate",
        "topic": "Data Structures",
        "prompt": "Which data structure is best suited for validating balanced parentheses `({[]})`?",
        "options": ["Queue (FIFO)", "Stack (LIFO)", "Binary Tree", "Linked List"],
        "answer_index": 1,
    },
    {
        "id": 5,
        "level": "Advanced",
        "topic": "Dynamic Programming",
        "prompt": "In Kadane's algorithm for Maximum Subarray Sum, at each element `x` you decide between:",
        "options": [
            "Sorting the array or reversing it",
            "Extending the previous subarray (`cur + x`) or starting a new subarray at `x`",
            "Checking every pair of indices in O(n^2)",
            "Multiplying `cur * x`",
        ],
        "answer_index": 1,
    },
]


def render_assessment(student_id: int = 1) -> None:
    """Render a 5-question diagnostic skill assessment that sets the learner's level."""
    student = get_student(student_id) or {"name": "Learner", "learning_level": "Beginner"}
    langs = get_available_languages()

    st.title("Skill Assessment")
    st.caption(
        "Answer 5 quick diagnostic questions to calibrate your skill level and get personalized challenge recommendations."
    )

    preferred_lang = st.selectbox(
        "Preferred Programming Language",
        options=langs,
        index=langs.index(st.session_state.get("selected_language", "Python"))
        if st.session_state.get("selected_language", "Python") in langs
        else 0,
        key="assess_lang_select",
    )
    st.session_state["selected_language"] = preferred_lang

    with st.form("skill_assessment_form"):
        answers: dict[int, int] = {}
        for q in ASSESSMENT_QUESTIONS:
            st.markdown(f"**Q{q['id']} ({q['level']} · {q['topic']}):** {q['prompt']}")
            choice = st.radio(
                f"Question {q['id']}",
                options=q["options"],
                key=f"assess_q_{q['id']}",
                label_visibility="collapsed",
            )
            answers[q["id"]] = q["options"].index(choice)
            st.write("")

        submitted = st.form_submit_button("Submit Assessment", type="primary", use_container_width=True)

    if submitted:
        score = sum(1 for q in ASSESSMENT_QUESTIONS if answers.get(q["id"]) == q["answer_index"])
        if score >= 4:
            new_level = "Advanced"
            rec_qid = 44  # Binary Search / Intermediate-Advanced
        elif score >= 2:
            new_level = "Intermediate"
            rec_qid = 43  # Two Sum
        else:
            new_level = "Beginner"
            rec_qid = 1

        update_student(student_id, learning_level=new_level)
        st.session_state["selected_question_id"] = rec_qid
        st.session_state["assessment_result"] = {
            "score": score,
            "total": len(ASSESSMENT_QUESTIONS),
            "level": new_level,
            "rec_qid": rec_qid,
        }
        st.rerun()

    res = st.session_state.get("assessment_result")
    if res:
        st.success(
            f"Assessment Complete! You scored **{res['score']} / {res['total']}** — "
            f"Your recommended level is **{res['level']}** ({preferred_lang})."
        )
        c1, c2 = st.columns(2)
        if c1.button("Start Recommended Challenge →", type="primary", use_container_width=True):
            st.session_state["selected_question_id"] = res["rec_qid"]
            st.session_state["nav_page"] = "AI Tutor"
            st.rerun()
        if c2.button("Open Code Playground", use_container_width=True):
            st.session_state["nav_page"] = "Code Playground"
            st.rerun()

