"""Replit-Agent / Dark IDE Split-Pane Workspace & AI Tutor for CodeMentor AI.

Synchronized directly with the central `question_bank` repository so both
Practice (`pages/practice.py`) and AI Tutor (`pages/learn.py`) share the exact
same problem IDs, descriptions (`problem_view.py`), filters, and progress.
"""

from __future__ import annotations

import time
from typing import Any

import streamlit as st
from streamlit_ace import st_ace

from ai_tutor import (
    analyze_code,
    evaluate_attempt,
    evaluate_practice_answer,
    explain_error,
    explain_student_code,
    generate_hint,
    generate_quick_quiz,
    generate_walkthrough,
    get_ai_mode,
    get_last_ai_error,
    normalize_teaching_mode,
    respond_to_student,
    suggest_inline_fix,
)
from code_analyzer import analyze_python_code
from code_executor import execute_code, get_available_languages, run_test_cases
from database import (
    add_tutor_message,
    clear_tutor_messages,
    get_bank_problem_by_legacy_id,
    get_bank_problem_for_grading,
    get_public_bank_problem,
    get_question_bank_counts,
    get_student,
    get_tutor_messages,
    query_question_bank,
    record_attempt,
    record_bank_progress,
    record_practice_history,
)
from problem_view import render_problem_description
from memory_service import extract_memories_from_interaction, record_topic_outcome
from question_bank import get_starter_code
from seed_bank import BANK_DIFFICULTIES, BANK_QUESTION_TYPES, BANK_TOPICS, seed_all_batches

_ACE_LANG_MAP = {
    "Python": "python",
    "JavaScript": "javascript",
    "Java": "java",
    "C": "c_cpp",
    "C++": "c_cpp",
}

_FILE_EXT_MAP = {
    "Python": "solution.py",
    "JavaScript": "solution.js",
    "Java": "Main.java",
    "C": "solution.c",
    "C++": "solution.cpp",
}


def has_executable_python_code(code: str) -> bool:
    """Return True if code contains at least one non-empty, non-comment line."""
    if not code or not code.strip():
        return False
    return any(line.strip() and not line.strip().startswith("#") for line in code.splitlines())


def has_executable_code(code: str, language: str = "Python") -> bool:
    """Return True if code contains at least one non-empty, non-comment line for the given language."""
    if language == "Python":
        return has_executable_python_code(code)
    if not code or not code.strip():
        return False
    return any(
        line.strip() and not line.strip().startswith("//") and not line.strip().startswith("/*")
        for line in code.splitlines()
    )


def get_next_question_id(current_qid: int | str, sequence_ids: list[Any]) -> Any | None:
    """Return the next question ID in the practice sequence, or None if at the end."""
    if current_qid in sequence_ids:
        idx = sequence_ids.index(current_qid)
        if idx + 1 < len(sequence_ids):
            return sequence_ids[idx + 1]
    return None


def _get_messages(student_id: int, bank_id: str, legacy_qid: int | None) -> list[dict[str, Any]]:
    """Fetch tutor messages from SQLite (for legacy-linked items) or session memory (for new bank items)."""
    if legacy_qid is not None:
        return get_tutor_messages(student_id, legacy_qid)
    store = st.session_state.setdefault("bank_tutor_chats", {})
    return list(store.get(bank_id, []))


def _append_message(student_id: int, bank_id: str, legacy_qid: int | None, role: str, message: str, hint_level: int = 0) -> None:
    if legacy_qid is not None:
        add_tutor_message(student_id, legacy_qid, role, message, hint_level=hint_level)
    else:
        store = st.session_state.setdefault("bank_tutor_chats", {})
        store.setdefault(bank_id, []).append({"role": role, "message": message, "hint_level": hint_level})


def _clear_messages(student_id: int, bank_id: str, legacy_qid: int | None) -> None:
    if legacy_qid is not None:
        clear_tutor_messages(student_id, legacy_qid)
    else:
        store = st.session_state.setdefault("bank_tutor_chats", {})
        store[bank_id] = []


def _get_tutor_session(bank_id: str, has_attempted: bool = False) -> dict[str, Any]:
    """Return mutable per-problem teaching session memory stored in Streamlit session_state."""
    all_sessions = st.session_state.setdefault("tutor_sessions", {})
    sess = all_sessions.get(bank_id)
    if sess is None:
        sess = {
            "hints_given": [],
            "attempts_count": 1 if has_attempted else 0,
            "last_outcome": "",
            "prior_mistakes": [],
            "concepts_discussed": [],
            "active_practice_question": None,
        }
        all_sessions[bank_id] = sess
    elif has_attempted and sess["attempts_count"] == 0:
        sess["attempts_count"] = 1
    return sess


def _to_tutor_question_dict(public_prob: dict[str, Any]) -> dict[str, Any]:
    """Adapt a central question_bank record into the dict shape expected by ai_tutor helpers."""
    examples = public_prob.get("examples") or []
    sample_tests = public_prob.get("sample_tests") or []
    sample_input = str(examples[0]["input"]) if examples else (str(sample_tests[0].get("input", "")) if sample_tests else "")
    expected_output = str(examples[0]["output"]) if examples else (str(sample_tests[0].get("expected_output", "")) if sample_tests else "")
    return {
        "id": public_prob["id"],
        "legacy_question_id": public_prob.get("legacy_question_id"),
        "title": public_prob["title"],
        "description": public_prob["description"],
        "topic": public_prob["topic"],
        "subtopic": public_prob.get("subtopic", ""),
        "difficulty": public_prob["difficulty"],
        "question_type": public_prob["question_type"],
        "sample_input": sample_input,
        "expected_output": expected_output,
        "starter_code": public_prob.get("starter_code", ""),
        "hints": public_prob.get("hints", []),
        "solution_code": "",  # Never exposed in UI dict
    }


def _ensure_problem_state(problem: dict[str, Any], student_id: int, language: str = "Python") -> None:
    """Initialize editor code, timer, and welcome message when switching problems or languages."""
    pid = str(problem["id"])
    legacy_qid = problem.get("legacy_question_id")
    if st.session_state.get("active_bank_state_id") != pid:
        st.session_state["active_bank_state_id"] = pid
        st.session_state["active_qid"] = legacy_qid if legacy_qid is not None else pid
        st.session_state["active_lang"] = language
        starter = problem.get("starter_code", "")
        if language != "Python":
            starter = get_starter_code({"title": problem["title"], "starter_code": starter}, language)
        st.session_state["editor_code"] = starter
        st.session_state["editor_reset_counter"] = st.session_state.get("editor_reset_counter", 0)
        examples = problem.get("examples") or []
        sample_tests = problem.get("sample_tests") or []
        st.session_state["custom_stdin"] = (
            str(examples[0]["input"]) if examples else (str(sample_tests[0].get("input", "")) if sample_tests else "")
        )
        st.session_state["last_run_result"] = None
        st.session_state["last_suite_result"] = None
        st.session_state["hints_used_current"] = 0
        st.session_state["question_start_ts"] = time.time()

        history = _get_messages(student_id, pid, legacy_qid)
        if not history:
            _append_message(
                student_id,
                pid,
                legacy_qid,
                "tutor",
                (
                    f"Hi! I'm your CodeMentor Agent for **`{problem['id']}` · {problem['title']}** ({problem['topic']}). "
                    "Read the problem statement, write your solution on the right, and click **▶ Run** in the top bar!"
                ),
                hint_level=0,
            )
    elif st.session_state.get("active_lang") != language:
        st.session_state["active_lang"] = language
        starter = problem.get("starter_code", "")
        if language != "Python":
            starter = get_starter_code({"title": problem["title"], "starter_code": starter}, language)
        st.session_state["editor_code"] = starter
        st.session_state["editor_reset_counter"] = st.session_state.get("editor_reset_counter", 0) + 1
        st.session_state["last_run_result"] = None
        st.session_state["last_suite_result"] = None


def _render_playground(student_id: int, theme: str) -> None:
    """Render freeform multi-language Code Playground in dark IDE split-pane layout."""
    available_langs = get_available_languages()
    pg_lang = st.session_state.get("pg_lang", "Python")
    if pg_lang not in available_langs:
        pg_lang = available_langs[0]

    playground_question = {
        "id": 0,
        "title": f"{pg_lang} Code Playground",
        "topic": "Variables and Data Types",
        "difficulty": "Easy",
        "description": f"Freeform {pg_lang} sandbox for experimenting and testing ideas.",
        "sample_input": "",
        "expected_output": "",
        "starter_code": "# Welcome to the CodeMentor AI Playground!\nprint('Hello, CodeMentor AI!')\n",
    }

    if "playground_code" not in st.session_state or st.session_state.get("pg_active_lang") != pg_lang:
        st.session_state["pg_active_lang"] = pg_lang
        st.session_state["playground_code"] = get_starter_code(playground_question, pg_lang)
        st.session_state["pg_reset_cnt"] = st.session_state.get("pg_reset_cnt", 0) + 1
        st.session_state["pg_last_run"] = None

    if "playground_messages" not in st.session_state:
        st.session_state["playground_messages"] = [
            {
                "role": "tutor",
                "message": "Welcome to **Code Playground**! Pick any language, write code on the right, and click **▶ Run**.",
            }
        ]

    filename = _FILE_EXT_MAP.get(pg_lang, "solution.py")
    code = st.session_state["playground_code"]

    tb1, tb2, tb3, tb4 = st.columns([2.2, 1, 1, 1.2])
    with tb1:
        st.markdown(f"**</> Code Playground** · `{filename}`")
    with tb2:
        run_pg = st.button("▶ Run", type="primary", use_container_width=True, key="pg_run")
    with tb3:
        reset_pg = st.button("↺ Reset", use_container_width=True, key="pg_clear")
    with tb4:
        chosen_pg_lang = st.selectbox(
            "Language",
            options=available_langs,
            index=available_langs.index(pg_lang),
            key="pg_lang_select",
            label_visibility="collapsed",
        )
        if chosen_pg_lang != pg_lang:
            st.session_state["pg_lang"] = chosen_pg_lang
            st.rerun()

    col_agent, col_code = st.columns([0.95, 1.25], gap="medium")

    with col_agent:
        engine_label = "Gemini Flash" if get_ai_mode() == "gemini" else "Rule-Based AST"
        st.markdown(
            f"""
            <div class="cm-ide-tabbar">
                <span class="cm-ide-tab-active">✨ Agent</span>
                <span class="cm-tag-pill">{engine_label}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown(
            f"""
            <div class="cm-checkpoint-card">
                <div style="display:flex;justify-content:space-between;">
                    <span>○ Sandbox Workspace</span>
                    <span style="color:#10b981;font-weight:600;">Active</span>
                </div>
                <div style="opacity:0.7;margin-top:0.2rem;">Language: {pg_lang} · Isolated Runner</div>
            </div>
            <div class="cm-agent-status-bar">✨ Ready to assist on {filename}</div>
            """,
            unsafe_allow_html=True,
        )

        p1, p2, p3 = st.columns(3)
        if p1.button("📖 Explain", use_container_width=True, key="pg_explain"):
            st.session_state["playground_messages"].append({"role": "student", "message": "Explain what my code does."})
            st.session_state["playground_messages"].append(
                {"role": "tutor", "message": explain_student_code(code, question=playground_question, language=pg_lang)}
            )
            st.rerun()
        if p2.button("🔍 Review", use_container_width=True, key="pg_review"):
            analysis = analyze_code(code, question=playground_question, language=pg_lang)
            st.session_state["playground_messages"].append({"role": "student", "message": "Review my code."})
            st.session_state["playground_messages"].append({"role": "tutor", "message": analysis["summary"]})
            st.rerun()
        if p3.button("🗑️ Clear", use_container_width=True, key="pg_clr_chat"):
            st.session_state["playground_messages"] = []
            st.rerun()

        chat_box = st.container(height=360)
        with chat_box:
            for msg in st.session_state["playground_messages"]:
                label = "🧑‍🎓 You" if msg["role"] == "student" else "✨ Agent"
                with st.chat_message("user" if msg["role"] == "student" else "assistant"):
                    st.markdown(f"**{label}**\n\n{msg['message']}")

        with st.form("pg_chat_form", clear_on_submit=True):
            fc_in, fc_btn = st.columns([4.2, 1])
            pg_prompt = fc_in.text_input("Message Agent...", placeholder="Message Agent...", label_visibility="collapsed")
            pg_send = fc_btn.form_submit_button("Send", type="primary", use_container_width=True)
            if pg_send and pg_prompt.strip():
                st.session_state["playground_messages"].append({"role": "student", "message": pg_prompt.strip()})
                reply = respond_to_student(
                    pg_prompt.strip(),
                    question=playground_question,
                    student_code=code,
                    has_attempted=True,
                    conversation_history=st.session_state["playground_messages"],
                    language=pg_lang,
                    student_id=student_id,
                )
                st.session_state["playground_messages"].append({"role": "tutor", "message": reply})
                st.rerun()

    with col_code:
        st.markdown(
            f"""
            <div class="cm-ide-tabbar">
                <span class="cm-ide-tab-active">&lt;/&gt; Workspace</span>
                <span style="opacity:0.7;font-size:0.76rem;">{pg_lang}</span>
            </div>
            <div class="cm-editor-chrome">
                <span>📄 {filename}</span>
                <span>UTF-8</span>
            </div>
            """,
            unsafe_allow_html=True,
        )
        ace_theme = "tomorrow_night" if theme == "dark" else "github"
        ace_lang = _ACE_LANG_MAP.get(pg_lang, "python")
        new_code = st_ace(
            value=code,
            language=ace_lang,
            theme=ace_theme,
            keybinding="vscode",
            font_size=14,
            tab_size=4,
            show_gutter=True,
            show_print_margin=False,
            wrap=False,
            auto_update=True,
            height=340,
            key=f"pg_ace_{pg_lang}_{st.session_state.get('pg_reset_cnt', 0)}",
        )
        if new_code is None:
            new_code = code
        st.session_state["playground_code"] = new_code

        with st.expander("Custom Input (stdin)", expanded=False):
            pg_stdin = st.text_area("Input passed to stdin", key="pg_stdin", height=70)

        if reset_pg:
            st.session_state["playground_code"] = get_starter_code(playground_question, pg_lang)
            st.session_state["pg_reset_cnt"] = st.session_state.get("pg_reset_cnt", 0) + 1
            st.session_state["pg_last_run"] = None
            st.rerun()

        if run_pg:
            if not has_executable_code(new_code, pg_lang):
                st.warning(f"Write some {pg_lang} code first.")
            else:
                with st.spinner(f"Running {pg_lang} in isolated sandbox..."):
                    st.session_state["pg_last_run"] = execute_code(new_code, language=pg_lang, stdin_data=pg_stdin)

        pg_res = st.session_state.get("pg_last_run")
        footer_status = "● Ready" if pg_res is None else ("✓ Executed cleanly" if pg_res.success else f"✕ {pg_res.error_type or 'Error'}")
        st.markdown(
            f"""
            <div class="cm-editor-footer">
                <span>{footer_status}</span>
                <span>{len(new_code.splitlines())} lines</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if pg_res is not None:
            if pg_res.success:
                st.success("Program finished without errors.")
                st.code(pg_res.stdout if pg_res.stdout else "(no output)", language="text")
            else:
                line_info = f" (Line {pg_res.error_line})" if pg_res.error_line else ""
                st.error(f"{pg_res.error_type or 'Error'}{line_info}")
                st.code(pg_res.stderr, language="text")


def render_playground(student_id: int = 1) -> None:
    """Standalone entry point for the Code Playground sidebar page."""
    student = get_student(student_id) or {"theme": "dark"}
    _render_playground(student_id, student.get("theme", "dark"))


def _render_ide_svg(name: str) -> str:
    """Return crisp inline SVG glyphs matching the Stitch AI Tutor IDE mockup."""
    icons = {
        "bot": (
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#FFB2B9" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<rect x="4" y="8" width="16" height="12" rx="3"/><path d="M12 8V4"/><circle cx="12" cy="3" r="1"/>'
            '<circle cx="9" cy="14" r="1" fill="#FFB2B9"/><circle cx="15" cy="14" r="1" fill="#FFB2B9"/>'
            '<path d="M9 17h6"/></svg>'
        ),
        "file": (
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#4CD7F6" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
            '<polyline points="14 2 14 8 20 8"/></svg>'
        ),
        "check": (
            '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<circle cx="12" cy="12" r="9"/><path d="m8.5 12.5 2.5 2.5 4.5-5"/></svg>'
        ),
    }
    return icons.get(name, "")


def _render_problem_panel_html(problem: dict[str, Any]) -> tuple[str, str]:
    """Return formatted HTML for the Description tab body and Constraints card."""
    import html as _html
    import re as _re

    def _fmt(text: str) -> str:
        esc = _html.escape(str(text))
        return _re.sub(r"`([^`]+)`", r"<code>\1</code>", esc)

    desc_html = f"<div class='cm-tutor-desc'>{_fmt(problem.get('description', ''))}</div>"

    inp_fmt = str(problem.get("input_format") or "").strip()
    out_fmt = str(problem.get("output_format") or "").strip()
    io_html = ""
    if inp_fmt or out_fmt:
        in_card = (
            f"<div class='cm-tutor-subcard'><div class='cm-tutor-subcard-title'>Input Format</div>"
            f"<div class='cm-tutor-subcard-body'>{_fmt(inp_fmt or 'None')}</div></div>"
        )
        out_card = (
            f"<div class='cm-tutor-subcard'><div class='cm-tutor-subcard-title'>Output Format</div>"
            f"<div class='cm-tutor-subcard-body'>{_fmt(out_fmt or 'None')}</div></div>"
        )
        io_html = f"<div class='cm-tutor-io-grid'>{in_card}{out_card}</div>"

    constraints = problem.get("constraints") or []
    clarification = str(problem.get("clarification") or "").strip()
    cons_parts = []
    if clarification:
        cons_parts.append(_fmt(clarification))
    if constraints:
        cons_parts.append(" ".join(f"<code>{_html.escape(str(c))}</code>" for c in constraints))
    cons_html = ""
    if cons_parts:
        cons_html = (
            "<div class='cm-tutor-subcard cm-tutor-cons-card'>"
            "<div class='cm-tutor-subcard-title'>Constraints &amp; Edge Cases</div>"
            f"<div class='cm-tutor-subcard-body'>{'<br/>'.join(cons_parts)}</div>"
            "</div>"
        )
    return desc_html + io_html + cons_html, ""


def render_learn(student_id: int = 1) -> None:
    """Render the 3-column Stitch AI Tutor IDE backed by the central question_bank."""
    import html as _html

    student = get_student(student_id) or {"theme": "dark", "learning_level": "Beginner"}
    theme = student.get("theme", "dark")

    # Guarantee central question_bank is seeded even in isolated temp test DBs
    counts = get_question_bank_counts(student_id)
    if counts["total"] == 0:
        seed_all_batches(include_legacy=True, files=[])
        counts = get_question_bank_counts(student_id)

    # Read persisted filter values (updated inside the Question Bank popover)
    f_topic = st.session_state.get("tutor_filter_topic", "All")
    f_diff = st.session_state.get("tutor_filter_diff", "All")
    f_type = st.session_state.get("tutor_filter_type", "All")

    bank_res = query_question_bank(
        student_id,
        topic=f_topic,
        difficulty=f_diff,
        question_type=f_type,
        page=1,
        page_size=100,
    )
    items = bank_res["items"]
    if not items:
        st.markdown("<span class='cm-tutor-page-marker'></span>", unsafe_allow_html=True)
        with st.popover("Question Bank", icon=":material/filter_list:"):
            st.selectbox("Topic", ["All"] + list(BANK_TOPICS), key="tutor_filter_topic")
            st.selectbox("Difficulty", ["All"] + list(BANK_DIFFICULTIES), key="tutor_filter_diff")
            st.selectbox("Question Type", ["All"] + list(BANK_QUESTION_TYPES), key="tutor_filter_type")
        st.warning("No published questions match your current filters.")
        return

    item_map = {it["id"]: it for it in items}
    q_options = {
        it["id"]: f"{it['id']}  {it['title']}"
        for it in items
    }

    # Resolve active selection: prefer active_bank_problem_id, honor explicit selected_question_id changes
    desired_bank_id = st.session_state.get("active_bank_problem_id")
    sel_legacy = st.session_state.get("selected_question_id")
    if sel_legacy is not None and sel_legacy != st.session_state.get("_last_synced_legacy_qid"):
        legacy_match = get_bank_problem_by_legacy_id(int(sel_legacy), student_id=student_id)
        if legacy_match:
            desired_bank_id = legacy_match["id"]
    elif desired_bank_id is None and sel_legacy is not None:
        legacy_match = get_bank_problem_by_legacy_id(int(sel_legacy), student_id=student_id)
        if legacy_match:
            desired_bank_id = legacy_match["id"]

    if desired_bank_id and desired_bank_id not in q_options:
        extra = get_public_bank_problem(str(desired_bank_id), student_id=student_id)
        if extra:
            q_options = {extra["id"]: f"{extra['id']}  {extra['title']}", **q_options}
            item_map[extra["id"]] = extra

    option_keys = list(q_options.keys())
    default_bank_id = desired_bank_id if desired_bank_id in q_options else option_keys[0]

    available_langs = get_available_languages()
    default_lang = st.session_state.get("selected_language", "Python")
    if default_lang not in available_langs:
        default_lang = available_langs[0]

    # Page marker scopes the full-width 3-column IDE styling exclusively to AI Tutor
    st.markdown("<span class='cm-tutor-page-marker'></span>", unsafe_allow_html=True)

    # ==================== TOP IDE TOOLBAR ====================
    # CRITICAL: Keep Run = st.button[0] and Submit = st.button[1] (Question Bank & menu are popovers!)
    tb_qb, tb_sel, tb_stat, tb_gap, tb_lang, tb_run, tb_sub, tb_more = st.columns(
        [1.36, 1.92, 0.78, 0.12, 0.96, 0.72, 0.85, 0.42],
        gap="small",
        vertical_alignment="center",
    )
    with tb_qb:
        with st.popover("Question Bank", icon=":material/filter_list:", use_container_width=True):
            st.caption("Filter Central Question Bank")
            st.selectbox("Topic", ["All"] + list(BANK_TOPICS), key="tutor_filter_topic")
            st.selectbox("Difficulty", ["All"] + list(BANK_DIFFICULTIES), key="tutor_filter_diff")
            st.selectbox("Question Type", ["All"] + list(BANK_QUESTION_TYPES), key="tutor_filter_type")
    with tb_sel:
        selected_bank_id = st.selectbox(
            "Select Challenge",
            options=option_keys,
            index=option_keys.index(default_bank_id),
            format_func=lambda pid: q_options[pid],
            label_visibility="collapsed",
        )
    with tb_stat:
        raw_status = str(item_map[selected_bank_id].get("status", "unsolved")).lower()
        if raw_status == "solved":
            stat_cls, stat_txt = "cm-status-pill-solved", f"{_render_ide_svg('check')}<span>Solved</span>"
        elif raw_status == "attempted":
            stat_cls, stat_txt = "cm-status-pill-attempted", "<span>Attempted</span>"
        else:
            stat_cls, stat_txt = "cm-status-pill-unsolved", "<span>Unsolved</span>"
        st.markdown(f"<div class='cm-status-pill {stat_cls}'>{stat_txt}</div>", unsafe_allow_html=True)
    with tb_lang:
        selected_lang = st.selectbox(
            "Language",
            options=available_langs,
            index=available_langs.index(default_lang),
            key="challenge_lang_select",
            label_visibility="collapsed",
        )
    with tb_run:
        run_clicked = st.button("Run", icon=":material/play_arrow:", use_container_width=True, key="ide_run_btn")
    with tb_sub:
        submit_clicked = st.button("Submit", icon=":material/check:", type="primary", use_container_width=True, key="ide_submit_btn")
    with tb_more:
        with st.popover("⋮"):
            cur_meta = item_map.get(selected_bank_id, {})
            st.caption(f"**ID:** `{selected_bank_id}`")
            st.caption(f"**Source:** {cur_meta.get('source', 'CodeMentor AI')}")
            st.caption(f"**License:** `{cur_meta.get('license', 'Original')}`")
            langs_list = ", ".join(cur_meta.get("supported_languages") or available_langs)
            st.caption(f"**Languages:** {langs_list}")

    st.markdown("<div class='cm-tutor-toolbar-rule'></div>", unsafe_allow_html=True)

    st.session_state["selected_language"] = selected_lang
    st.session_state["active_bank_problem_id"] = selected_bank_id

    public_prob = get_public_bank_problem(selected_bank_id, student_id=student_id)
    if not public_prob:
        st.error("Could not load selected problem from central question_bank.")
        return

    legacy_qid: int | None = public_prob.get("legacy_question_id")
    if legacy_qid is not None:
        st.session_state["selected_question_id"] = int(legacy_qid)
        st.session_state["_last_synced_legacy_qid"] = int(legacy_qid)

    _ensure_problem_state(public_prob, student_id, language=selected_lang)
    has_attempted = int(public_prob.get("attempts_count", 0)) > 0
    skill_level = str(student.get("learning_level", "Beginner"))
    tutor_session = _get_tutor_session(selected_bank_id, has_attempted=has_attempted)
    if public_prob.get("topic") and public_prob["topic"] not in tutor_session["concepts_discussed"]:
        tutor_session["concepts_discussed"].append(public_prob["topic"])

    question = _to_tutor_question_dict(public_prob)
    filename = _FILE_EXT_MAP.get(selected_lang, "solution.py")
    code = st.session_state.get("editor_code", public_prob.get("starter_code", ""))

    # Active teaching mode (persisted for 2x2 button grid)
    mode_options = [
        ("Learn Mode", "Learn", ":material/menu_book:"),
        ("Problem-Solving Mode", "Hint / Solve", ":material/lightbulb:"),
        ("Code Review Mode", "Review", ":material/rate_review:"),
        ("Practice Mode", "Practice", ":material/quiz:"),
    ]
    if "cursor_tutor_mode" not in st.session_state or st.session_state["cursor_tutor_mode"] not in [m[0] for m in mode_options]:
        st.session_state["cursor_tutor_mode"] = "Learn Mode"
    tutor_mode = st.session_state["cursor_tutor_mode"]
    canonical_mode = normalize_teaching_mode(tutor_mode)

    # ==================== 3-COLUMN STITCH IDE WORKSPACE ====================
    col_prob, col_code, col_mentor = st.columns([1.0, 1.32, 1.0], gap="small")

    # -------------------- COLUMN 2: CODE EDITOR (rendered early so Run/Submit update state cleanly) --------------------
    with col_code:
        with st.container(border=True):
            st.markdown("<span class='cm-ide-panel-anchor'></span>", unsafe_allow_html=True)
            line_total = max(1, len(code.splitlines()))
            st.markdown(
                f"""
                <div class="cm-tutor-editor-head">
                    <span class="cm-tutor-file-pill">{_render_ide_svg('file')}<span>{_html.escape(filename)}</span></span>
                    <span class="cm-tutor-editor-meta">
                        <span class="cm-dot-live"></span>
                        <span class="cm-mono">{line_total} lines · {_html.escape(selected_lang)}</span>
                    </span>
                </div>
                """,
                unsafe_allow_html=True,
            )

            ace_theme = "tomorrow_night" if theme == "dark" else "github"
            ace_lang = _ACE_LANG_MAP.get(selected_lang, "python")
            editor_key = f"ace_editor_{selected_bank_id}_{selected_lang}_{st.session_state.get('editor_reset_counter', 0)}"
            edited_code = st_ace(
                value=code,
                language=ace_lang,
                theme=ace_theme,
                keybinding="vscode",
                font_size=13,
                tab_size=4,
                show_gutter=True,
                show_print_margin=False,
                wrap=False,
                auto_update=True,
                height=385,
                key=editor_key,
            )
            if edited_code is not None:
                code = edited_code
            st.session_state["editor_code"] = code
            issues = analyze_python_code(code) if selected_lang == "Python" else []

            if run_clicked:
                if not has_executable_code(code, selected_lang):
                    st.session_state["last_run_result"] = None
                    st.session_state["last_suite_result"] = None
                    st.warning(f"Write some {selected_lang} code first.")
                else:
                    with st.spinner(f"Running {selected_lang} in isolated sandbox..."):
                        res = execute_code(code, language=selected_lang, stdin_data=st.session_state.get("custom_stdin", ""))
                    st.session_state["last_run_result"] = res
                    st.session_state["last_suite_result"] = None
                    if not res.success and res.stderr:
                        explanation = explain_error(res.stderr, student_code=code, question=question, language=selected_lang)
                        _append_message(student_id, selected_bank_id, legacy_qid, "tutor", explanation, hint_level=0)

            if submit_clicked:
                if not has_executable_code(code, selected_lang):
                    st.session_state["last_run_result"] = None
                    st.session_state["last_suite_result"] = None
                    st.warning(f"Write some {selected_lang} code first.")
                else:
                    elapsed = max(1.0, time.time() - st.session_state.get("question_start_ts", time.time()))
                    full_prob = get_bank_problem_for_grading(selected_bank_id)
                    all_tests = list((full_prob or {}).get("sample_tests") or []) + list((full_prob or {}).get("hidden_tests") or [])
                    with st.spinner(f"Running {selected_lang} test cases..."):
                        suite = run_test_cases(code, all_tests, language=selected_lang)
                    st.session_state["last_suite_result"] = suite
                    st.session_state["last_run_result"] = None
                    hints_used = int(st.session_state.get("hints_used_current", 0))

                    record_bank_progress(
                        student_id=student_id,
                        problem_id=selected_bank_id,
                        passed=suite.passed,
                        verdict="correct" if suite.passed else ("runtime_error" if suite.first_error else "incorrect_output"),
                        submitted_answer=code,
                    )
                    record_practice_history(
                        student_id=student_id,
                        question_ref=selected_bank_id,
                        category=public_prob["question_type"],
                        topic=public_prob["topic"],
                        subtopic=public_prob.get("subtopic", ""),
                        difficulty=public_prob["difficulty"],
                        language=selected_lang,
                        is_correct=suite.passed,
                        verdict="correct" if suite.passed else ("runtime_error" if suite.first_error else "incorrect_output"),
                        verification_mode="verified_execution" if all_tests else "ai_feedback_only",
                        error_type=suite.first_error[:60] if suite.first_error else "",
                        submitted_answer=code,
                        time_spent_seconds=elapsed,
                    )
                    if legacy_qid is not None:
                        record_attempt(
                            student_id=student_id,
                            question_id=int(legacy_qid),
                            submitted_code=code,
                            passed=suite.passed,
                            passed_cases=suite.passed_cases,
                            total_cases=suite.total_cases,
                            error_message=suite.first_error,
                            hints_used=hints_used,
                            time_spent_seconds=elapsed,
                        )
                    st.session_state["question_start_ts"] = time.time()
                    try:
                        record_topic_outcome(
                            student_id=student_id,
                            topic=public_prob["topic"],
                            passed=bool(suite.passed),
                        )
                        extract_memories_from_interaction(
                            student_id=student_id,
                            conversation_text=f"Submission verdict: {'passed' if suite.passed else 'failed'}",
                            student_code=code,
                            topic=public_prob["topic"],
                            error_message=suite.first_error or "",
                            passed=bool(suite.passed),
                            question_id=selected_bank_id,
                        )
                    except Exception:
                        pass

                    tutor_session["attempts_count"] = int(tutor_session.get("attempts_count", 0)) + 1
                    tutor_session["last_outcome"] = (
                        f"passed ({suite.passed_cases}/{suite.total_cases})"
                        if suite.passed
                        else f"failed ({suite.passed_cases}/{suite.total_cases})"
                    )
                    messages_now = _get_messages(student_id, selected_bank_id, legacy_qid)
                    eval_res = evaluate_attempt(
                        question,
                        code,
                        language=selected_lang,
                        test_result=suite,
                        skill_level=skill_level,
                        conversation_history=messages_now,
                        session_state=tutor_session,
                    )
                    for m in eval_res["mistakes"][:2]:
                        if m not in tutor_session["prior_mistakes"]:
                            tutor_session["prior_mistakes"].append(m)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", eval_res["feedback_markdown"], hint_level=0)
                    st.rerun()

            run_res = st.session_state.get("last_run_result")
            suite_res = st.session_state.get("last_suite_result")
            if suite_res is not None:
                stdin_status = f"Passed {suite_res.passed_cases}/{suite_res.total_cases}" if suite_res.passed else f"Failed {suite_res.passed_cases}/{suite_res.total_cases}"
                stdin_cls = "cm-text-green" if suite_res.passed else "cm-text-pink"
            elif run_res is not None:
                stdin_status = "Executed" if run_res.success else (run_res.error_type or "Error")
                stdin_cls = "cm-text-green" if run_res.success else "cm-text-pink"
            else:
                stdin_status, stdin_cls = "Ready", "cm-text-green"

            st.markdown(
                f"""
                <div class="cm-tutor-stdin-head">
                    <span>Custom Test Input (stdin)</span>
                    <span class="cm-mono {stdin_cls}">{_html.escape(stdin_status)}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
            st.text_area("Input passed to stdin", key="custom_stdin", height=64, label_visibility="collapsed", placeholder="Enter test input...")

    # -------------------- COLUMN 1: PROBLEM DESCRIPTION --------------------
    with col_prob:
        with st.container(border=True):
            st.markdown("<span class='cm-ide-panel-anchor'></span>", unsafe_allow_html=True)
            diff_val = str(public_prob.get("difficulty", "Easy"))
            diff_color = "#34D399" if diff_val in ("Easy", "Beginner") else ("#FFB873" if diff_val in ("Medium", "Intermediate") else "#FFB4AB")
            sub_val = str(public_prob.get("subtopic", "") or "")
            sub_txt = f" · {sub_val}" if sub_val and sub_val != public_prob.get("topic") else ""

            st.markdown(
                f"""
                <div class="cm-tutor-prob-top">
                    <span class="cm-mono cm-text-cyan">{_html.escape(str(public_prob['id']))}</span>
                    <span style="color:{diff_color};font-weight:600;font-size:0.78rem;">{_html.escape(diff_val)} · {_html.escape(str(public_prob['question_type']))}</span>
                </div>
                <div class="cm-headline cm-tutor-prob-title">{_html.escape(str(public_prob['title']))}</div>
                <div class="cm-tutor-prob-sub">{_html.escape(str(public_prob['topic']) + sub_txt)}</div>
                """,
                unsafe_allow_html=True,
            )

            examples = list(public_prob.get("examples") or [])
            if not examples and public_prob.get("sample_tests"):
                for tc in public_prob["sample_tests"]:
                    examples.append(
                        {
                            "input": str(tc.get("input", "")),
                            "output": str(tc.get("expected_output", "")),
                            "explanation": str(tc.get("explanation", "")),
                        }
                    )
            hints = list(public_prob.get("hints") or [])

            tab_desc, tab_ex, tab_hints = st.tabs(["Description", f"Examples ({len(examples)})", "Hints"])
            with tab_desc:
                desc_body_html, _ = _render_problem_panel_html(public_prob)
                st.markdown(desc_body_html, unsafe_allow_html=True)
            with tab_ex:
                if not examples:
                    st.caption("No examples provided for this problem.")
                for idx, ex in enumerate(examples, start=1):
                    ex_in = _html.escape(str(ex.get("input", "")).rstrip("\n") or "(none)")
                    ex_out = _html.escape(str(ex.get("output", "")).rstrip("\n") or "(empty)")
                    ex_exp = _html.escape(str(ex.get("explanation") or "").strip())
                    exp_block = f"<div class='cm-tutor-subcard-body' style='margin-top:0.45rem;'><strong>Explanation:</strong> {ex_exp}</div>" if ex_exp else ""
                    st.markdown(
                        f"""
                        <div class="cm-tutor-subcard" style="margin-bottom:0.55rem;">
                            <div class="cm-tutor-subcard-title">Example {idx}</div>
                            <div class="cm-tutor-io-grid" style="margin-top:0.35rem;">
                                <div><div style="font-size:0.72rem;color:#869397;margin-bottom:0.2rem;">Input</div><pre class="cm-tutor-ex-pre">{ex_in}</pre></div>
                                <div><div style="font-size:0.72rem;color:#869397;margin-bottom:0.2rem;">Output</div><pre class="cm-tutor-ex-pre">{ex_out}</pre></div>
                            </div>
                            {exp_block}
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
            with tab_hints:
                if not hints:
                    st.caption("Ask the AI Mentor on the right for progressive hints!")
                labels = ["Hint 1 (Conceptual)", "Hint 2 (Approach)", "Hint 3 (Implementation)"]
                for i, h in enumerate(hints[:3]):
                    st.markdown(
                        f"""
                        <div class="cm-tutor-subcard" style="margin-bottom:0.5rem;">
                            <div class="cm-tutor-subcard-title cm-text-cyan">{labels[i]}</div>
                            <div class="cm-tutor-subcard-body">{_html.escape(str(h))}</div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

            st.markdown("<div class='cm-tutor-footer-rule'></div>", unsafe_allow_html=True)
            pf1, pf2 = st.columns([0.92, 1.25], vertical_alignment="center")
            with pf1:
                st.markdown("<div style='font-size:0.78rem;font-weight:600;color:#BCC9CD;'>Starter</div>", unsafe_allow_html=True)
            with pf2:
                if st.button("Rollback Code", icon=":material/restart_alt:", use_container_width=True, key="rollback_starter_btn"):
                    starter = public_prob.get("starter_code", "")
                    if selected_lang != "Python":
                        starter = get_starter_code({"title": public_prob["title"], "starter_code": starter}, selected_lang)
                    st.session_state["editor_code"] = starter
                    st.session_state["editor_reset_counter"] = st.session_state.get("editor_reset_counter", 0) + 1
                    st.session_state["last_run_result"] = None
                    st.session_state["last_suite_result"] = None
                    st.rerun()

    # -------------------- COLUMN 3: AI MENTOR PANEL --------------------
    with col_mentor:
        with st.container(border=True):
            st.markdown("<span class='cm-ide-panel-anchor'></span>", unsafe_allow_html=True)
            engine_label = "Gemini Flash" if get_ai_mode() == "gemini" else "Rule-Based AST"
            st.markdown(
                f"""
                <div class="cm-card-head" style="margin-bottom:0.4rem;">
                    <div class="cm-card-title-group">
                        <span class="cm-tutor-bot-icon">{_render_ide_svg('bot')}</span>
                        <span class="cm-headline" style="font-size:1.05rem;font-weight:600;color:#E2E2E9;">AI Mentor</span>
                    </div>
                    <span class="cm-dash-pill cm-text-cyan">{engine_label}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

            last_err = ""
            if run_res is not None and not run_res.success:
                last_err = run_res.stderr
            elif suite_res is not None and suite_res.first_error:
                last_err = suite_res.first_error

            line_cnt = len([ln for ln in code.splitlines() if ln.strip()])
            pills_html = (
                f"<span class='cm-ctx-pill'>@{_html.escape(str(public_prob['id']))}</span>"
                f"<span class='cm-ctx-pill'>@{_html.escape(filename)} ({line_cnt}L)</span>"
            )
            if last_err:
                pills_html += "<span class='cm-ctx-pill cm-ctx-pill-err'>@Error</span>"
            if issues:
                pills_html += f"<span class='cm-ctx-pill cm-ctx-pill-warn'>@AST ({len(issues)})</span>"
            st.markdown(f"<div class='cm-context-pills' style='margin:0.15rem 0 0.45rem 0;'>{pills_html}</div>", unsafe_allow_html=True)

            # 2x2 Mode Grid (active mode styled cyan via secondary/primary visual distinction or custom active key)
            m_row1 = st.columns(2, gap="small")
            for idx, (full_name, short_lbl, ico) in enumerate(mode_options[:2]):
                with m_row1[idx]:
                    is_active = tutor_mode == full_name
                    if st.button(
                        short_lbl,
                        icon=ico,
                        key=f"mode_btn_{idx}",
                        use_container_width=True,
                        type="secondary",
                        help=full_name,
                    ):
                        if not is_active:
                            st.session_state["cursor_tutor_mode"] = full_name
                            st.rerun()
            m_row2 = st.columns(2, gap="small")
            for idx, (full_name, short_lbl, ico) in enumerate(mode_options[2:]):
                with m_row2[idx]:
                    is_active = tutor_mode == full_name
                    if st.button(
                        short_lbl,
                        icon=ico,
                        key=f"mode_btn_{idx + 2}",
                        use_container_width=True,
                        type="secondary",
                        help=full_name,
                    ):
                        if not is_active:
                            st.session_state["cursor_tutor_mode"] = full_name
                            st.rerun()

            # Mark active mode pill border in cyan via CSS marker
            active_idx = [m[0] for m in mode_options].index(tutor_mode) + 1
            st.markdown(
                f"<span class='cm-active-mode-marker' data-active-mode='{active_idx}'></span>"
                f"<div class='cm-tutor-status-bar'>Assisting on {_html.escape(filename)} · {_html.escape(tutor_mode)}</div>",
                unsafe_allow_html=True,
            )

            messages = _get_messages(student_id, selected_bank_id, legacy_qid)
            full_for_hints = get_bank_problem_for_grading(selected_bank_id) or {}
            tutor_q_with_sol = dict(question, solution_code=str(full_for_hints.get("solution_code", "")))

            patch = st.session_state.get("pending_inline_fix")
            if patch and st.session_state.get("pending_inline_fix_qid") == selected_bank_id:
                st.markdown(
                    f"""
                    <div class="cm-diff-box">
                        <div class="cm-diff-head">Inline Fix · Line {patch['line']} — {_html.escape(str(patch['reason']))}</div>
                        <div class="cm-diff-del">- {_html.escape(str(patch['old_line']))}</div>
                        <div class="cm-diff-add">+ {_html.escape(str(patch['new_line']))}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                ac1, ac2 = st.columns(2)
                if ac1.button("Accept Fix", icon=":material/check:", type="primary", use_container_width=True, key="accept_diff_btn"):
                    code_lines = code.splitlines()
                    idx_line = patch["line"] - 1
                    if 0 <= idx_line < len(code_lines):
                        code_lines[idx_line] = patch["new_line"]
                        st.session_state["editor_code"] = "\n".join(code_lines) + ("\n" if code.endswith("\n") else "")
                        st.session_state["editor_reset_counter"] = st.session_state.get("editor_reset_counter", 0) + 1
                    st.session_state.pop("pending_inline_fix", None)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", f"Applied fix on Line {patch['line']}. Click **Run** to test!", hint_level=0)
                    st.rerun()
                if ac2.button("Reject", icon=":material/close:", use_container_width=True, key="reject_diff_btn"):
                    st.session_state.pop("pending_inline_fix", None)
                    st.rerun()

            if st.session_state.get("active_quiz") and st.session_state.get("active_quiz_qid") == selected_bank_id:
                quiz = st.session_state["active_quiz"]
                with st.container(border=True):
                    st.markdown(f"**Quick Concept Check ({public_prob['topic']})**")
                    st.write(quiz["question"])
                    choice = st.radio("Choose an answer:", options=quiz["options"], key=f"quiz_radio_{selected_bank_id}", label_visibility="collapsed")
                    qc1, qc2 = st.columns(2)
                    if qc1.button("Check", type="primary", use_container_width=True, key="quiz_check_btn"):
                        eval_q = evaluate_practice_answer(quiz, choice, language=selected_lang, skill_level=skill_level, conversation_history=messages)
                        _append_message(student_id, selected_bank_id, legacy_qid, "student", f"Practice answer: {choice}", hint_level=0)
                        _append_message(student_id, selected_bank_id, legacy_qid, "tutor", eval_q["feedback_markdown"], hint_level=0)
                        st.rerun()
                    if qc2.button("Close", use_container_width=True, key="quiz_close_btn"):
                        st.session_state.pop("active_quiz", None)
                        tutor_session["active_practice_question"] = None
                        st.rerun()

            if get_last_ai_error():
                st.warning(get_last_ai_error())

            # Scrollable AI Mentor chat panel (clean card look matching mockup)
            chat_box = st.container(height=218)
            with chat_box:
                if not messages:
                    st.caption("Ask AI Mentor below or switch modes above.")
                for msg in messages:
                    role = msg["role"]
                    role_hdr = "You" if role == "student" else "AI Mentor"
                    hdr_cls = "cm-chat-hdr-user" if role == "student" else "cm-chat-hdr-ai"
                    st.markdown(f"<div class='{hdr_cls}'>{role_hdr}</div>", unsafe_allow_html=True)
                    st.markdown(msg["message"])

            # Mode quick-action row pinned directly above input
            if canonical_mode == "problem_solving":
                h1, h2, h3, h4 = st.columns(4, gap="small")
                if h1.button("Hint 1", use_container_width=True, help="Conceptual direction", key="m_h1"):
                    st.session_state["hints_used_current"] = max(st.session_state.get("hints_used_current", 0), 1)
                    if 1 not in tutor_session["hints_given"]:
                        tutor_session["hints_given"].append(1)
                    hint_text = generate_hint(
                        tutor_q_with_sol, 1, student_code=code, issues=issues, error_message=last_err,
                        language=selected_lang, skill_level=skill_level, conversation_history=messages,
                        session_state=tutor_session, has_attempted=has_attempted or tutor_session["attempts_count"] > 0,
                        student_id=student_id,
                    )
                    _append_message(student_id, selected_bank_id, legacy_qid, "student", "Can I have Hint 1?", hint_level=1)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", hint_text, hint_level=1)
                    st.rerun()
                if h2.button("Hint 2", use_container_width=True, help="Algorithm / logical approach", key="m_h2"):
                    st.session_state["hints_used_current"] = max(st.session_state.get("hints_used_current", 0), 2)
                    if 2 not in tutor_session["hints_given"]:
                        tutor_session["hints_given"].append(2)
                    hint_text = generate_hint(
                        tutor_q_with_sol, 2, student_code=code, issues=issues, error_message=last_err,
                        language=selected_lang, skill_level=skill_level, conversation_history=messages,
                        session_state=tutor_session, has_attempted=has_attempted or tutor_session["attempts_count"] > 0,
                        student_id=student_id,
                    )
                    _append_message(student_id, selected_bank_id, legacy_qid, "student", "Can I have Hint 2?", hint_level=2)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", hint_text, hint_level=2)
                    st.rerun()
                if h3.button("Hint 3", use_container_width=True, help="Implementation guidance", key="m_h3"):
                    st.session_state["hints_used_current"] = max(st.session_state.get("hints_used_current", 0), 3)
                    if 3 not in tutor_session["hints_given"]:
                        tutor_session["hints_given"].append(3)
                    hint_text = generate_hint(
                        tutor_q_with_sol, 3, student_code=code, issues=issues, error_message=last_err,
                        language=selected_lang, skill_level=skill_level, conversation_history=messages,
                        session_state=tutor_session, has_attempted=has_attempted or tutor_session["attempts_count"] > 0,
                        student_id=student_id,
                    )
                    _append_message(student_id, selected_bank_id, legacy_qid, "student", "Can I have Hint 3?", hint_level=3)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", hint_text, hint_level=3)
                    st.rerun()
                if h4.button("Sol", use_container_width=True, help="Full solution (after attempting)", key="m_h4"):
                    attempted_now = has_attempted or tutor_session["attempts_count"] > 0
                    sol_text = generate_hint(
                        tutor_q_with_sol, 4, student_code=code, issues=issues, error_message=last_err,
                        language=selected_lang, skill_level=skill_level, conversation_history=messages,
                        session_state=tutor_session, has_attempted=attempted_now, allow_full_solution=attempted_now,
                        student_id=student_id,
                    )
                    if attempted_now and 4 not in tutor_session["hints_given"]:
                        tutor_session["hints_given"].append(4)
                    _append_message(student_id, selected_bank_id, legacy_qid, "student", "Show full solution with explanation.", hint_level=4 if attempted_now else 0)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", sol_text, hint_level=4 if attempted_now else 0)
                    st.rerun()
            elif canonical_mode == "code_review":
                r1, r2, r3 = st.columns(3, gap="small")
                if r1.button("Evaluate", icon=":material/fact_check:", use_container_width=True, key="m_ev"):
                    eval_res = evaluate_attempt(
                        question, code, language=selected_lang, test_result=suite_res,
                        skill_level=skill_level, conversation_history=messages, session_state=tutor_session,
                    )
                    _append_message(student_id, selected_bank_id, legacy_qid, "student", "Please review and evaluate my code.", hint_level=0)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", eval_res["feedback_markdown"], hint_level=0)
                    st.rerun()
                if r2.button("Fix", icon=":material/healing:", use_container_width=True, key="m_fix"):
                    patch = suggest_inline_fix(code, language=selected_lang, error_message=last_err)
                    if patch:
                        st.session_state["pending_inline_fix"] = patch
                        st.session_state["pending_inline_fix_qid"] = selected_bank_id
                    else:
                        _append_message(student_id, selected_bank_id, legacy_qid, "tutor", "No single-line syntax fix detected. Try **Evaluate** or **Error**!", hint_level=0)
                    st.rerun()
                if r3.button("Error", icon=":material/bolt:", use_container_width=True, key="m_err"):
                    exp = explain_error(last_err or "No active runtime error.", student_code=code, question=question, language=selected_lang)
                    _append_message(student_id, selected_bank_id, legacy_qid, "student", "Explain my latest error.", hint_level=0)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", exp, hint_level=0)
                    st.rerun()
            elif canonical_mode == "practice":
                p1, p2 = st.columns(2, gap="small")
                if p1.button("New Check", icon=":material/quiz:", use_container_width=True, key="m_newq"):
                    quiz = generate_quick_quiz(public_prob["topic"], language=selected_lang, skill_level=skill_level)
                    st.session_state["active_quiz"] = quiz
                    st.session_state["active_quiz_qid"] = selected_bank_id
                    tutor_session["active_practice_question"] = quiz
                    st.rerun()
                if p2.button("Clear", icon=":material/delete:", use_container_width=True, key="m_pclr"):
                    _clear_messages(student_id, selected_bank_id, legacy_qid)
                    tutor_session["hints_given"] = []
                    tutor_session["active_practice_question"] = None
                    st.rerun()
            else:
                a1, a2, a3 = st.columns(3, gap="small")
                if a1.button("Steps", icon=":material/format_list_numbered:", use_container_width=True, key="m_steps"):
                    wt = generate_walkthrough(question, student_code=code, issues=issues, language=selected_lang)
                    _append_message(student_id, selected_bank_id, legacy_qid, "student", "Walk me through the steps.", hint_level=0)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", wt, hint_level=0)
                    st.rerun()
                if a2.button("Explain", icon=":material/auto_awesome:", use_container_width=True, key="m_exp"):
                    exp = explain_student_code(code, question=question, language=selected_lang)
                    _append_message(student_id, selected_bank_id, legacy_qid, "student", "Explain what my code does.", hint_level=0)
                    _append_message(student_id, selected_bank_id, legacy_qid, "tutor", exp, hint_level=0)
                    st.rerun()
                if a3.button("Clear", icon=":material/delete:", use_container_width=True, key="m_clr"):
                    _clear_messages(student_id, selected_bank_id, legacy_qid)
                    tutor_session["hints_given"] = []
                    st.rerun()

            with st.form("tutor_chat_form", clear_on_submit=True):
                tc_in, tc_btn = st.columns([2.6, 1.25], gap="small")
                user_prompt = tc_in.text_input("Ask AI Mentor...", placeholder="Ask AI Mentor...", label_visibility="collapsed")
                send_btn = tc_btn.form_submit_button("Send", type="primary", use_container_width=True)

            if send_btn and user_prompt.strip():
                _append_message(student_id, selected_bank_id, legacy_qid, "student", user_prompt.strip(), hint_level=0)
                reply = respond_to_student(
                    user_prompt.strip(),
                    question=question,
                    student_code=code,
                    has_attempted=has_attempted or tutor_session["attempts_count"] > 0,
                    conversation_history=messages,
                    error_message=last_err,
                    language=selected_lang,
                    teaching_mode=canonical_mode,
                    skill_level=skill_level,
                    session_state=tutor_session,
                    student_id=student_id,
                )
                _append_message(student_id, selected_bank_id, legacy_qid, "tutor", reply, hint_level=0)
                try:
                    extract_memories_from_interaction(
                        student_id=student_id,
                        conversation_text=f"Student: {user_prompt.strip()}\nTutor: {reply}",
                        student_code=code,
                        topic=public_prob["topic"],
                        error_message=last_err,
                        question_id=selected_bank_id,
                    )
                except Exception:
                    pass
                st.rerun()

    # ==================== OUTPUT / TEST RESULTS / AST (clean strip below the 3-column IDE) ====================
    if run_res is not None:
        if run_res.success:
            st.success("Program finished without errors.")
            st.code(run_res.stdout if run_res.stdout else "(no output)", language="text")
        else:
            line_info = f" (Line {run_res.error_line})" if run_res.error_line else ""
            st.error(f"{run_res.error_type or 'Error'}{line_info}")
            st.code(run_res.stderr, language="text")

    if suite_res is not None:
        if suite_res.passed:
            st.success(f"All {suite_res.passed_cases}/{suite_res.total_cases} test cases passed!")
            seq_ids = st.session_state.get("practice_sequence_ids")
            cur_id = legacy_qid if (seq_ids and legacy_qid in seq_ids) else selected_bank_id
            next_id = get_next_question_id(cur_id, seq_ids or option_keys)
            if next_id is not None:
                if st.button("Next Question →", type="primary", key="next_question_btn"):
                    if isinstance(next_id, int):
                        st.session_state["selected_question_id"] = next_id
                        st.session_state.pop("active_bank_problem_id", None)
                    else:
                        st.session_state["active_bank_problem_id"] = next_id
                    st.rerun()
            else:
                if st.button("Back to Challenges", type="primary", key="back_to_practice_btn"):
                    st.session_state["nav_page"] = "Challenges"
                    st.rerun()
        else:
            st.warning(f"Passed {suite_res.passed_cases}/{suite_res.total_cases} test cases.")
        for tc in suite_res.results:
            icon = "✅" if tc.passed else "❌"
            with st.expander(f"{icon} Test Case {tc.index}", expanded=not tc.passed):
                st.caption("Input")
                st.code(tc.input_data or "(none)", language="text")
                c_exp, c_act = st.columns(2)
                with c_exp:
                    st.caption("Expected")
                    st.code(tc.expected_output, language="text")
                with c_act:
                    st.caption("Your Output")
                    st.code(tc.error if tc.error else (tc.actual_output or "(no output)"), language="text")

    if selected_lang == "Python" and issues:
        with st.expander(f"Static Code Analysis ({len(issues)} issue{'s' if len(issues) != 1 else ''})", expanded=False):
            for issue in issues:
                sev_class = "error" if issue["severity"] == "error" else ""
                st.markdown(
                    f"""
                    <div class="cm-issue-card {sev_class}">
                        <strong>{issue['title']}</strong> · <em>Line {issue['line']}</em><br/>
                        <small>{issue['explanation']}</small><br/>
                        <small><strong>Hint:</strong> {issue['hint']}</small>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
