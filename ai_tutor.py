"""Adaptive AI Tutor engine for CodeMentor AI.

Uses the official Google Gen AI Python SDK (`google-genai`) with a free-tier
Gemini Flash model when `GEMINI_API_KEY` is configured in `.env`, and
automatically falls back to the local rule-based + AST engine on missing keys,
quota limits, or network errors.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from code_analyzer import analyze_python_code
from question_bank import QUESTIONS

PROJECT_ROOT = Path(__file__).resolve().parent
ENV_PATH = PROJECT_ROOT / ".env"
load_dotenv(dotenv_path=ENV_PATH, override=False)

TUTOR_SYSTEM_INSTRUCTION = (
    "You are CodeMentor AI, a patient, encouraging personal programming teacher.\n"
    "Your goal is to teach students HOW TO THINK and solve problems independently—NOT to act as a code generator.\n"
    "Always follow this teaching cycle:\n"
    "Understand -> Hint -> Attempt -> Evaluate -> Improve\n\n"
    "Core teaching rules:\n"
    "1. UNDERSTAND: Identify the core programming concept, respect the student's selected language and skill level, and ask a clarifying question when helpful.\n"
    "2. HINT: Never give complete code or final answers immediately. Give one progressive hint at a time:\n"
    "   - Hint 1: Conceptual direction only.\n"
    "   - Hint 2: Algorithm or logical approach.\n"
    "   - Hint 3: More specific implementation guidance (still no full solution code).\n"
    "   - Full Solution: Complete code with explanation ONLY when explicitly requested after the student has attempted the problem.\n"
    "3. ATTEMPT: Encourage students to write their own code or explain their approach. Never make them feel discouraged for mistakes.\n"
    "4. EVALUATE: When evaluating code or an answer, highlight what the student did RIGHT first, identify the mistake, explain WHY it happened, and guide them to fix it themselves instead of replacing their code.\n"
    "5. IMPROVE: Recommend concepts to revise and an appropriate next practice problem (adjusting difficulty based on performance).\n"
    "6. CONVERSATION MEMORY: Use the session history and memory context carefully. Remember the topic, hints already given, and previous attempts. Avoid repeating explanations unnecessarily; build on previous turns.\n"
    "Keep responses clear, warm, concise, and beginner-friendly (simple English)."
)

TEACHING_MODES: dict[str, dict[str, str]] = {
    "learn": {
        "label": "Learn Mode",
        "directive": (
            "MODE: Learn Mode. Explain the programming concept step by step using a small relatable example "
            "in the student's selected language. End with ONE short clarifying/check-in question before moving on "
            "so you can adapt your next explanation to their answer. Do not dump a complete problem solution."
        ),
    },
    "problem_solving": {
        "label": "Problem-Solving Mode",
        "directive": (
            "MODE: Problem-Solving Mode. Follow Understand -> Hint -> Attempt -> Evaluate -> Improve. "
            "Do NOT reveal the complete code immediately. Start with a conceptual hint or guiding question, "
            "remember which hints were already given, and escalate one level at a time toward the solution."
        ),
    },
    "code_review": {
        "label": "Code Review Mode",
        "directive": (
            "MODE: Code Review Mode. Analyze the student's actual code carefully. "
            "First praise what they did correctly. Then point out logical or syntax mistakes and explain WHY each mistake occurs. "
            "Do NOT simply replace their code with the corrected version—guide them to fix it themselves."
        ),
    },
    "practice": {
        "label": "Practice Mode",
        "directive": (
            "MODE: Practice Mode. Give small practice questions or evaluate the student's submitted answer warmly. "
            "Never discourage them for wrong answers. Explain why an answer is right or wrong, identify concepts to revise, "
            "and recommend whether to increase, maintain, or decrease difficulty next."
        ),
    },
}

_MODE_ALIASES: dict[str, str] = {
    "learn": "learn",
    "learn mode": "learn",
    "ask": "learn",
    "problem_solving": "problem_solving",
    "problem-solving": "problem_solving",
    "problem-solving mode": "problem_solving",
    "problem solving": "problem_solving",
    "problem solving mode": "problem_solving",
    "solve": "problem_solving",
    "hint": "problem_solving",
    "code_review": "code_review",
    "code review": "code_review",
    "code review mode": "code_review",
    "review": "code_review",
    "debug": "code_review",
    "practice": "practice",
    "practice mode": "practice",
    "quiz": "practice",
}


def normalize_teaching_mode(mode: str | None) -> str:
    """Normalize UI or caller mode strings into one of the four canonical teaching modes."""
    if not mode:
        return "problem_solving"
    return _MODE_ALIASES.get(str(mode).strip().lower(), "problem_solving")


def get_mode_instruction(mode: str | None) -> str:
    """Return the prompt directive for the given teaching mode."""
    canonical = normalize_teaching_mode(mode)
    return TEACHING_MODES[canonical]["directive"]

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

CONCEPT_EXPLANATIONS: dict[str, str] = {
    "Variables": (
        "**Variables** are named containers for storing data in memory. "
        "Create one with `name = value` (single `=`)."
    ),
    "Data types": (
        "**Data types** define what kind of value a variable holds: `int` (whole numbers), "
        "`float` (decimals), `str` (text), and `bool` (`True`/`False`). "
        "Remember `input()` always returns a `str`, so convert with `int()` or `float()` when doing math."
    ),
    "Operators": (
        "**Operators** perform math and comparisons: `//` is integer division, `%` is remainder, "
        "`**` is power, `==` checks equality, and `and`/`or`/`not` combine conditions."
    ),
    "If-else": (
        "**If-else** statements let your program make decisions. "
        "Remember to end `if`, `elif`, and `else` lines with `:` and indent the body by 4 spaces."
    ),
    "Loops": (
        "**Loops** repeat actions. `for i in range(start, stop):` runs up to `stop - 1`. "
        "`while` loops repeat while a condition is `True`—make sure the condition eventually becomes `False`!"
    ),
    "Strings": (
        "**Strings** are sequences of characters. They are immutable, and support slicing (`s[::-1]`), "
        "`.lower()`, `.strip()`, `.split()`, and `' '.join(words)`."
    ),
    "Lists": (
        "**Lists** store ordered, changeable collections (`[1, 2, 3]`). "
        "Methods like `.append(x)` and `.sort()` modify the list in place and return `None`."
    ),
    "Tuples": (
        "**Tuples** are ordered, unchangeable collections (`(x, y)`). "
        "They support unpacking (`a, b = point`) and `.count()`."
    ),
    "Dictionaries": (
        "**Dictionaries** store `key: value` pairs (`{'Alice': 90}`). "
        "Use `d.get(key, default)` to look up keys safely without a `KeyError`."
    ),
    "Functions": (
        "**Functions** package reusable logic with `def name(params):`. "
        "Use `return value` to send a result back to the caller (not just `print`)."
    ),
}

ERROR_EXPLANATIONS: dict[str, str] = {
    "SyntaxError": "Python could not understand your code. Check for missing colons `:`, quotes, or parentheses `()`.",
    "IndentationError": "Your spacing at the start of a line is inconsistent. Use 4 spaces per block level.",
    "NameError": "You used a variable or function name before defining it (or there is a typo in the name).",
    "TypeError": "You combined incompatible types (for example, adding a `str` and an `int` without `int()`).",
    "ValueError": "A function received the right type but an invalid value (for example, `int('abc')`).",
    "IndexError": "You tried to access a list/string index that is out of range. Remember indices start at `0`.",
    "KeyError": "That key does not exist in the dictionary. Try `my_dict.get(key, default)`.",
    "ZeroDivisionError": "You attempted to divide by `0`, which is mathematically undefined.",
    "TimeoutError": "Your program ran too long—usually caused by an infinite `while` loop or waiting for extra `input()`.",
}

_LAST_AI_ERROR: str = ""


def _ensure_env_loaded() -> None:
    """Ensure project-root .env is loaded regardless of current working directory."""
    if ENV_PATH.exists() and not os.environ.get("GEMINI_API_KEY"):
        load_dotenv(dotenv_path=ENV_PATH, override=False)


def _get_api_key() -> str:
    _ensure_env_loaded()
    return os.environ.get("GEMINI_API_KEY", "").strip()


def _get_model_name() -> str:
    _ensure_env_loaded()
    return os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL


def get_ai_mode() -> str:
    """Return the active AI mode ('gemini' or 'rule_based')."""
    _ensure_env_loaded()
    mode = os.environ.get("CODEMENTOR_AI_MODE", "gemini").strip().lower()
    if mode == "rule_based":
        return "rule_based"
    if _get_api_key():
        return "gemini"
    return "rule_based"


def get_last_ai_error() -> str:
    """Return the sanitized reason for the most recent Gemini fallback, if any."""
    return _LAST_AI_ERROR


def _sanitize_error(exc: Exception) -> str:
    """Convert SDK/network exceptions into safe, user-friendly status messages without leaking keys."""
    msg = str(exc)
    key = _get_api_key()
    if key:
        msg = msg.replace(key, "[REDACTED]")
    lower = msg.lower()
    if "429" in lower or "quota" in lower or "resource_exhausted" in lower:
        return "Gemini free-tier quota limit reached. Using local rule-based tutor."
    if "401" in lower or "403" in lower or "api key" in lower or "invalid" in lower:
        return "Gemini API key is invalid or unauthorized. Using local rule-based tutor."
    if "connect" in lower or "timeout" in lower or "dns" in lower or "network" in lower:
        return "Unable to reach Gemini API (network/connection error). Using local rule-based tutor."
    return "Gemini API temporarily unavailable. Using local rule-based tutor."


def _call_gemini(
    prompt: str,
    *,
    history: list[dict[str, Any]] | None = None,
    system_instruction: str = TUTOR_SYSTEM_INSTRUCTION,
) -> str | None:
    """Call Google Gen AI SDK safely; return response text or None on any failure."""
    global _LAST_AI_ERROR
    if get_ai_mode() != "gemini":
        return None

    api_key = _get_api_key()
    if not api_key:
        return None

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        _LAST_AI_ERROR = "google-genai SDK not installed. Using local rule-based tutor."
        return None

    try:
        client = genai.Client(api_key=api_key)
        contents: list[types.Content] = []
        if history:
            for item in history[-14:]:
                role = "user" if item.get("role") == "student" else "model"
                text = str(item.get("message", "")).strip()
                if text:
                    contents.append(
                        types.Content(role=role, parts=[types.Part.from_text(text=text)])
                    )
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=prompt)]))

        response = client.models.generate_content(
            model=_get_model_name(),
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=0.4,
                max_output_tokens=600,
            ),
        )
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            _LAST_AI_ERROR = "Empty response from Gemini API. Using local rule-based tutor."
            return None
        _LAST_AI_ERROR = ""
        return text
    except Exception as exc:
        _LAST_AI_ERROR = _sanitize_error(exc)
        return None


def test_gemini_connection() -> tuple[bool, str]:
    """Verify Gemini API connectivity using the configured free-tier Flash model."""
    if not _get_api_key():
        return False, "GEMINI_API_KEY is not set in .env."
    reply = _call_gemini(
        "Say 'Ready to help you learn Python!' in one short sentence.",
        system_instruction="Respond in one short friendly sentence.",
    )
    if reply:
        return True, f"Connected to Gemini ({_get_model_name()})."
    return False, _LAST_AI_ERROR or "Could not connect to Gemini API."


def _extract_hints_from_history(history: list[dict[str, Any]] | None) -> list[int]:
    """Infer hint levels already provided during the current conversation."""
    seen: list[int] = []
    if not history:
        return seen
    for item in history:
        lvl = int(item.get("hint_level") or 0)
        if 1 <= lvl <= 4 and lvl not in seen:
            seen.append(lvl)
        else:
            msg = str(item.get("message", ""))
            for n in (1, 2, 3):
                if f"Hint {n}" in msg and item.get("role") == "tutor" and n not in seen:
                    seen.append(n)
    return sorted(seen)


def _infer_discussed_concepts(
    question: dict[str, Any] | None,
    history: list[dict[str, Any]] | None = None,
    student_message: str = "",
) -> list[str]:
    """Identify programming concepts discussed across the session."""
    found: list[str] = []
    if question and question.get("topic"):
        found.append(str(question["topic"]))
    corpus = student_message.lower()
    if history:
        corpus += " " + " ".join(str(m.get("message", "")).lower() for m in history[-10:])
    extra_keywords = [
        ("recursion", "Recursion"),
        ("prime", "Prime Numbers / Loops & Conditionals"),
        ("stack", "Stack"),
        ("binary search", "Binary Search"),
        ("dynamic programming", "Dynamic Programming"),
        ("kadane", "Maximum Subarray / Kadane's Algorithm"),
    ]
    for kw, label in extra_keywords:
        if kw in corpus and label not in found:
            found.append(label)
    for topic in CONCEPT_EXPLANATIONS:
        if (topic.lower() in corpus or topic.rstrip("s").lower() in corpus) and topic not in found:
            found.append(topic)
    return found


def _build_session_memory_context(
    *,
    teaching_mode: str = "problem_solving",
    skill_level: str = "Beginner",
    question: dict[str, Any] | None = None,
    conversation_history: list[dict[str, Any]] | None = None,
    session_state: dict[str, Any] | None = None,
    has_attempted: bool = False,
    student_message: str = "",
) -> str:
    """Summarize session memory so the tutor builds on prior turns without repeating itself."""
    state = session_state or {}
    hints_given = sorted(
        set(int(h) for h in state.get("hints_given", []))
        | set(_extract_hints_from_history(conversation_history))
    )
    concepts = list(state.get("concepts_discussed", []))
    for c in _infer_discussed_concepts(question, conversation_history, student_message):
        if c not in concepts:
            concepts.append(c)
    attempts_count = int(state.get("attempts_count", 1 if has_attempted else 0))
    last_outcome = str(state.get("last_outcome", "")).strip()
    prior_mistakes = list(state.get("prior_mistakes", []))

    lines = [
        get_mode_instruction(teaching_mode),
        f"Student Skill Level: {skill_level}",
        f"Session Concepts Discussed: {', '.join(concepts) if concepts else 'General Programming'}",
        f"Hints Already Provided: {', '.join(f'Hint {h}' for h in hints_given) if hints_given else 'None yet'}",
        f"Previous Attempts in Session: {attempts_count} (has_attempted={has_attempted or attempts_count > 0})",
    ]
    if last_outcome:
        lines.append(f"Last Attempt Outcome: {last_outcome}")
    if prior_mistakes:
        lines.append(f"Recurring Mistakes to Coach Gently: {'; '.join(prior_mistakes[-3:])}")
    if hints_given or (conversation_history and len(conversation_history) >= 2):
        lines.append(
            "Memory Rule: Do NOT repeat hints or explanations already given in history. "
            "Build directly on the student's latest message and previous progress."
        )
    return "\n".join(lines)


def _get_persistent_memory_block(
    student_id: int | None,
    *,
    topic: str = "",
    query_text: str = "",
    token_budget: int = 250,
    db_path: Path | str | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Retrieve token-budgeted persistent memories for the tutor_agent safely."""
    if student_id is None:
        return "", []
    try:
        from memory_service import retrieve_relevant_memories

        res = retrieve_relevant_memories(
            int(student_id),
            topic=topic,
            query_text=query_text,
            token_budget=token_budget,
            agent_name="tutor_agent",
            db_path=db_path,
        )
        return res.get("formatted_context", ""), res.get("memories", [])
    except Exception:
        return "", []


def _format_question_context(
    question: dict[str, Any] | None,
    student_code: str = "",
    error_message: str = "",
    issues: list[dict[str, Any]] | None = None,
    language: str = "Python",
    skill_level: str = "Beginner",
    teaching_mode: str = "problem_solving",
    conversation_history: list[dict[str, Any]] | None = None,
    session_state: dict[str, Any] | None = None,
    has_attempted: bool = False,
    student_message: str = "",
    student_id: int | None = None,
    memory_token_budget: int = 250,
    db_path: Path | str | None = None,
) -> str:
    fence = {"Python": "python", "JavaScript": "javascript", "Java": "java", "C": "c", "C++": "cpp"}.get(language, "text")
    parts: list[str] = [
        f"Programming Language: {language}",
        _build_session_memory_context(
            teaching_mode=teaching_mode,
            skill_level=skill_level,
            question=question,
            conversation_history=conversation_history,
            session_state=session_state,
            has_attempted=has_attempted,
            student_message=student_message,
        ),
    ]
    topic = str((question or {}).get("topic", ""))
    q_desc = f"{(question or {}).get('title', '')} {(question or {}).get('description', '')}".strip()
    mem_block, _ = _get_persistent_memory_block(
        student_id,
        topic=topic,
        query_text=f"{q_desc}\n{student_message}\n{student_code}\n{error_message}",
        token_budget=memory_token_budget,
        db_path=db_path,
    )
    if mem_block:
        parts.append(mem_block)
    if question:
        parts.append(
            f"Current Open Workspace Exercise (reference only when relevant to the student's message or code): "
            f"{question.get('title', '')} (Topic: {question.get('topic', '')}, "
            f"Difficulty: {question.get('difficulty', '')})\n"
            f"Description: {question.get('description', '')}\n"
            f"Sample Input:\n{question.get('sample_input', '')}\n"
            f"Expected Output:\n{question.get('expected_output', '')}"
        )
    parts.append(f"Student Code ({language}):\n```{fence}\n{student_code or '// (empty)'}\n```")
    if error_message:
        parts.append(f"Execution/Compiler Error:\n{error_message}")
    if issues:
        issue_lines = [f"- Line {i['line']}: {i['title']} ({i['explanation']})" for i in issues[:3]]
        parts.append("Static AST Issues:\n" + "\n".join(issue_lines))
    return "\n\n".join(parts)


def analyze_code(
    code: str,
    question: dict[str, Any] | None = None,
    error_message: str = "",
    language: str = "Python",
) -> dict[str, Any]:
    """Analyze student code using AST (for Python) and (when available) Gemini guidance."""
    issues = analyze_python_code(code) if language == "Python" else []
    topic_tip = ""
    if question and question.get("topic") in CONCEPT_EXPLANATIONS:
        topic_tip = CONCEPT_EXPLANATIONS[question["topic"]]

    engine_used = "rule_based"
    if not code or not code.strip():
        summary = "Your editor is empty. Start by reading the problem description and sample input/output, then try writing a few lines."
    else:
        if get_ai_mode() == "gemini":
            ctx = _format_question_context(question, code, error_message, issues, language=language)
            prompt = (
                f"{ctx}\n\n"
                f"Review the student's {language} code. If there is a mistake, point to the exact line or area to check "
                "and give only one small hint without giving the complete code. Ask the student to try again."
            )
            gemini_reply = _call_gemini(prompt)
            if gemini_reply:
                engine_used = "gemini"
                summary = gemini_reply
            else:
                summary = _rule_based_analyze_summary(issues, language=language)
        else:
            summary = _rule_based_analyze_summary(issues, language=language)

    return {
        "engine": engine_used,
        "summary": summary,
        "issues": issues,
        "topic_tip": topic_tip,
    }


def _rule_based_analyze_summary(issues: list[dict[str, Any]], language: str = "Python") -> str:
    if issues:
        return (
            f"I found {len(issues)} potential issue(s) in your code. "
            "Check the highlighted line numbers below and try fixing them one by one."
        )
    if language != "Python":
        return f"Your {language} code is ready to test—click **Run Code** to compile/execute against the sample input!"
    return "No static syntax or common beginner mistakes were detected. Try running your code on the sample input!"


def generate_hint(
    question: dict[str, Any],
    hint_level: int = 1,
    student_code: str = "",
    issues: list[dict[str, Any]] | None = None,
    error_message: str = "",
    language: str = "Python",
    skill_level: str = "Beginner",
    conversation_history: list[dict[str, Any]] | None = None,
    session_state: dict[str, Any] | None = None,
    has_attempted: bool = False,
    allow_full_solution: bool = False,
    student_id: int | None = None,
    memory_token_budget: int = 250,
    db_path: Path | str | None = None,
) -> str:
    """Generate one progressive hint:
    - Level 1: Conceptual direction
    - Level 2: Algorithm or logical approach
    - Level 3: More specific implementation guidance (still no full solution)
    - Level 4: Full Solution with explanation (only after an attempt or explicit unlock)
    """
    level = max(1, min(4, int(hint_level)))

    # Gate Level 4 (Full Solution) unless the student attempted or explicitly unlocked it
    if level == 4 and not (has_attempted or allow_full_solution):
        hints_given = _extract_hints_from_history(conversation_history)
        next_lvl = next((n for n in (1, 2, 3) if n not in hints_given), 3)
        starter_hint = generate_hint(
            question,
            hint_level=next_lvl,
            student_code=student_code,
            issues=issues,
            error_message=error_message,
            language=language,
            skill_level=skill_level,
            conversation_history=conversation_history,
            session_state=session_state,
            has_attempted=has_attempted,
            allow_full_solution=False,
            student_id=student_id,
            memory_token_budget=memory_token_budget,
            db_path=db_path,
        )
        return (
            "Before I show the **Full Solution**, try making at least one attempt in the editor—"
            "even a small try helps build real problem-solving skill!\n\n"
            f"{starter_hint}"
        )

    if get_ai_mode() == "gemini":
        level_desc = {
            1: "Give Hint 1 (Conceptual Direction): share only the core idea and ask one guiding question. No code.",
            2: f"Give Hint 2 (Algorithm / Logical Approach): outline the logical steps needed in {language}. No full code.",
            3: f"Give Hint 3 (Implementation Guidance): give specific {language} implementation clues (data structures, loop/condition structure, edge cases) without writing the complete solution.",
            4: f"Give the Full Solution in {language}: provide complete, well-commented code followed by a clear step-by-step explanation, and suggest one concept to revise or a next challenge.",
        }[level]
        ctx = _format_question_context(
            question,
            student_code,
            error_message,
            issues,
            language=language,
            skill_level=skill_level,
            teaching_mode="problem_solving",
            conversation_history=conversation_history,
            session_state=session_state,
            has_attempted=has_attempted,
            student_id=student_id,
            memory_token_budget=memory_token_budget,
            db_path=db_path,
        )
        prompt = (
            f"{ctx}\n\n"
            f"The student requested Level {level}. {level_desc}\n"
            + (
                "Do NOT reveal the complete final code. End by encouraging the student to try and share their code or reasoning."
                if level < 4
                else "Include a brief explanation of WHY this approach works and encourage the student to rewrite it themselves."
            )
        )
        gemini_reply = _call_gemini(prompt, history=conversation_history)
        if gemini_reply:
            if level == 4:
                return f"**Full Solution ({language}):**\n{gemini_reply}"
            return f"**Hint {level}:**\n{gemini_reply}"

    q_desc = f"{question.get('title', '')} {question.get('description', '')}".strip()
    _, mems = _get_persistent_memory_block(
        student_id,
        topic=str(question.get("topic", "")),
        query_text=f"{q_desc}\n{student_code}\n{error_message}",
        token_budget=memory_token_budget,
        db_path=db_path,
    )
    return _rule_based_hint(question, level, issues, language=language, memories=mems)


def _rule_based_hint(
    question: dict[str, Any],
    level: int,
    issues: list[dict[str, Any]] | None = None,
    language: str = "Python",
    memories: list[dict[str, Any]] | None = None,
) -> str:
    hints = question.get("hints") or []
    topic = question.get("topic", "Programming")

    if level == 4:
        sol_code = str(question.get("solution_code", "")).strip()
        fence = "python" if language == "Python" else language.lower()
        steps = "\n".join(f"- {h}" for h in hints) if hints else "- Break input, processing, and output into clear steps."
        note = (
            ""
            if language == "Python"
            else f"\n\n*(Reference solution shown in Python; try translating these exact logical steps into **{language}** yourself!)*\n"
        )
        return (
            f"**Full Solution & Explanation ({question.get('title', 'Challenge')}):**{note}\n"
            f"```{fence if language == 'Python' else 'python'}\n{sol_code}\n```\n\n"
            f"**Why this works:**\n{steps}\n\n"
            "Try re-writing it in your own words without copying, then run the tests!"
        )

    issue_note = ""
    if issues:
        first = issues[0]
        issue_note = (
            f"\n\n**Where to look (Line {first['line']}):** "
            f"{first['title']} — {first['hint']}"
        )

    if level <= len(hints):
        core_hint = hints[level - 1]
    else:
        core_hint = CONCEPT_EXPLANATIONS.get(topic, "Break the problem into input, processing, and output steps.")

    if level == 1:
        prefix = "**Hint 1 (Conceptual Direction):**"
        prompt_tail = "What do you think the very first step should be? Try writing your idea or a couple of lines!"
    elif level == 2:
        concept = CONCEPT_EXPLANATIONS.get(topic, "")
        prefix = "**Hint 2 (Algorithm / Logical Approach):**"
        if concept and concept not in core_hint:
            core_hint = f"{core_hint}\n\n{concept}"
        prompt_tail = "Now try turning this logical approach into code in your editor!"
    else:
        prefix = "**Hint 3 (Implementation Guidance):**"
        prompt_tail = "Please try implementing this and click **Run** to test your attempt!"

    memory_note = ""
    if memories and level < 4:
        relevant_weakness = next(
            (
                m
                for m in memories
                if m.get("memory_type") in ("weakness", "mistake_pattern")
                and int(m.get("keyword_overlap", 0)) > 0
            ),
            None,
        )
        if relevant_weakness is not None:
            memory_note = (
                f"\n\n**Personalized Reminder ({relevant_weakness['topic']}):** "
                f"{relevant_weakness['summary']}"
            )

    return f"{prefix}\n{core_hint}{issue_note}{memory_note}\n\n{prompt_tail}"


def explain_error(
    error_message: str,
    student_code: str = "",
    question: dict[str, Any] | None = None,
    language: str = "Python",
) -> str:
    """Explain a runtime or compiler error in simple language without giving away the answer."""
    if not error_message or not error_message.strip():
        return "There is no error message to explain right now."

    issues = analyze_python_code(student_code) if (student_code and language == "Python") else []

    if get_ai_mode() == "gemini":
        ctx = _format_question_context(question, student_code, error_message, issues, language=language)
        prompt = (
            f"{ctx}\n\n"
            f"Explain this {language} error in simple Indian English. Tell the student which line to look at and give "
            "one small hint to fix it. Do not provide the complete code. Ask the student to try again."
        )
        gemini_reply = _call_gemini(prompt)
        if gemini_reply:
            return gemini_reply

    return _rule_based_explain_error(error_message, issues)


def _rule_based_explain_error(error_message: str, issues: list[dict[str, Any]]) -> str:
    matched_title = None
    matched_desc = None
    for err_name, desc in ERROR_EXPLANATIONS.items():
        if err_name in error_message:
            matched_title = err_name
            matched_desc = desc
            break

    issue_section = ""
    if issues:
        first = issues[0]
        issue_section = (
            f"\n\n**Where to look — Line {first['line']} ({first['title']}):**\n"
            f"- {first['explanation']}\n"
            f"- **Hint:** {first['hint']}"
        )

    if matched_title:
        return (
            f"**What happened ({matched_title}):** {matched_desc}"
            f"{issue_section}\n\n"
            "Try fixing that line and click **Run Code** again!"
        )

    return (
        "**Error Explanation:** Python stopped because something unexpected happened during execution.\n"
        f"```\n{error_message.strip()}\n```"
        f"{issue_section}\n\nPlease try again!"
    )


def generate_practice_question(
    topic: str | None = None,
    difficulty: str = "Beginner",
    weak_topics: list[str] | None = None,
) -> dict[str, Any]:
    """Generate or select a practice question tailored to weak topics."""
    target_topic = topic or (weak_topics[0] if weak_topics else None)

    if get_ai_mode() == "gemini" and target_topic:
        prompt = (
            f"Create one beginner-friendly original Python coding practice question.\n"
            f"Topic: {target_topic}\nDifficulty: {difficulty}\n"
            "Return ONLY valid JSON with keys: "
            "title, description, sample_input, expected_output, topic, difficulty, starter_code, "
            "hints (list of 3 short progressive hints), test_cases (list of 2 dicts with input and expected_output)."
        )
        raw = _call_gemini(
            prompt,
            system_instruction="You are a Python curriculum author. Output strictly valid JSON only, no markdown fences.",
        )
        if raw:
            cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            try:
                data = json.loads(cleaned)
                if all(k in data for k in ("title", "description", "sample_input", "expected_output")):
                    data.setdefault("topic", target_topic)
                    data.setdefault("difficulty", difficulty)
                    data.setdefault("starter_code", "# Write your solution here\n")
                    data.setdefault("hints", ["Start by reading the input.", "Process step by step.", "Print the result."])
                    data.setdefault(
                        "test_cases",
                        [{"input": str(data["sample_input"]), "expected_output": str(data["expected_output"])}],
                    )
                    return data
            except (json.JSONDecodeError, TypeError, ValueError):
                pass

    return _rule_based_practice_question(topic=topic, difficulty=difficulty, weak_topics=weak_topics)


def _rule_based_practice_question(
    topic: str | None = None,
    difficulty: str = "Beginner",
    weak_topics: list[str] | None = None,
) -> dict[str, Any]:
    candidates = QUESTIONS
    if topic:
        topic_matches = [q for q in candidates if q["topic"].lower() == topic.lower()]
        if topic_matches:
            candidates = topic_matches
    elif weak_topics:
        weak_set = {t.lower() for t in weak_topics}
        weak_matches = [q for q in candidates if q["topic"].lower() in weak_set]
        if weak_matches:
            candidates = weak_matches

    diff_matches = [q for q in candidates if q["difficulty"].lower() == difficulty.lower()]
    if diff_matches:
        return diff_matches[0]
    return candidates[0]


def analyze_student_weakness(topic_performance: list[dict[str, Any]]) -> dict[str, Any]:
    """Analyze topic performance records and identify strengths, weaknesses, and next steps."""
    if not topic_performance:
        return {
            "weak_topics": [],
            "strong_topics": [],
            "summary": "Complete a few practice questions so I can analyze your strengths and weaknesses.",
            "recommendations": [
                "Start with a Beginner question in Variables or Operators to build momentum."
            ],
        }

    weak = [t for t in topic_performance if float(t.get("mastery_score", 0)) < 70.0]
    strong = [t for t in topic_performance if float(t.get("mastery_score", 0)) >= 75.0]

    weak_names = [t["topic"] for t in weak]
    strong_names = [t["topic"] for t in strong]

    recommendations: list[str] = []
    for t in weak[:3]:
        recommendations.append(
            f"Practice **{t['topic']}** (current mastery: {t['mastery_score']:.0f}%). "
            f"Focus on reducing mistakes ({t['mistake_count']} so far) and solving with minimal hints."
        )
    if not recommendations:
        recommendations.append("Great balance across topics! Try Intermediate or Advanced challenges next.")

    if weak_names:
        summary = (
            f"Your strongest area is **{strong_names[0]}** " if strong_names else ""
        ) + f"Focus next on **{', '.join(weak_names[:2])}** to boost your overall mastery."
    else:
        summary = "You are performing well across all attempted topics! Keep challenging yourself."

    if get_ai_mode() == "gemini":
        perf_text = "\n".join(
            f"- {t['topic']}: mastery {t.get('mastery_score', 0):.0f}%, "
            f"solved {t.get('solved_count', 0)}/{t.get('attempted_count', 0)}, mistakes {t.get('mistake_count', 0)}"
            for t in topic_performance
        )
        ai_summary = _call_gemini(
            f"Student topic performance:\n{perf_text}\n\n"
            "Write a short 2-sentence encouraging summary in simple Indian English telling the student "
            "which topic to practice next."
        )
        if ai_summary:
            summary = ai_summary

    return {
        "weak_topics": weak_names,
        "strong_topics": strong_names,
        "summary": summary,
        "recommendations": recommendations,
    }


def _detect_concept_check_response(msg: str, language: str) -> str | None:
    """Provide Socratic Understand-stage explanations for common concept & 'write program' prompts."""
    lower = msg.lower()
    if "recursion" in lower:
        call_word = "method" if language == "Java" else "function"
        return (
            f"Let's understand **recursion in {language}** step by step. "
            f"Recursion happens when a {call_word} calls itself to solve a smaller version of the same problem "
            "(stopping when it reaches a simple **base case**).\n\n"
            f"Before we continue, do you know what happens when a {language} {call_word} calls another {call_word}?"
        )
    if "prime" in lower and any(w in lower for w in ("write", "program", "code", "check", "how", "solve")):
        return (
            f"Let's solve the **prime number** problem together in **{language}**! "
            "A prime number has exactly two factors: `1` and itself.\n\n"
            "First question: If a number is divisible by any number other than `1` and itself, can it be prime?"
        )
    if "binary search" in lower:
        return (
            "Let's build **Binary Search** step by step. Because the list is sorted, checking the middle element "
            "lets us throw away half the remaining elements on every step.\n\n"
            "Quick question: If the target is **smaller** than the middle element, which half should we keep searching—left or right?"
        )
    if any(p in lower for p in ("write a ", "write me a ", "create a program", "program to ")) and "solution" not in lower:
        return (
            f"I'd love to guide you through building this in **{language}** instead of handing you the full code right away!\n\n"
            "**Understand step:** Let's break it into three parts:\n"
            "1. What input do we need to read?\n"
            "2. What is the key rule or condition to check?\n"
            "3. What output should we print?\n\n"
            "Tell me your idea for Step 1 and Step 2, and I'll guide you from there!"
        )
    return None


def respond_to_student(
    student_message: str,
    question: dict[str, Any],
    student_code: str = "",
    has_attempted: bool = False,
    conversation_history: list[dict[str, Any]] | None = None,
    error_message: str = "",
    language: str = "Python",
    teaching_mode: str = "problem_solving",
    skill_level: str = "Beginner",
    session_state: dict[str, Any] | None = None,
    allow_full_solution: bool = False,
    student_id: int | None = None,
    memory_token_budget: int = 250,
    db_path: Path | str | None = None,
) -> str:
    """Handle interactive teaching chat following Understand -> Hint -> Attempt -> Evaluate -> Improve."""
    msg = (student_message or "").strip()
    lower = msg.lower()
    mode = normalize_teaching_mode(teaching_mode)
    topic = question.get("topic", "Programming")
    issues = analyze_python_code(student_code) if language == "Python" else []

    hints_given = set(_extract_hints_from_history(conversation_history))
    if session_state:
        hints_given |= {int(h) for h in session_state.get("hints_given", [])}

    # Solution guard: only unlock Full Solution when explicitly allowed after an attempt
    solution_phrases = (
        "show solution",
        "give solution",
        "full solution",
        "reveal answer",
        "show answer",
        "give me the code",
        "complete code",
        "final answer",
    )
    wants_solution = any(p in lower for p in solution_phrases) or lower in {"solution", "answer"}
    if wants_solution:
        if allow_full_solution and has_attempted:
            return generate_hint(
                question,
                hint_level=4,
                student_code=student_code,
                issues=issues,
                error_message=error_message,
                language=language,
                skill_level=skill_level,
                conversation_history=conversation_history,
                session_state=session_state,
                has_attempted=has_attempted,
                allow_full_solution=True,
            )
        next_hint_level = next((n for n in (1, 2, 3) if n not in hints_given), 2 if has_attempted else 1)
        hint = generate_hint(
            question,
            hint_level=next_hint_level,
            student_code=student_code,
            issues=issues,
            error_message=error_message,
            language=language,
            skill_level=skill_level,
            conversation_history=conversation_history,
            session_state=session_state,
            has_attempted=has_attempted,
            allow_full_solution=False,
            student_id=student_id,
            memory_token_budget=memory_token_budget,
            db_path=db_path,
        )
        return (
            "I cannot give you the complete code or final answer, because solving it yourself will make you stronger! "
            f"Here is the next progressive hint to help you move forward:\n\n{hint}"
        )

    if get_ai_mode() == "gemini":
        ctx = _format_question_context(
            question,
            student_code,
            error_message,
            issues,
            language=language,
            skill_level=skill_level,
            teaching_mode=mode,
            conversation_history=conversation_history,
            session_state=session_state,
            has_attempted=has_attempted,
            student_message=msg,
            student_id=student_id,
            memory_token_budget=memory_token_budget,
            db_path=db_path,
        )
        prompt = (
            f"{ctx}\n\n"
            f"Student's latest message: {msg}\n\n"
            "Respond as a patient, encouraging personal programming teacher following "
            "Understand -> Hint -> Attempt -> Evaluate -> Improve. "
            "If the student asks about a different concept or problem than the open workspace exercise "
            "(for example, asking about recursion or prime numbers), prioritize teaching the exact topic/problem "
            "the student asked about instead of redirecting them back to the open exercise. "
            "Never give the complete code right away; ask a guiding question or give the next small step. "
            "Build on the conversation history without repeating explanations already given."
        )
        gemini_reply = _call_gemini(prompt, history=conversation_history)
        if gemini_reply:
            return gemini_reply

    # Rule-based pedagogical fallback (mode- & memory-aware)
    if mode == "learn":
        socratic = _detect_concept_check_response(msg, language)
        if socratic:
            return socratic
        for known_topic, explanation in CONCEPT_EXPLANATIONS.items():
            if known_topic.lower() in lower or known_topic.rstrip("s").lower() in lower:
                return (
                    f"{explanation}\n\n"
                    f"**Check-in question:** Can you explain in one sentence how you would use **{known_topic}** "
                    f"in **{question.get('title', 'this problem')}** ({language})?"
                )
        if conversation_history and any(m.get("role") == "tutor" and "?" in str(m.get("message", "")) for m in conversation_history[-2:]):
            return (
                "Thanks for sharing your thinking! You're building the right mental model. "
                f"To connect that to **{topic}** in **{language}**, try writing a tiny 2–3 line test in your editor "
                "and run it—then tell me what happened!"
            )
        return (
            f"**Learn Mode ({topic} · {language}):** {CONCEPT_EXPLANATIONS.get(topic, 'Let us break this concept into simple pieces.')}\n\n"
            "Before we write any code, what part of this concept feels clearest to you—and what part feels confusing?"
        )

    if mode == "code_review":
        eval_res = evaluate_attempt(
            question,
            student_code,
            language=language,
            skill_level=skill_level,
            conversation_history=conversation_history,
            session_state=session_state,
        )
        return eval_res["feedback_markdown"]

    if mode == "practice":
        active_practice = (session_state or {}).get("active_practice_question")
        if active_practice:
            pr = evaluate_practice_answer(
                active_practice,
                msg,
                language=language,
                skill_level=skill_level,
                conversation_history=conversation_history,
            )
            return pr["feedback_markdown"]
        quiz = generate_quick_quiz(topic, language=language, skill_level=skill_level)
        opts = "\n".join(f"{chr(65 + i)}. {opt}" for i, opt in enumerate(quiz["options"]))
        return (
            f"**Practice Mode Check ({topic} · {skill_level}):**\n{quiz['question']}\n\n"
            f"{opts}\n\nReply with your choice (A, B, C, or D) and a quick reason why!"
        )

    # Default: Problem-Solving Mode
    socratic = _detect_concept_check_response(msg, language)
    if socratic:
        return socratic

    if any(k in lower for k in ("check", "wrong", "error", "bug", "fix", "stuck", "help", "why")):
        if issues:
            first = issues[0]
            return (
                "Good effort working through this! "
                f"Look at **Line {first['line']}** (**{first['title']}**):\n\n"
                f"- **Why it happened:** {first['explanation']}\n"
                f"- **Hint:** {first['hint']}\n\n"
                "Try fixing just that line yourself and run your code again!"
            )
        next_lvl = next((n for n in (1, 2, 3) if n not in hints_given), 3)
        if error_message:
            return explain_error(error_message, student_code=student_code, question=question, language=language)
        return (
            "No syntax issues were found in your code—nice job keeping it clean! "
            "Let's check your logic against the sample input/output. "
            f"Since we've already covered hints {sorted(hints_given) or ['none']}, here is your next step:\n\n"
            + _rule_based_hint(question, level=next_lvl, issues=issues, language=language)
        )

    if any(k in lower for k in ("hint", "clue", "next", "another", "how", "start")):
        next_lvl = next((n for n in (1, 2, 3) if n not in hints_given), 3)
        return _rule_based_hint(question, level=next_lvl, issues=issues, language=language)

    for known_topic, explanation in CONCEPT_EXPLANATIONS.items():
        if known_topic.lower() in lower or known_topic.rstrip("s").lower() in lower:
            return (
                f"{explanation}\n\n"
                f"**Your turn:** How could you apply **{known_topic}** as the next step in **{question['title']}**?"
            )

    if conversation_history and len(conversation_history) >= 2:
        already_hints = sorted(hints_given)
        hint_note = (
            f"Building on Hint(s) {', '.join(map(str, already_hints))} we already discussed, "
            if already_hints
            else "Building on our conversation, "
        )
        return (
            f"{hint_note}tell me what your code does on the sample input (`{question.get('sample_input', '').strip()}`) "
            f"or try the next small step toward printing `{question.get('expected_output', '').strip()}`!"
        )

    return (
        f"Let's solve **{question['title']}** ({topic}) together in **{language}**!\n\n"
        f"**Understand first:** {CONCEPT_EXPLANATIONS.get(topic, 'Break the problem into input, logic, and output.')}\n\n"
        f"**Guiding question:** What input does your program need to read first, and what should it output?"
    )


def evaluate_attempt(
    question: dict[str, Any],
    student_code: str,
    *,
    language: str = "Python",
    test_result: Any | None = None,
    student_explanation: str = "",
    skill_level: str = "Beginner",
    conversation_history: list[dict[str, Any]] | None = None,
    session_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate a student's code attempt (Evaluate + Improve stages) without replacing their code."""
    topic = question.get("topic", "Programming")
    issues = analyze_python_code(student_code) if language == "Python" else []
    non_empty_lines = [ln for ln in (student_code or "").splitlines() if ln.strip() and not ln.strip().startswith(("#", "//"))]

    passed = bool(getattr(test_result, "passed", False)) if test_result is not None else False
    passed_cases = int(getattr(test_result, "passed_cases", 0)) if test_result is not None else 0
    total_cases = int(getattr(test_result, "total_cases", 0)) if test_result is not None else 0
    first_error = str(getattr(test_result, "first_error", "") or "") if test_result is not None else ""

    strengths: list[str] = []
    if passed:
        strengths.append(f"All **{passed_cases}/{total_cases}** test cases passed—great logical accuracy!")
    elif passed_cases > 0:
        strengths.append(f"Your logic already passes **{passed_cases}/{total_cases}** test case(s).")
    if non_empty_lines:
        strengths.append(f"You made a real attempt with {len(non_empty_lines)} line(s) of {language} code.")
    if not issues and student_code.strip() and language == "Python":
        strengths.append("Your Python syntax is clean with no common static mistakes detected.")
    if not strengths:
        strengths.append("Starting is the hardest step—you're ready to write your first draft!")

    mistakes: list[str] = []
    why_list: list[str] = []
    concepts_to_revise: list[str] = []

    if first_error:
        mistakes.append(f"Runtime/compiler error: `{first_error.splitlines()[-1][:140]}`")
        for err_name, desc in ERROR_EXPLANATIONS.items():
            if err_name in first_error:
                why_list.append(desc)
                break
        else:
            why_list.append("The program encountered an unexpected state or syntax issue during execution.")
        concepts_to_revise.append(f"{language} syntax & error handling")
    if issues:
        for iss in issues[:2]:
            mistakes.append(f"Line {iss['line']}: {iss['title']}")
            why_list.append(iss["explanation"])
        if topic not in concepts_to_revise:
            concepts_to_revise.append(topic)
    if test_result is not None and not passed and not first_error:
        mistakes.append(f"Output mismatch on {total_cases - passed_cases}/{total_cases} test case(s).")
        why_list.append(
            "Your code ran without crashing, so check edge cases, exact spacing/casing, or loop/condition boundaries."
        )
        if topic not in concepts_to_revise:
            concepts_to_revise.append(topic)

    if passed:
        difficulty_action = "increase"
        next_step = f"Great mastery of **{topic}**! Try a slightly harder challenge or explain your solution's time complexity."
    elif passed_cases > 0 or (not first_error and non_empty_lines):
        difficulty_action = "maintain"
        next_step = "You're close! Trace your code on the failing test case line by line and adjust the logic yourself."
    else:
        difficulty_action = "decrease"
        next_step = f"No worries—mistakes are how we learn. Let's revise **{topic}** briefly and fix one small piece at a time."

    # Suggest a similar practice problem from the question bank
    next_q = _pick_next_question(question, difficulty_action)

    engine_used = "rule_based"
    feedback_md = ""
    if get_ai_mode() == "gemini" and student_code.strip():
        ctx = _format_question_context(
            question,
            student_code,
            first_error,
            issues,
            language=language,
            skill_level=skill_level,
            teaching_mode="code_review",
            conversation_history=conversation_history,
            session_state=session_state,
            has_attempted=True,
            student_message=student_explanation,
        )
        test_summary = (
            f"Test results: {passed_cases}/{total_cases} passed (passed={passed})."
            if test_result is not None
            else "No test suite run yet (code review only)."
        )
        prompt = (
            f"{ctx}\n\n{test_summary}\n"
            + (f"Student's explanation of their approach: {student_explanation}\n" if student_explanation else "")
            + "Evaluate this attempt warmly as a personal teacher:\n"
            "1. Start with **What you did well**.\n"
            "2. Explain **What to check & WHY** (do NOT replace their code with the full correct answer).\n"
            "3. Suggest **Next Step / Concept to revise**."
        )
        gemini_reply = _call_gemini(prompt, history=conversation_history)
        if gemini_reply:
            engine_used = "gemini"
            feedback_md = gemini_reply

    if not feedback_md:
        parts = ["**What you did well:**\n" + "\n".join(f"- {s}" for s in strengths)]
        if mistakes:
            parts.append("**Mistakes found:**\n" + "\n".join(f"- {m}" for m in mistakes))
        if why_list:
            parts.append("**Why this happened:**\n" + "\n".join(f"- {w}" for w in why_list))
        parts.append(f"**Next step:** {next_step}")
        if next_q:
            parts.append(
                f"**Recommended next practice ({difficulty_action} difficulty):** "
                f"**#{next_q['id']} · {next_q['title']}** ({next_q['topic']} · {next_q['difficulty']})"
            )
        feedback_md = "\n\n".join(parts)

    return {
        "engine": engine_used,
        "passed": passed,
        "strengths": strengths,
        "mistakes": mistakes,
        "why_it_happened": why_list,
        "concepts_to_revise": concepts_to_revise,
        "difficulty_action": difficulty_action,
        "next_step": next_step,
        "recommended_question": next_q,
        "feedback_markdown": feedback_md,
    }


def _pick_next_question(current_question: dict[str, Any] | None, difficulty_action: str) -> dict[str, Any] | None:
    """Pick a similar/adaptive practice question based on performance."""
    order = ["Beginner", "Intermediate", "Advanced"]
    cur_diff = (current_question or {}).get("difficulty", "Beginner")
    cur_topic = (current_question or {}).get("topic")
    cur_id = (current_question or {}).get("id")
    idx = order.index(cur_diff) if cur_diff in order else 0
    if difficulty_action == "increase":
        target_diff = order[min(len(order) - 1, idx + 1)]
    elif difficulty_action == "decrease":
        target_diff = order[max(0, idx - 1)]
    else:
        target_diff = cur_diff

    candidates = [q for q in QUESTIONS if q["id"] != cur_id]
    same_topic_diff = [q for q in candidates if q["topic"] == cur_topic and q["difficulty"] == target_diff]
    if same_topic_diff:
        return same_topic_diff[0]
    same_topic = [q for q in candidates if q["topic"] == cur_topic]
    if same_topic:
        return same_topic[0]
    same_diff = [q for q in candidates if q["difficulty"] == target_diff]
    return same_diff[0] if same_diff else (candidates[0] if candidates else None)


def recommend_improvement(
    topic_performance: list[dict[str, Any]],
    *,
    current_question: dict[str, Any] | None = None,
    last_passed: bool | None = None,
    skill_level: str = "Beginner",
    language: str = "Python",
) -> dict[str, Any]:
    """Recommend difficulty adjustment, revision concepts, and next practice problem."""
    if last_passed is True:
        difficulty_action = "increase"
    elif last_passed is False:
        difficulty_action = "decrease"
    else:
        difficulty_action = "maintain"

    order = ["Beginner", "Intermediate", "Advanced"]
    base_diff = (current_question or {}).get("difficulty", skill_level)
    idx = order.index(base_diff) if base_diff in order else 0
    if difficulty_action == "increase":
        target_diff = order[min(2, idx + 1)]
    elif difficulty_action == "decrease":
        target_diff = order[max(0, idx - 1)]
    else:
        target_diff = base_diff

    weak_topics = [
        t["topic"]
        for t in sorted(topic_performance, key=lambda r: float(r.get("mastery_score", 0)))
        if float(t.get("mastery_score", 0)) < 70.0
    ]
    next_q = _pick_next_question(current_question, difficulty_action)
    msg = (
        f"Recommended next step in **{language}**: aim for **{target_diff}** difficulty"
        + (f" and revise **{', '.join(weak_topics[:2])}**" if weak_topics else "")
        + " before jumping to harder concepts."
    )
    return {
        "difficulty_action": difficulty_action,
        "recommended_difficulty": target_diff,
        "concepts_to_revise": weak_topics,
        "recommended_question": next_q,
        "message": msg,
    }


def evaluate_practice_answer(
    practice_item: dict[str, Any],
    student_answer: str,
    *,
    language: str = "Python",
    skill_level: str = "Beginner",
    conversation_history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate a student's Practice Mode answer warmly with explanation and improvement advice."""
    options = practice_item.get("options") or []
    answer_idx = int(practice_item.get("answer_index", 0))
    correct_text = options[answer_idx] if 0 <= answer_idx < len(options) else ""
    explanation = str(practice_item.get("explanation", "Review the core concept carefully."))

    raw = (student_answer or "").strip()
    upper = raw.upper()
    chosen_idx: int | None = None
    for i, letter in enumerate(("A", "B", "C", "D")[: len(options)]):
        if upper == letter or upper.startswith(f"{letter}.") or upper.startswith(f"{letter})"):
            chosen_idx = i
            break
    if chosen_idx is None:
        for i, opt in enumerate(options):
            if opt.strip().lower() in raw.lower() or (raw and raw.lower() == opt.strip().lower()):
                chosen_idx = i
                break

    is_correct = chosen_idx == answer_idx
    if get_ai_mode() == "gemini" and raw:
        prompt = (
            f"MODE: Practice Mode ({language}, {skill_level}).\n"
            f"Question: {practice_item.get('question', '')}\n"
            f"Options: {options}\n"
            f"Correct option: {correct_text}\n"
            f"Student answered: {raw}\n"
            f"Evaluated as correct={is_correct}.\n\n"
            "Give warm, encouraging teacher feedback explaining WHY the answer is right or wrong. "
            "Never discourage the student. Suggest one quick revision tip or next step."
        )
        ai_fb = _call_gemini(prompt, history=conversation_history)
        if ai_fb:
            return {
                "is_correct": is_correct,
                "difficulty_action": "increase" if is_correct else "decrease",
                "feedback_markdown": ai_fb,
            }

    if is_correct:
        fb = (
            f"**Awesome job! That's correct (`{correct_text}`).**\n\n"
            f"**Why:** {explanation}\n\n"
            "You're ready to try a slightly harder question or apply this idea directly in the editor!"
        )
        diff_action = "increase"
    else:
        fb = (
            "Good try—mistakes are a normal part of learning!\n\n"
            f"The right answer is **`{correct_text}`**.\n"
            f"**Why:** {explanation}\n\n"
            "Take a moment to review that idea, then try another practice check when you're ready!"
        )
        diff_action = "decrease"
    return {
        "is_correct": is_correct,
        "difficulty_action": diff_action,
        "feedback_markdown": fb,
    }


TOPIC_QUIZ_BANK: dict[str, dict[str, Any]] = {
    "Variables": {
        "question": "Which statement correctly assigns the number 10 to a variable named `score`?",
        "options": ["score == 10", "score = 10", "10 = score", "var score := 10"],
        "answer_index": 1,
        "explanation": "In Python, a single `=` assigns a value to a variable name on the left (`score = 10`).",
    },
    "Data types": {
        "question": "What data type does `input()` ALWAYS return in Python?",
        "options": ["int", "float", "str", "bool"],
        "answer_index": 2,
        "explanation": "`input()` always returns a `str` (text). Wrap it with `int()` or `float()` before doing math.",
    },
    "Operators": {
        "question": "What is the result of `7 // 2` in Python?",
        "options": ["3.5", "3", "1", "4"],
        "answer_index": 1,
        "explanation": "`//` is floor (integer) division, so `7 // 2` evaluates to `3`.",
    },
    "If-else": {
        "question": "Which symbol is required at the end of an `if`, `elif`, or `else` header line?",
        "options": [";", ":", "->", "{}"],
        "answer_index": 1,
        "explanation": "Python conditional headers always end with a colon `:` before the indented block.",
    },
    "Loops": {
        "question": "How many numbers does `range(1, 5)` generate?",
        "options": ["5 (1, 2, 3, 4, 5)", "4 (1, 2, 3, 4)", "3 (2, 3, 4)", "4 (0, 1, 2, 3)"],
        "answer_index": 1,
        "explanation": "`range(start, stop)` starts at `start` (1) and stops right before `stop` (5), giving `1, 2, 3, 4`.",
    },
    "Strings": {
        "question": "Which expression reverses a string `s` in Python?",
        "options": ["s.reverse()", "s[::-1]", "reverse(s)", "s[-1:]"],
        "answer_index": 1,
        "explanation": "Slice notation `s[::-1]` steps backward by `-1` to return a reversed copy of the string.",
    },
    "Lists": {
        "question": "What does `nums = [3, 1, 2]; nums = nums.sort()` leave in `nums`?",
        "options": ["[1, 2, 3]", "[3, 2, 1]", "None", "Raises TypeError"],
        "answer_index": 2,
        "explanation": "`.sort()` modifies the list in place and returns `None`. Call `nums.sort()` without `=`.",
    },
    "Tuples": {
        "question": "Which property makes a Python `tuple` different from a `list`?",
        "options": ["Tuples cannot hold numbers", "Tuples are immutable (cannot be changed after creation)", "Tuples cannot be indexed", "Tuples have no length"],
        "answer_index": 1,
        "explanation": "Tuples are immutable—once created, you cannot append, remove, or reassign elements.",
    },
    "Dictionaries": {
        "question": "Which method safely looks up `key` in dict `d` and returns `0` if missing?",
        "options": ["d[key, 0]", "d.get(key, 0)", "d.find(key, 0)", "d.fetch(key)"],
        "answer_index": 1,
        "explanation": "`d.get(key, default)` returns the value for `key` if present, or `default` without raising `KeyError`.",
    },
    "Functions": {
        "question": "What does a Python function return if it has no `return` statement?",
        "options": ["0", "False", "None", "Empty string ''"],
        "answer_index": 2,
        "explanation": "Functions without an executed `return <value>` statement implicitly return `None`.",
    },
}


def generate_walkthrough(
    question: dict[str, Any],
    student_code: str = "",
    issues: list[dict[str, Any]] | None = None,
    language: str = "Python",
) -> str:
    """Break the problem into a step-by-step logical walkthrough without giving the code."""
    topic = question.get("topic", "Programming")
    if get_ai_mode() == "gemini":
        ctx = _format_question_context(question, student_code, issues=issues, language=language)
        prompt = (
            f"{ctx}\n\n"
            f"Create a short 3-step logical walkthrough (1. Read Input, 2. Process/Logic, 3. Output) for {language} "
            "in simple Indian English. Do NOT write solution code."
        )
        reply = _call_gemini(prompt)
        if reply:
            return f"**🧭 Step-by-Step Walkthrough:**\n{reply}"

    hints = question.get("hints") or []
    step1 = "Read the sample input from standard input (`stdin`) carefully."
    step2 = hints[0] if hints else CONCEPT_EXPLANATIONS.get(topic, "Process the data step by step.")
    step3 = f"Print the final result so it matches the expected output (`{question.get('expected_output', '').splitlines()[0] if question.get('expected_output') else 'format'}`)."
    return (
        f"**🧭 Step-by-Step Walkthrough for {question.get('title', 'this problem')} ({language}):**\n"
        f"1. **Input:** {step1}\n"
        f"2. **Logic ({topic}):** {step2}\n"
        f"3. **Output:** {step3}\n\n"
        "Try implementing Step 1 first and click **Run Code**!"
    )


def explain_student_code(
    code: str,
    question: dict[str, Any] | None = None,
    language: str = "Python",
) -> str:
    """Explain what the student's current code does in plain beginner-friendly language."""
    if not code or not code.strip():
        return "Your editor is empty—write a few lines of code first, then click **Explain My Code**!"

    issues = analyze_python_code(code) if language == "Python" else []
    if get_ai_mode() == "gemini":
        ctx = _format_question_context(question, code, issues=issues, language=language)
        prompt = (
            f"{ctx}\n\n"
            f"Explain in 3-5 short bullet points what the student's current {language} code actually does line by line, "
            "in simple Indian English. Do NOT write the full solution code."
        )
        reply = _call_gemini(prompt)
        if reply:
            return f"**📖 What Your Code Does ({language}):**\n{reply}"

    if language != "Python":
        lines = [ln.strip() for ln in code.splitlines() if ln.strip() and not ln.strip().startswith("//")][:5]
        summary = "\n".join(f"- `{ln}`" for ln in lines) or "- Empty snippet."
        return (
            f"**📖 {language} Code Overview:**\n{summary}\n\n"
            "Click **Run Code** to compile/execute and check the output against the sample test case!"
        )

    import ast

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return (
            f"**📖 Code Explanation:** Python stopped reading at **Line {exc.lineno or 1}** due to a syntax error (`{exc.msg}`). "
            "Fix that line first so I can trace the rest of your program."
        )

    steps: list[str] = []
    for node in tree.body:
        ln = getattr(node, "lineno", "?")
        if isinstance(node, ast.Assign):
            targets = ", ".join(ast.unparse(t) for t in node.targets)
            steps.append(f"- **Line {ln}:** Stores a value into `{targets}`.")
        elif isinstance(node, ast.AugAssign):
            steps.append(f"- **Line {ln}:** Updates `{ast.unparse(node.target)}` in place.")
        elif isinstance(node, ast.For):
            steps.append(f"- **Line {ln}:** Starts a `for` loop over `{ast.unparse(node.iter)}`.")
        elif isinstance(node, ast.While):
            steps.append(f"- **Line {ln}:** Starts a `while` loop that repeats while `{ast.unparse(node.test)}` is True.")
        elif isinstance(node, ast.If):
            steps.append(f"- **Line {ln}:** Checks condition `{ast.unparse(node.test)}`.")
        elif isinstance(node, ast.FunctionDef):
            steps.append(f"- **Line {ln}:** Defines function `{node.name}(...)`.")
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            fn = ast.unparse(node.value.func)
            steps.append(f"- **Line {ln}:** Calls `{fn}(...)`.")

    if not steps:
        steps.append("- Your code contains valid Python statements.")
    if issues:
        first = issues[0]
        steps.append(f"\n⚠️ **Heads-up (Line {first['line']}):** {first['title']} — {first['hint']}")
    return "**📖 What Your Code Does:**\n" + "\n".join(steps)


def generate_quick_quiz(
    topic: str = "Variables",
    language: str = "Python",
    skill_level: str = "Beginner",
) -> dict[str, Any]:
    """Return a 1-question multiple-choice concept check tailored to topic, language, and skill level."""
    if get_ai_mode() == "gemini":
        prompt = (
            f"Create 1 short {skill_level}-level {language} multiple-choice practice question on the topic '{topic}'.\n"
            "Return ONLY valid JSON with keys: question (str), options (list of 4 strings), "
            "answer_index (int 0-3), explanation (str)."
        )
        raw = _call_gemini(
            prompt,
            system_instruction=f"You are a {language} curriculum author. Output strictly valid JSON only, no markdown fences.",
        )
        if raw:
            cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            try:
                data = json.loads(cleaned)
                if (
                    isinstance(data.get("question"), str)
                    and isinstance(data.get("options"), list)
                    and len(data["options"]) == 4
                    and isinstance(data.get("answer_index"), int)
                    and 0 <= data["answer_index"] < 4
                ):
                    data.setdefault("explanation", "Great check!")
                    return data
            except (json.JSONDecodeError, TypeError, ValueError):
                pass

    return dict(TOPIC_QUIZ_BANK.get(topic, TOPIC_QUIZ_BANK["Variables"]))


def suggest_inline_fix(
    code: str,
    language: str = "Python",
    error_message: str = "",
) -> dict[str, Any] | None:
    """Propose a targeted single-line fix (Cursor-style inline diff) for common mistakes."""
    if not code or not code.strip():
        return None

    lines = code.splitlines()
    if language == "Python":
        issues = analyze_python_code(code)
        for issue in issues:
            ln = int(issue.get("line", 1))
            if not (1 <= ln <= len(lines)):
                continue
            orig = lines[ln - 1]
            title = issue.get("title", "")
            if "Missing Colon" in title and not orig.rstrip().endswith(":"):
                return {
                    "line": ln,
                    "old_line": orig,
                    "new_line": orig.rstrip() + ":",
                    "reason": "Add missing colon `:` at the end of the header line.",
                }
            if "Assignment (=) Used Instead of Comparison (==)" in title:
                import re

                fixed = re.sub(r"(?<![=!<>])=(?!=)", "==", orig, count=1)
                if fixed != orig:
                    return {
                        "line": ln,
                        "old_line": orig,
                        "new_line": fixed,
                        "reason": "Use `==` for comparison instead of `=` assignment.",
                    }
            if "Iterating Over 'len(...)'" in title:
                import re

                fixed = re.sub(r"\bin\s+len\(([^)]+)\)", r"in range(len(\1))", orig)
                if fixed != orig:
                    return {
                        "line": ln,
                        "old_line": orig,
                        "new_line": fixed,
                        "reason": "Wrap `len(...)` in `range(...)` to iterate over indices.",
                    }
            if "Assigning In-Place List Method" in title:
                import re

                fixed = re.sub(r"^(\s*)\w+\s*=\s*(.+\.\w+\(.*\))\s*$", r"\1\2", orig)
                if fixed != orig:
                    return {
                        "line": ln,
                        "old_line": orig,
                        "new_line": fixed,
                        "reason": "In-place list methods return `None`; call the method directly without assignment.",
                    }

    if get_ai_mode() == "gemini" and error_message:
        prompt = (
            f"Language: {language}\nCode:\n```\n{code}\n```\nError:\n{error_message}\n\n"
            "If there is a single-line syntax/typo bug, return ONLY valid JSON with keys: "
            "line (1-based int), old_line (exact line text), new_line (fixed single line), reason (short explanation). "
            "Do NOT rewrite the whole program."
        )
        raw = _call_gemini(
            prompt,
            system_instruction="Output strictly valid JSON for a single-line bug fix only, no markdown fences.",
        )
        if raw:
            cleaned = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            try:
                data = json.loads(cleaned)
                ln = int(data.get("line", 0))
                if 1 <= ln <= len(lines) and data.get("new_line") and data.get("old_line") == lines[ln - 1]:
                    return {
                        "line": ln,
                        "old_line": data["old_line"],
                        "new_line": str(data["new_line"]),
                        "reason": str(data.get("reason", "Suggested fix")),
                    }
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
    return None
