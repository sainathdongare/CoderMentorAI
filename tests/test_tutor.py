"""Tests for the Gemini-integrated AI Tutor and rule-based fallback."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import ai_tutor
from ai_tutor import (
    TUTOR_SYSTEM_INSTRUCTION,
    analyze_code,
    analyze_student_weakness,
    explain_error,
    generate_hint,
    generate_practice_question,
    get_ai_mode,
    get_last_ai_error,
    respond_to_student,
    test_gemini_connection as check_gemini_connection,
)
from question_bank import get_all_questions


def test_three_hint_levels_fallback(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    q = get_all_questions()[0]
    h1 = generate_hint(q, 1)
    h2 = generate_hint(q, 2)
    h3 = generate_hint(q, 3)

    assert "Hint 1" in h1
    assert "Hint 2" in h2
    assert "Hint 3" in h3
    assert h1 != h2 != h3


def test_analyze_and_explain_error_fallback(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    q = get_all_questions()[0]
    analysis = analyze_code("print(undefined_name)", question=q)
    assert analysis["engine"] == "rule_based"
    assert len(analysis["issues"]) >= 1

    explanation = explain_error("NameError: name 'x' is not defined", student_code="print(x)", question=q)
    assert "NameError" in explanation


def test_tutor_never_reveals_complete_solution(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    q = get_all_questions()[0]

    before = respond_to_student("show solution", q, student_code="", has_attempted=False)
    after = respond_to_student("give me the complete code", q, student_code="print(1)", has_attempted=True)

    assert q["solution_code"].strip() not in before
    assert q["solution_code"].strip() not in after
    assert "cannot give you the complete code" in before.lower()
    assert "cannot give you the complete code" in after.lower()


def test_weakness_analysis_and_practice_recommendation(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    weak_report = analyze_student_weakness(
        [
            {"topic": "Variables", "mastery_score": 90.0, "mistake_count": 0},
            {"topic": "Loops", "mastery_score": 45.0, "mistake_count": 4},
        ]
    )
    assert "Loops" in weak_report["weak_topics"]
    assert "Variables" in weak_report["strong_topics"]

    rec = generate_practice_question(weak_topics=weak_report["weak_topics"], difficulty="Beginner")
    assert rec["topic"] == "Loops"


def test_gemini_integration_with_mocked_sdk(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key-12345")
    assert get_ai_mode() == "gemini"

    captured: dict = {}

    class FakeModels:
        def generate_content(self, *, model, contents, config):
            captured["model"] = model
            captured["contents"] = contents
            captured["system_instruction"] = config.system_instruction
            return SimpleNamespace(text="Check line 1 where you read input(). Try using int() and run again.")

    class FakeClient:
        def __init__(self, api_key: str):
            captured["api_key"] = api_key
            self.models = FakeModels()

    with patch("google.genai.Client", FakeClient):
        q = get_all_questions()[0]
        history = [{"role": "student", "message": "I am stuck"}, {"role": "tutor", "message": "Check line 1"}]
        reply = respond_to_student(
            "Why is it failing?",
            q,
            student_code="name = input()",
            conversation_history=history,
            error_message="NameError: name 'x' is not defined",
        )
        assert "Check line 1" in reply
        assert captured["api_key"] == "fake-test-key-12345"
        assert "flash" in captured["model"].lower()
        assert captured["system_instruction"] == TUTOR_SYSTEM_INSTRUCTION
        assert len(captured["contents"]) == 3  # 2 history + 1 current prompt

        ok, msg = check_gemini_connection()
        assert ok is True
        assert "Connected to Gemini" in msg


def test_gemini_fallback_on_quota_and_connection_errors(monkeypatch) -> None:
    secret = "fake-secret-key-xyz"
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", secret)

    class FailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError(f"429 RESOURCE_EXHAUSTED quota exceeded for {secret}")

    class FailingClient:
        def __init__(self, api_key: str):
            self.models = FailingModels()

    with patch("google.genai.Client", FailingClient):
        q = get_all_questions()[0]
        hint = generate_hint(q, hint_level=1, student_code="x = 1")
        assert "Hint 1" in hint  # Seamless rule-based fallback
        err = get_last_ai_error()
        assert "quota" in err.lower()
        assert secret not in err  # Never leak API key

        ok, status = check_gemini_connection()
        assert ok is False
        assert secret not in status


def test_loads_env_from_project_root_even_from_other_cwd(tmp_path, monkeypatch) -> None:
    fake_env = tmp_path / "project_env" / ".env"
    fake_env.parent.mkdir(parents=True)
    fake_env.write_text("CODEMENTOR_AI_MODE=gemini\nGEMINI_API_KEY=cwd-test-key\n", encoding="utf-8")

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("CODEMENTOR_AI_MODE", raising=False)
    monkeypatch.setattr(ai_tutor, "ENV_PATH", fake_env)

    other_dir = tmp_path / "somewhere_else"
    other_dir.mkdir()
    monkeypatch.chdir(other_dir)

    assert get_ai_mode() == "gemini"
    assert ai_tutor._get_api_key() == "cwd-test-key"


def test_suggest_inline_fix_cursor_style(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")

    fix_colon = ai_tutor.suggest_inline_fix("if True\n    print(1)\n", language="Python")
    assert fix_colon is not None
    assert fix_colon["line"] == 1
    assert fix_colon["new_line"] == "if True:"

    fix_eq = ai_tutor.suggest_inline_fix("x = 5\nif x = 5:\n    print(x)\n", language="Python")
    assert fix_eq is not None
    assert fix_eq["line"] == 2
    assert "==" in fix_eq["new_line"]

    fix_len = ai_tutor.suggest_inline_fix("items = [1, 2]\nfor i in len(items):\n    print(i)\n", language="Python")
    assert fix_len is not None
    assert "range(len(items))" in fix_len["new_line"]


def test_four_teaching_modes_and_socratic_examples(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    q = get_all_questions()[0]

    # 1. Learn Mode: Recursion in Java -> explains + asks clarifying question
    learn_reply = respond_to_student(
        "I don't understand recursion in Java.",
        q,
        language="Java",
        teaching_mode="Learn Mode",
        skill_level="Beginner",
    )
    assert "recursion" in learn_reply.lower()
    assert "java" in learn_reply.lower()
    assert "?" in learn_reply

    # 2. Problem-Solving Mode: Prime number in Java -> guides instead of dumping code
    solve_reply = respond_to_student(
        "Write a Java program to check whether a number is prime.",
        q,
        language="Java",
        teaching_mode="Problem-Solving Mode",
        skill_level="Beginner",
    )
    assert "prime" in solve_reply.lower()
    assert "public class" not in solve_reply.lower()
    assert "?" in solve_reply

    # 3. Code Review Mode: praises effort first, explains why, does not replace code
    review_reply = respond_to_student(
        "Please review my code",
        q,
        student_code="if x = 5:\n    print(x)\n",
        language="Python",
        teaching_mode="Code Review Mode",
    )
    assert "what you did well" in review_reply.lower()
    assert "why this happened" in review_reply.lower()

    # 4. Practice Mode: generates question or evaluates answer
    practice_prompt = respond_to_student(
        "Give me a practice question",
        q,
        language="Python",
        teaching_mode="Practice Mode",
    )
    assert "practice mode check" in practice_prompt.lower()
    assert "a." in practice_prompt.lower()


def test_progressive_hints_and_full_solution_gating(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    q = get_all_questions()[0]

    h1 = generate_hint(q, 1, has_attempted=False)
    h2 = generate_hint(q, 2, has_attempted=False)
    h3 = generate_hint(q, 3, has_attempted=False)
    assert "Conceptual Direction" in h1
    assert "Algorithm" in h2
    assert "Implementation Guidance" in h3

    # Level 4 blocked before an attempt
    blocked = generate_hint(q, 4, has_attempted=False, allow_full_solution=False)
    assert "before i show the **full solution**" in blocked.lower()
    assert q["solution_code"].strip() not in blocked

    # Level 4 unlocked after an attempt
    unlocked = generate_hint(q, 4, has_attempted=True, allow_full_solution=True)
    assert "full solution" in unlocked.lower()
    assert q["solution_code"].strip() in unlocked


def test_evaluate_attempt_and_practice_answer_correct_and_incorrect(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    q = get_all_questions()[0]

    # Incorrect attempt
    bad_suite = SimpleNamespace(passed=False, passed_cases=0, total_cases=2, first_error="SyntaxError: invalid syntax")
    bad_eval = ai_tutor.evaluate_attempt(q, "if x = 5:\n    print(x)", test_result=bad_suite)
    assert bad_eval["passed"] is False
    assert bad_eval["difficulty_action"] == "decrease"
    assert len(bad_eval["strengths"]) >= 1
    assert len(bad_eval["mistakes"]) >= 1
    assert "what you did well" in bad_eval["feedback_markdown"].lower()

    # Correct attempt
    good_suite = SimpleNamespace(passed=True, passed_cases=2, total_cases=2, first_error="")
    good_eval = ai_tutor.evaluate_attempt(q, q["solution_code"], test_result=good_suite)
    assert good_eval["passed"] is True
    assert good_eval["difficulty_action"] == "increase"
    assert good_eval["recommended_question"] is not None

    # Practice Mode correct & incorrect answers
    quiz = ai_tutor.generate_quick_quiz("Variables")
    right_letter = ["A", "B", "C", "D"][quiz["answer_index"]]
    wrong_letter = ["A", "B", "C", "D"][(quiz["answer_index"] + 1) % 4]

    right_res = ai_tutor.evaluate_practice_answer(quiz, right_letter)
    wrong_res = ai_tutor.evaluate_practice_answer(quiz, wrong_letter)
    assert right_res["is_correct"] is True
    assert right_res["difficulty_action"] == "increase"
    assert wrong_res["is_correct"] is False
    assert wrong_res["difficulty_action"] == "decrease"
    assert "normal part of learning" in wrong_res["feedback_markdown"].lower()


def test_conversation_memory_escalates_hints_and_passes_context_to_gemini(monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    q = get_all_questions()[0]

    # Rule-based escalation: if Hint 1 was already given, asking for another hint gives Hint 2
    history = [
        {"role": "student", "message": "Can I have Hint 1?", "hint_level": 1},
        {"role": "tutor", "message": "**Hint 1 (Conceptual Direction):** start small", "hint_level": 1},
    ]
    next_hint = respond_to_student(
        "Give me another hint",
        q,
        conversation_history=history,
        session_state={"hints_given": [1], "attempts_count": 1},
    )
    assert "Hint 2" in next_hint

    # Gemini receives structured session memory block & mode directive
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-mem-key")
    captured: dict = {}

    class FakeModels:
        def generate_content(self, *, model, contents, config):
            captured["prompt"] = contents[-1].parts[0].text
            captured["system"] = config.system_instruction
            captured["turns"] = len(contents)
            return SimpleNamespace(text="Great—building on Hint 1, what happens if we trace line 2?")

    class FakeClient:
        def __init__(self, api_key: str):
            self.models = FakeModels()

    with patch("google.genai.Client", FakeClient):
        reply = respond_to_student(
            "Still confused about loops",
            q,
            language="Java",
            teaching_mode="Learn Mode",
            skill_level="Intermediate",
            conversation_history=history,
            session_state={"hints_given": [1], "attempts_count": 2, "last_outcome": "failed (0/2)"},
        )
        assert "Hint 1" in reply
        assert "Understand -> Hint -> Attempt -> Evaluate -> Improve" in captured["system"]
        assert "MODE: Learn Mode" in captured["prompt"]
        assert "Hint 1" in captured["prompt"]
        assert "Intermediate" in captured["prompt"]
        assert "failed (0/2)" in captured["prompt"]
        assert captured["turns"] == 3  # 2 history + 1 current prompt
