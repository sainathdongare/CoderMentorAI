"""Paginated Preloaded Question Bank & Adaptive Practice Hub for CodeMentor AI."""

from __future__ import annotations

import time
from typing import Any

import streamlit as st

from code_executor import get_available_languages, run_test_cases
from database import (
    get_adjacent_bank_problem_ids,
    get_bank_problem_for_grading,
    get_generated_questions,
    get_practice_history,
    get_public_bank_problem,
    get_question_bank_counts,
    get_student,
    query_question_bank,
    record_bank_progress,
    record_practice_history,
)
from practice_engine import (
    EXTENDED_TOPICS,
    MCQ_SUBTYPES,
    QUESTION_CATEGORIES,
    build_mentor_recommendations,
    evaluate_practice_submission,
    generate_adaptive_question,
)
from problem_view import render_problem_description
from question_bank import DIFFICULTIES
from seed_bank import BANK_DIFFICULTIES, BANK_QUESTION_TYPES, BANK_TOPICS


def _grade_bank_problem(problem_id: str, student_answer: Any, student_id: int, language: str, elapsed: float) -> dict[str, Any]:
    """Backend-only grading using hidden tests/answers never exposed to the public browse UI."""
    full = get_bank_problem_for_grading(problem_id)
    if not full:
        return {
            "is_correct": False,
            "verdict": "error",
            "verification_mode": "ai_feedback_only",
            "feedback_markdown": "Problem could not be loaded for grading.",
        }

    qtype = full["question_type"]
    correct_ans = full["correct_answer"]
    explanation = full.get("explanation", "")
    is_correct = False
    verdict = "incorrect"
    verification_mode = "ai_feedback_only"
    error_type = ""
    raw_str = ", ".join(student_answer) if isinstance(student_answer, list) else str(student_answer or "")

    if qtype in ("Coding", "Algorithm Challenge"):
        all_tests = list(full.get("sample_tests") or []) + list(full.get("hidden_tests") or [])
        if all_tests:
            suite = run_test_cases(raw_str, all_tests, language=language)
            verification_mode = "verified_execution"
            if suite.passed:
                is_correct = True
                verdict = "correct"
                feedback = (
                    f"**Verified Execution — Passed all {suite.passed_cases}/{suite.total_cases} "
                    f"(sample + hidden) test cases!**\n\n{explanation}"
                )
            else:
                first_err = suite.first_error or ""
                low = first_err.lower()
                if any(k in low for k in ("syntaxerror", "indentationerror", "compilationerror")):
                    verdict = "compilation_syntax_error"
                    error_type = "Syntax/CompilationError"
                elif first_err:
                    verdict = "runtime_error"
                    error_type = first_err.splitlines()[-1][:60]
                else:
                    verdict = "incorrect_output"
                    error_type = "IncorrectOutput"
                feedback = (
                    f"**Verified Execution — {verdict.replace('_', ' ').title()} "
                    f"({suite.passed_cases}/{suite.total_cases} passed).**\n\n"
                    + (f"```\n{first_err[:350]}\n```\n\n" if first_err else "")
                    + f"**Hint:** {full['hints'][0] if full.get('hints') else 'Trace your failing case.'}"
                )
        else:
            feedback = f"**AI-Based Feedback Only:** Compare your logic with:\n\n{explanation}"

    elif qtype == "MCQ":
        verification_mode = "exact_check"
        expected_set = {str(x).strip() for x in (correct_ans if isinstance(correct_ans, list) else [correct_ans])}
        chosen_set = {str(x).strip() for x in (student_answer if isinstance(student_answer, list) else [student_answer])}
        is_correct = bool(expected_set) and chosen_set == expected_set
        verdict = "correct" if is_correct else "logical_error"
        error_type = "" if is_correct else "WrongChoice"
        feedback = (
            f"**Correct!**\n\n{explanation}"
            if is_correct
            else f"**Not quite right.** Expected `{', '.join(sorted(expected_set))}`.\n\n**Why:** {explanation}"
        )

    elif qtype == "Output Prediction":
        verification_mode = "exact_check"
        actual_norm = raw_str.strip().replace("\r\n", "\n")
        exp_norm = str(correct_ans).strip().replace("\r\n", "\n")
        is_correct = bool(exp_norm) and actual_norm == exp_norm
        verdict = "correct" if is_correct else "incorrect_output"
        error_type = "" if is_correct else "OutputMismatch"
        feedback = (
            f"**Correct Output Prediction!**\n\n{explanation}"
            if is_correct
            else f"**Incorrect Prediction.** Expected:\n```\n{exp_norm}\n```\n**Why:** {explanation}"
        )

    else:
        # Conceptual / Debugging / Find-the-Error / Code Completion -> evaluated via explanation criteria
        adapted = {
            "id": full["id"],
            "title": full["title"],
            "description": full["description"],
            "category": "Conceptual",
            "topic": full["topic"],
            "subtopic": full["subtopic"],
            "difficulty": full["difficulty"],
            "language": language,
            "expected_answer": str(correct_ans) or explanation,
            "evaluation_criteria": full.get("evaluation_criteria") or explanation,
            "hints": full.get("hints", []),
        }
        res = evaluate_practice_submission(
            adapted,
            raw_str,
            student_id=student_id,
            language=language,
            time_spent_seconds=elapsed,
            persist=False,
        )
        is_correct = res["is_correct"]
        verdict = res["verdict"]
        verification_mode = res["verification_mode"]
        error_type = res["error_type"]
        feedback = res["feedback_markdown"] + (f"\n\n**Explanation:** {explanation}" if explanation and explanation not in res["feedback_markdown"] else "")

    record_bank_progress(
        student_id=student_id,
        problem_id=problem_id,
        passed=is_correct,
        verdict=verdict,
        submitted_answer=raw_str,
    )
    record_practice_history(
        student_id=student_id,
        question_ref=problem_id,
        category=qtype,
        topic=full["topic"],
        subtopic=full.get("subtopic", ""),
        difficulty=full["difficulty"],
        language=language,
        is_correct=is_correct,
        verdict=verdict,
        verification_mode=verification_mode,
        error_type=error_type,
        submitted_answer=raw_str,
        feedback_summary=feedback[:300],
        time_spent_seconds=elapsed,
    )
    return {
        "is_correct": is_correct,
        "verdict": verdict,
        "verification_mode": verification_mode,
        "feedback_markdown": feedback,
    }


def _render_bank_problem_view(problem_id: str, student_id: int) -> None:
    """In-place solver for a preloaded question_bank problem with Prev/Next navigation."""
    prob = get_public_bank_problem(problem_id, student_id=student_id)
    if not prob:
        st.warning("Problem not found.")
        st.session_state.pop("active_bank_problem_id", None)
        return

    prev_id, next_id = get_adjacent_bank_problem_ids(problem_id)

    nav1, nav2, nav3, nav4 = st.columns([1.2, 1.2, 1.2, 1.6])
    if nav1.button("← Back to Library", use_container_width=True, key="bp_back"):
        st.session_state.pop("active_bank_problem_id", None)
        st.session_state.pop("active_bank_eval", None)
        st.rerun()
    if nav2.button("◀ Prev Problem", disabled=prev_id is None, use_container_width=True, key="bp_prev"):
        st.session_state["active_bank_problem_id"] = prev_id
        st.session_state.pop("active_bank_eval", None)
        st.rerun()
    if nav3.button("Next Problem ▶", disabled=next_id is None, use_container_width=True, key="bp_next"):
        st.session_state["active_bank_problem_id"] = next_id
        st.session_state.pop("active_bank_eval", None)
        st.rerun()
    if nav4.button("Open in AI Tutor", type="primary", use_container_width=True, key="bp_ide"):
        st.session_state["active_bank_problem_id"] = prob["id"]
        if prob.get("legacy_question_id"):
            st.session_state["selected_question_id"] = int(prob["legacy_question_id"])
        st.session_state["nav_page"] = "AI Tutor"
        st.rerun()

    with st.container(border=True):
        render_problem_description(prob, show_hints=False, show_metadata=True, compact=False)

        langs = [l for l in prob.get("supported_languages", ["Python"]) if l in get_available_languages()] or ["Python"]
        selected_lang = st.selectbox("Language", langs, key=f"bp_lang_{problem_id}") if prob["question_type"] in ("Coding", "Algorithm Challenge") else prob["supported_languages"][0]

        if prob["question_type"] in ("Output Prediction", "Debugging", "Find-the-Error", "Code Completion") and prob.get("starter_code"):
            if prob["question_type"] in ("Output Prediction", "Find-the-Error"):
                st.code(prob["starter_code"], language="python")

        start_key = f"bp_start_{problem_id}"
        if start_key not in st.session_state:
            st.session_state[start_key] = time.time()

        ans: Any = ""
        if prob["question_type"] == "MCQ":
            ans = st.radio("Select your answer:", prob["options"], key=f"bp_mcq_{problem_id}")
        elif prob["question_type"] == "Output Prediction":
            ans = st.text_area("Predict the exact output:", height=90, key=f"bp_out_{problem_id}")
        elif prob["question_type"] in ("Coding", "Algorithm Challenge", "Debugging", "Code Completion"):
            ans = st.text_area(f"Your {selected_lang} code:", value=prob.get("starter_code", ""), height=220, key=f"bp_code_{problem_id}")
        else:
            ans = st.text_area("Write your answer / explanation:", height=140, key=f"bp_txt_{problem_id}")

        b_sub, b_h1, b_h2 = st.columns([1.6, 1, 1])
        hint_key = f"bp_hint_{problem_id}"
        if b_h1.button("💡 Hint 1", key=f"bp_h1_{problem_id}", use_container_width=True):
            st.session_state[hint_key] = 1
        if b_h2.button("📘 Hint 2", key=f"bp_h2_{problem_id}", use_container_width=True):
            st.session_state[hint_key] = 2

        shown = int(st.session_state.get(hint_key, 0))
        if shown and len(prob.get("hints", [])) >= shown:
            st.info(f"**Hint {shown}:** {prob['hints'][shown - 1]}")

        if b_sub.button("Submit & Evaluate", type="primary", key=f"bp_submit_{problem_id}", use_container_width=True):
            elapsed = max(1.0, time.time() - st.session_state.get(start_key, time.time()))
            with st.spinner("Evaluating submission..."):
                res = _grade_bank_problem(problem_id, ans, student_id, selected_lang, elapsed)
            st.session_state["active_bank_eval"] = res
            st.session_state["active_bank_eval_pid"] = problem_id
            st.rerun()

        ev = st.session_state.get("active_bank_eval")
        if ev and st.session_state.get("active_bank_eval_pid") == problem_id:
            vlabel = {
                "verified_execution": "✅ Verified Test Execution (Sample + Hidden)",
                "exact_check": "🎯 Exact Answer Check",
            }.get(ev["verification_mode"], "🤖 AI-Based Feedback Only")
            st.caption(f"Evaluation: **{vlabel}** · Verdict: `{ev['verdict']}`")
            if ev["is_correct"]:
                st.success(ev["feedback_markdown"])
            else:
                st.warning(ev["feedback_markdown"])


def render_practice(student_id: int = 1) -> None:
    """Render the preloaded paginated Question Bank & optional Gemini generator."""
    if st.session_state.get("active_bank_problem_id"):
        _render_bank_problem_view(st.session_state["active_bank_problem_id"], student_id)
        return

    student = get_student(student_id) or {"learning_level": "Beginner"}
    cur_level = str(student.get("learning_level", "Beginner"))
    counts = get_question_bank_counts(student_id)
    mentor = build_mentor_recommendations(student_id, current_level=cur_level)
    analytics = mentor["analytics"]

    st.title("Practice Question Bank")
    st.caption("Permanent, searchable, paginated library of original programming problems across 22 topics and 8 question formats.")

    # Summary strip from SQL GROUP BY counts
    c1, c2, c3, c4, c5 = st.columns([1.0, 1.65, 0.75, 0.85, 0.85])
    c1.metric("Total Problems", counts["total"])
    c2.metric("Easy / Med / Hard", f"{counts['by_difficulty'].get('Easy', 0)} / {counts['by_difficulty'].get('Medium', 0)} / {counts['by_difficulty'].get('Hard', 0)}")
    c3.metric("Solved", counts["solved"])
    c4.metric("Unsolved", counts["unsolved"])
    c5.metric("Accuracy", f"{analytics['overall_accuracy']:.0f}%")

    # Type availability chips
    type_summary = " · ".join(f"**{t}:** {cnt}" for t, cnt in counts["by_type"].items())
    st.caption(f"By format: {type_summary}")

    # Mentor Recommendations linking directly to EXISTING question_bank IDs
    rec_bank = mentor.get("recommended_bank_problems", [])
    if rec_bank:
        with st.expander("🧭 AI Learning Mentor — Recommended From Bank", expanded=False):
            st.caption(mentor["summary"])
            rc = st.columns(min(4, len(rec_bank)))
            for i, rp in enumerate(rec_bank[:4]):
                with rc[i]:
                    st.markdown(f"**`{rp['id']}` · {rp['title'][:28]}**")
                    st.caption(f"{rp['topic']} · {rp['difficulty']}")
                    if st.button("Solve", key=f"rec_bank_{rp['id']}", use_container_width=True):
                        st.session_state["active_bank_problem_id"] = rp["id"]
                        st.rerun()

    # Main Filter / Sort / Search Controls
    f1, f2, f3, f4, f5 = st.columns([1.3, 0.9, 1.1, 0.9, 0.9])
    topic_f = f1.selectbox("Topic", ["All"] + list(BANK_TOPICS), key="qb_topic")
    diff_f = f2.selectbox("Difficulty", ["All"] + list(BANK_DIFFICULTIES), key="qb_diff")
    type_f = f3.selectbox("Question Type", ["All"] + list(BANK_QUESTION_TYPES), key="qb_type")
    status_f = f4.selectbox("Status", ["All", "Unsolved", "Attempted", "Solved"], key="qb_status")
    sort_f = f5.selectbox("Sort By", ["id", "difficulty", "title", "topic", "type"], format_func=lambda s: s.title(), key="qb_sort")
    search_q = st.text_input("Search by title, keyword, or subtopic...", placeholder="e.g., binary search, recursion, SQL, stack...", key="qb_search")

    page_size = 20
    cur_page = int(st.session_state.get("qb_page", 1))
    result = query_question_bank(
        student_id,
        topic=topic_f,
        difficulty=diff_f,
        question_type=type_f,
        status=status_f,
        search=search_q,
        sort_by=sort_f,
        page=cur_page,
        page_size=page_size,
    )
    if cur_page > result["total_pages"]:
        cur_page = 1
        st.session_state["qb_page"] = 1
        result = query_question_bank(
            student_id,
            topic=topic_f,
            difficulty=diff_f,
            question_type=type_f,
            status=status_f,
            search=search_q,
            sort_by=sort_f,
            page=1,
            page_size=page_size,
        )

    st.write(f"Showing **{len(result['items'])}** of **{result['total']}** matching problem(s) · Page **{result['page']} / {result['total_pages']}**")

    if not result["items"]:
        st.info("No problems match your filters. Try clearing your search or selecting 'All'.")
    else:
        for item in result["items"]:
            st_icon = "✅" if item["status"] == "solved" else ("🟡" if item["status"] == "attempted" else "⚪")
            with st.container(border=True):
                ci, ca = st.columns([4.2, 1])
                with ci:
                    st.markdown(f"{st_icon} **`{item['id']}` · {item['title']}**")
                    st.caption(
                        f"**{item['difficulty']}** · `{item['question_type']}` · {item['topic']} ({item['subtopic']}) · "
                        f"Languages: {', '.join(item['supported_languages'][:4])}"
                    )
                with ca:
                    if st.button("Open", key=f"open_bp_{item['id']}", type="primary", use_container_width=True):
                        st.session_state["active_bank_problem_id"] = item["id"]
                        st.session_state.pop("active_bank_eval", None)
                        st.rerun()

        # Pagination bar
        pg1, pg2, pg3 = st.columns([1, 2, 1])
        if pg1.button("◀ Previous Page", disabled=cur_page <= 1, use_container_width=True):
            st.session_state["qb_page"] = max(1, cur_page - 1)
            st.rerun()
        pg2.markdown(f"<div style='text-align:center;padding-top:0.4rem;opacity:0.8;'>Page {result['page']} of {result['total_pages']}</div>", unsafe_allow_html=True)
        if pg3.button("Next Page ▶", disabled=cur_page >= result["total_pages"], use_container_width=True):
            st.session_state["qb_page"] = min(result["total_pages"], cur_page + 1)
            st.rerun()

    st.divider()

    # Optional secondary feature: Gemini AI extra question generator (collapsed by default)
    with st.expander("✨ Optional: Generate an Extra Question with Gemini AI", expanded=False):
        st.caption("Use this optional tool anytime you want an extra custom question beyond the preloaded bank.")
        g1, g2, g3, g4 = st.columns(4)
        gen_cat = g1.selectbox("Category", QUESTION_CATEGORIES, key="opt_gen_cat")
        gen_topic = g2.selectbox("Topic", EXTENDED_TOPICS, key="opt_gen_topic")
        gen_diff = g3.selectbox("Difficulty", DIFFICULTIES, key="opt_gen_diff")
        gen_lang = g4.selectbox("Language", get_available_languages(), key="opt_gen_lang")
        mcq_sub = st.radio("MCQ Type", MCQ_SUBTYPES, horizontal=True, key="opt_gen_mcq") if gen_cat == "MCQ" else "Single-Correct"

        if st.button("Generate Extra Question", key="opt_gen_btn"):
            with st.spinner("Generating extra question..."):
                new_q, note = generate_adaptive_question(
                    student_id=student_id,
                    category=gen_cat,
                    topic=gen_topic,
                    difficulty=gen_diff,
                    language=gen_lang,
                    mcq_subtype=mcq_sub,
                )
            st.success(f"Generated: **{new_q['title']}** ({note})")
            st.write(new_q["description"])

        prev_gen = get_generated_questions(student_id, limit=5)
        if prev_gen:
            st.caption("Recent AI-generated extras: " + " · ".join(f"`{g['title']}`" for g in prev_gen))

    with st.expander("🕒 Recent Practice History", expanded=False):
        recent_ph = get_practice_history(student_id, limit=12)
        if not recent_ph:
            st.info("No submissions recorded yet.")
        else:
            for item in recent_ph:
                icon = "✅" if item["is_correct"] else "🟡"
                st.markdown(f"- {icon} `{item['question_ref']}` · **{item['category']}** · {item['topic']} ({item['difficulty']}) — `{item['verdict']}`")
