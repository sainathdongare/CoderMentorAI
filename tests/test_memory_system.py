"""Comprehensive Pytest suite for CodeMentor AI's persistent memory system (Feature 11).

All tests use temporary SQLite databases (`tmp_path`) and mocked model calls.
The real `codementor.db` is never touched.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_tutor import generate_hint, respond_to_student
from database import get_connection, init_db
from memory_service import (
    MemoryPermissionError,
    MemoryValidationError,
    delete_memory,
    edit_memory,
    export_memories_json,
    extract_memories_from_interaction,
    get_memory_audit_history,
    import_memories_json,
    list_memories,
    parse_and_validate_extraction_json,
    record_topic_outcome,
    retrieve_relevant_memories,
)
from question_bank import get_all_questions
from quiz_agent import AuthorizedQuizAgent, request_quiz_for_student


def _setup_db(tmp_path: Path, name: str = "mem_test.db") -> Path:
    db_file = tmp_path / name
    init_db(db_file)
    return db_file


# 1. Memory extraction and JSON validation
def test_memory_extraction_and_json_validation(tmp_path: Path) -> None:
    db = _setup_db(tmp_path)

    # Valid mocked model JSON (with markdown fences)
    def mock_model(_prompt: str) -> str:
        return """```json
        {"memories": [
            {
                "memory_key": "weakness:loops:range_stop",
                "memory_type": "weakness",
                "topic": "Loops",
                "summary": "Often forgets that range(n) stops at n - 1.",
                "confidence": 0.85
            }
        ]}
        ```"""

    res = extract_memories_from_interaction(
        student_id=1,
        conversation_text="Why did range(5) stop at 4?",
        topic="Loops",
        model_callable=mock_model,
        model_name="mock-gemini",
        db_path=db,
    )
    assert res["skipped"] is False
    assert res["model_source"] == "mock-gemini"
    assert len(res["created"]) == 1

    mems = list_memories(1, db_path=db)
    assert len(mems) == 1
    assert mems[0]["topic"] == "Loops"

    # Invalid JSON & invalid schema must raise MemoryValidationError
    with pytest.raises(MemoryValidationError):
        parse_and_validate_extraction_json("{not valid json")

    with pytest.raises(MemoryValidationError):
        parse_and_validate_extraction_json(
            json.dumps({"memories": [{"memory_type": "invalid_type", "topic": "Loops", "summary": "abc", "confidence": 2.5}]})
        )


# 2. Duplicate merging and contradiction handling
def test_duplicate_merging_and_contradiction_handling(tmp_path: Path) -> None:
    db = _setup_db(tmp_path)

    def mock_weakness(_prompt: str) -> str:
        return json.dumps({
            "memories": [{
                "memory_key": "weakness:lists:indexing",
                "memory_type": "weakness",
                "topic": "Lists",
                "summary": "Confuses 0-based indexing in lists.",
                "confidence": 0.70,
            }]
        })

    # First extraction creates
    r1 = extract_memories_from_interaction(
        student_id=1, conversation_text="chat 1", topic="Lists", model_callable=mock_weakness, db_path=db
    )
    assert len(r1["created"]) == 1

    # Second extraction with same key merges instead of duplicating
    r2 = extract_memories_from_interaction(
        student_id=1, conversation_text="chat 2", topic="Lists", model_callable=mock_weakness, db_path=db
    )
    assert len(r2["merged"]) == 1
    active = list_memories(1, topic="Lists", db_path=db)
    assert len(active) == 1
    assert active[0]["occurrence_count"] == 2
    assert active[0]["confidence"] > 0.70

    # Contradictory memory (strength in Lists) supersedes active weakness in Lists
    def mock_strength(_prompt: str) -> str:
        return json.dumps({
            "memories": [{
                "memory_key": "strength:lists:indexing",
                "memory_type": "strength",
                "topic": "Lists",
                "summary": "Accurately uses list indexing and slicing.",
                "confidence": 0.90,
            }]
        })

    r3 = extract_memories_from_interaction(
        student_id=1, conversation_text="chat 3", topic="Lists", model_callable=mock_strength, db_path=db
    )
    assert len(r3["superseded"]) == 1
    active_after = list_memories(1, topic="Lists", statuses=("active",), db_path=db)
    assert len(active_after) == 1
    assert active_after[0]["memory_type"] == "strength"

    superseded = list_memories(1, topic="Lists", statuses=("superseded",), db_path=db)
    assert len(superseded) == 1


# 3. Weakness resolution after repeated correct attempts
def test_weakness_resolution_after_repeated_correct_attempts(tmp_path: Path) -> None:
    db = _setup_db(tmp_path)
    extract_memories_from_interaction(
        student_id=1,
        conversation_text="Got an off-by-one IndexError in range()",
        topic="Loops",
        error_message="IndexError: list index out of range",
        db_path=db,
    )
    assert len(list_memories(1, topic="Loops", statuses=("active",), db_path=db)) == 1

    # 2 passes -> still active (streak=2)
    record_topic_outcome(student_id=1, topic="Loops", passed=True, resolution_threshold=3, db_path=db)
    record_topic_outcome(student_id=1, topic="Loops", passed=True, resolution_threshold=3, db_path=db)
    assert len(list_memories(1, topic="Loops", statuses=("active",), db_path=db)) == 1

    # A failure resets streak to 0
    record_topic_outcome(student_id=1, topic="Loops", passed=False, resolution_threshold=3, db_path=db)
    mems = list_memories(1, topic="Loops", statuses=("active",), db_path=db)
    assert mems[0]["correct_streak"] == 0

    # 3 consecutive passes resolve the weakness
    for _ in range(3):
        record_topic_outcome(student_id=1, topic="Loops", passed=True, resolution_threshold=3, db_path=db)

    assert len(list_memories(1, topic="Loops", statuses=("active",), db_path=db)) == 0
    resolved = list_memories(1, topic="Loops", statuses=("resolved",), db_path=db)
    assert len(resolved) == 1
    assert resolved[0]["correct_streak"] == 3


# 4. Relevant memory retrieval and token budget
def test_relevant_memory_retrieval_and_token_budget(tmp_path: Path) -> None:
    db = _setup_db(tmp_path)

    def mock_many(_prompt: str) -> str:
        return json.dumps({
            "memories": [
                {"memory_key": "weakness:loops:1", "memory_type": "weakness", "topic": "Loops", "summary": "Struggles with nested loop bounds in matrix problems.", "confidence": 0.9},
                {"memory_key": "weakness:dicts:1", "memory_type": "weakness", "topic": "Dictionaries", "summary": "Forgets .get() default values when counting.", "confidence": 0.8},
                {"memory_key": "strength:vars:1", "memory_type": "strength", "topic": "Variables", "summary": "Clean variable naming and assignment.", "confidence": 0.7},
                {"memory_key": "pref:concise", "memory_type": "preference", "topic": "Preferences", "summary": "Prefers concise hints with one guiding question.", "confidence": 0.85},
            ]
        })

    extract_memories_from_interaction(student_id=1, conversation_text="many", model_callable=mock_many, db_path=db)

    res = retrieve_relevant_memories(
        1,
        topic="Loops",
        query_text="nested loop bounds",
        token_budget=35,
        db_path=db,
    )
    assert res["tokens_used"] <= 35
    assert len(res["memories"]) >= 1
    # Loops weakness should rank #1 for Loops query
    assert res["memories"][0]["topic"] == "Loops"


# 5. Deletion, including change history and prevention of recreation from old chats
def test_deletion_history_and_tombstone_prevents_recreation(tmp_path: Path) -> None:
    db = _setup_db(tmp_path)
    old_chat = "Student: I keep getting TypeError with int(input())"

    def mock_mem(_prompt: str) -> str:
        return json.dumps({
            "memories": [{
                "memory_key": "weakness:datatypes:type_conversion",
                "memory_type": "weakness",
                "topic": "Data types",
                "summary": "Forgets to cast input() strings to int.",
                "confidence": 0.8,
            }]
        })

    extract_memories_from_interaction(
        student_id=1, conversation_text=old_chat, topic="Data types", model_callable=mock_mem, db_path=db
    )
    mems = list_memories(1, db_path=db)
    assert len(mems) == 1
    mem_id = mems[0]["id"]

    # Edit first, then delete
    edited = edit_memory(mem_id, 1, summary="Forgets int() around input() in math problems.", db_path=db)
    assert edited is not None
    assert delete_memory(mem_id, 1, reason="no longer relevant", db_path=db) is True
    assert list_memories(1, statuses=("active",), db_path=db) == []

    # Audit history contains created, edited, deleted
    history = get_memory_audit_history(1, memory_id=mem_id, db_path=db)
    actions = [h["action"] for h in history]
    assert "created" in actions
    assert "edited" in actions
    assert "deleted" in actions

    # Re-running extraction on the exact same old chat OR a new chat with the same key must NOT recreate it
    r_same = extract_memories_from_interaction(
        student_id=1, conversation_text=old_chat, topic="Data types", model_callable=mock_mem, db_path=db
    )
    assert r_same["skipped"] is True

    r_new_chat = extract_memories_from_interaction(
        student_id=1, conversation_text="Another old chat transcript", topic="Data types", model_callable=mock_mem, db_path=db
    )
    assert r_new_chat["created"] == []
    assert "weakness_datatypes_type_conversion" in r_new_chat["skipped_tombstones"]
    assert list_memories(1, statuses=("active",), db_path=db) == []


# 6. Permission denial and separation between students
def test_permission_denial_and_student_isolation(tmp_path: Path) -> None:
    db = _setup_db(tmp_path)
    with get_connection(db) as conn:
        cur = conn.execute(
            "INSERT INTO students (name, email, learning_level, theme, daily_goal, hint_preference, created_at, updated_at) "
            "VALUES ('Bob Student', 'bob@example.com', 'Beginner', 'dark', 3, 'Guided', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        )
        s2 = int(cur.lastrowid)

    extract_memories_from_interaction(
        student_id=1, conversation_text="Student 1 off-by-one in range()", topic="Loops", db_path=db
    )
    extract_memories_from_interaction(
        student_id=s2, conversation_text="Student 2 KeyError in dict", topic="Dictionaries", db_path=db
    )

    # Strict student separation
    s1_mems = list_memories(1, acting_student_id=1, db_path=db)
    s2_mems = list_memories(s2, acting_student_id=s2, db_path=db)
    assert all(m["student_id"] == 1 for m in s1_mems)
    assert all(m["student_id"] == s2 for m in s2_mems)
    assert s1_mems[0]["topic"] != s2_mems[0]["topic"]

    # Cross-student access denied
    with pytest.raises(MemoryPermissionError):
        list_memories(1, acting_student_id=s2, db_path=db)

    # Unauthorized agent denied
    with pytest.raises(MemoryPermissionError):
        list_memories(1, agent_name="unauthorized_analytics_bot", db_path=db)

    with pytest.raises(MemoryPermissionError):
        request_quiz_for_student(1, agent_name="rogue_agent", db_path=db)

    # Authorized quiz_agent can read & generate quiz, but CANNOT write or delete
    quiz = AuthorizedQuizAgent().generate_targeted_quiz(1, acting_student_id=1, db_path=db)
    assert quiz["topic"] == "Loops"
    with pytest.raises(MemoryPermissionError):
        extract_memories_from_interaction(
            student_id=1, conversation_text="quiz write attempt", agent_name="quiz_agent", db_path=db
        )
    with pytest.raises(MemoryPermissionError):
        delete_memory(s1_mems[0]["id"], 1, agent_name="quiz_agent", db_path=db)


# 7. Persistence after application restart (fresh DB connection / re-init)
def test_persistence_across_restart(tmp_path: Path) -> None:
    db = _setup_db(tmp_path, "restart.db")
    extract_memories_from_interaction(
        student_id=1,
        conversation_text="I prefer concise hints and struggle with recursion base case.",
        topic="Functions",
        db_path=db,
    )

    # Simulate app restart: re-run init_db and read from a new lookup
    init_db(db)
    persisted = list_memories(1, db_path=db)
    assert len(persisted) >= 1
    assert any("recursion" in m["summary"].lower() or "concise" in m["summary"].lower() for m in persisted)


# 8. JSON export and import
def test_json_export_and_import(tmp_path: Path) -> None:
    db1 = _setup_db(tmp_path, "export_src.db")
    db2 = _setup_db(tmp_path, "import_dst.db")

    extract_memories_from_interaction(
        student_id=1,
        conversation_text="Struggles with range() off-by-one",
        topic="Loops",
        db_path=db1,
    )
    exported = export_memories_json(1, db_path=db1)
    parsed = json.loads(exported)
    assert parsed["schema_version"] == "1.0"
    assert parsed["count"] == 1

    imp_res = import_memories_json(1, exported, db_path=db2)
    assert imp_res["imported"] == 1
    assert imp_res["created"] == 1

    dest_mems = list_memories(1, db_path=db2)
    assert len(dest_mems) == 1
    assert dest_mems[0]["memory_key"] == parsed["memories"][0]["memory_key"]


# 9. Model-independent memory access
def test_model_independent_memory_access(tmp_path: Path) -> None:
    db = _setup_db(tmp_path)

    def model_alpha(_prompt: str) -> str:
        return json.dumps({
            "memories": [{
                "memory_key": "weakness:functions:return_vs_print",
                "memory_type": "weakness",
                "topic": "Functions",
                "summary": "Uses print() instead of return in functions.",
                "confidence": 0.88,
            }]
        })

    def model_beta(_prompt: str) -> str:
        return json.dumps({
            "memories": [{
                "memory_key": "preference:style:examples",
                "memory_type": "preference",
                "topic": "Preferences",
                "summary": "Learns best from small input/output examples.",
                "confidence": 0.82,
            }]
        })

    extract_memories_from_interaction(
        student_id=1, conversation_text="alpha chat", model_callable=model_alpha, model_name="model-alpha", db_path=db
    )
    extract_memories_from_interaction(
        student_id=1, conversation_text="beta chat", model_callable=model_beta, model_name="model-beta", db_path=db
    )

    # Both memories are stored in the same model-independent SQLite schema and accessible to any model/agent
    all_mems = list_memories(1, db_path=db)
    sources = {m["model_source"] for m in all_mems}
    assert sources == {"model-alpha", "model-beta"}

    ctx = retrieve_relevant_memories(1, topic="", token_budget=200, db_path=db)
    assert len(ctx["memories"]) == 2
    assert "return" in ctx["formatted_context"].lower()


# 10. Existing features, adaptive hint & rule-based fallback
def test_adaptive_hint_and_rule_based_fallback(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CODEMENTOR_AI_MODE", "rule_based")
    db = _setup_db(tmp_path)
    q = next(q for q in get_all_questions() if q["topic"] == "Loops")

    extract_memories_from_interaction(
        student_id=1,
        conversation_text="I keep making off-by-one errors in range()",
        topic="Loops",
        db_path=db,
    )

    hint_with_mem = generate_hint(q, hint_level=1, student_id=1, db_path=db)
    hint_without_mem = generate_hint(q, hint_level=1, student_id=None, db_path=db)
    assert "Personalized Reminder" in hint_with_mem
    assert "Personalized Reminder" not in hint_without_mem
    assert q["solution_code"].strip() not in hint_with_mem

    reply = respond_to_student(
        "give me the complete code",
        q,
        student_code="for i in range(5): pass",
        has_attempted=True,
        student_id=1,
        db_path=db,
    )
    assert q["solution_code"].strip() not in reply
