"""Persistent, validated, model-independent student memory service for CodeMentor AI.

Supports:
- Strict agent permission control and per-student isolation.
- Schema-validated JSON memory extraction (LLM or rule-based + AST fallback).
- Deduplication, contradiction superseding, and weakness resolution.
- Token-budgeted relevant memory retrieval.
- Tombstone-enforced deletion (prevents recreation from old chats) + audit history.
- Portable JSON export and import.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any, Callable

from code_analyzer import analyze_python_code
from database import (
    db_clear_tombstone,
    db_delete_memory,
    db_get_memory_by_id,
    db_get_memory_by_key,
    db_get_memory_history,
    db_insert_memory,
    db_is_chat_processed,
    db_is_memory_tombstoned,
    db_list_student_memories,
    db_mark_chat_processed,
    db_update_memory,
)

# ---------------------------------------------------------------------------
# Permissions & Access Control
# ---------------------------------------------------------------------------

VALID_MEMORY_TYPES: frozenset[str] = frozenset(
    {"weakness", "strength", "mistake_pattern", "preference", "goal", "concept_mastery"}
)

VALID_MEMORY_STATUSES: frozenset[str] = frozenset(
    {"active", "resolved", "superseded", "deleted"}
)

AGENT_PERMISSIONS: dict[str, frozenset[str]] = {
    "tutor_agent": frozenset({"read", "write"}),
    "quiz_agent": frozenset({"read"}),
    "memory_manager": frozenset({"read", "write", "delete", "export", "import"}),
    "system": frozenset({"read", "write", "delete", "export", "import"}),
}


class MemoryPermissionError(PermissionError):
    """Raised when an unauthorized agent or cross-student caller accesses student memory."""


class MemoryValidationError(ValueError):
    """Raised when extracted or imported memory JSON fails schema validation."""


def check_memory_permission(
    agent_name: str,
    action: str,
    *,
    student_id: int,
    acting_student_id: int | None = None,
) -> None:
    """Enforce agent authorization and strict student isolation."""
    normalized_agent = str(agent_name or "").strip().lower()
    allowed_actions = AGENT_PERMISSIONS.get(normalized_agent)
    if not allowed_actions or action not in allowed_actions:
        raise MemoryPermissionError(
            f"Agent '{agent_name}' is not authorized to perform '{action}' on student memory."
        )
    if acting_student_id is not None and int(acting_student_id) != int(student_id):
        raise MemoryPermissionError(
            f"Cross-student memory access denied (acting={acting_student_id}, target={student_id})."
        )


# ---------------------------------------------------------------------------
# Normalization & Token Estimation
# ---------------------------------------------------------------------------


def estimate_tokens(text: str) -> int:
    """Approximate token count (~4 chars/token) for budget enforcement."""
    cleaned = (text or "").strip()
    if not cleaned:
        return 0
    return max(1, (len(cleaned) + 3) // 4)


def normalize_memory_key(raw_key: str, memory_type: str = "", topic: str = "") -> str:
    """Produce a canonical lowercase slug key for deduplication and tombstones."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(raw_key or "").strip().lower()).strip("_")
    if not slug:
        t_slug = re.sub(r"[^a-z0-9]+", "_", str(topic or "general").strip().lower()).strip("_") or "general"
        m_slug = re.sub(r"[^a-z0-9]+", "_", str(memory_type or "note").strip().lower()).strip("_") or "note"
        slug = f"{m_slug}:{t_slug}"
    return slug[:96]


def compute_chat_hash(
    messages: list[dict[str, Any]] | str,
    question_id: int | str | None = None,
    student_code: str = "",
) -> str:
    """Compute a deterministic hash for a conversation + code snapshot."""
    payload = {
        "question_id": str(question_id or ""),
        "student_code": (student_code or "").strip(),
        "messages": messages if isinstance(messages, str) else [
            {"role": str(m.get("role", "")), "message": str(m.get("message", "")).strip()}
            for m in (messages or [])
        ],
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


# ---------------------------------------------------------------------------
# JSON Schema Validation
# ---------------------------------------------------------------------------


def validate_memory_item(item: Any) -> dict[str, Any]:
    """Validate and normalize a single extracted/imported memory dict."""
    if not isinstance(item, dict):
        raise MemoryValidationError("Memory item must be a JSON object.")

    mem_type = str(item.get("memory_type", "")).strip().lower()
    if mem_type not in VALID_MEMORY_TYPES:
        raise MemoryValidationError(
            f"Invalid memory_type '{mem_type}'. Must be one of {sorted(VALID_MEMORY_TYPES)}."
        )

    topic = str(item.get("topic", "")).strip()
    if not topic or len(topic) > 64:
        raise MemoryValidationError("Memory 'topic' must be a non-empty string (<= 64 chars).")

    summary = str(item.get("summary", "")).strip()
    if not summary or len(summary) < 5 or len(summary) > 400:
        raise MemoryValidationError("Memory 'summary' must be 5..400 characters.")

    raw_conf = item.get("confidence", 0.7)
    if isinstance(raw_conf, bool) or not isinstance(raw_conf, (int, float)):
        raise MemoryValidationError("Memory 'confidence' must be a number between 0.0 and 1.0.")
    confidence = float(raw_conf)
    if not (0.0 <= confidence <= 1.0):
        raise MemoryValidationError("Memory 'confidence' must be between 0.0 and 1.0.")

    raw_key = str(item.get("memory_key", "")).strip()
    if not raw_key:
        raw_key = f"{mem_type}:{topic}:{summary[:40]}"
    memory_key = normalize_memory_key(raw_key, mem_type, topic)

    status = str(item.get("status", "active")).strip().lower()
    if status not in VALID_MEMORY_STATUSES:
        raise MemoryValidationError(f"Invalid memory status '{status}'.")

    metadata = item.get("metadata")
    if metadata is None:
        metadata = {}
    elif not isinstance(metadata, dict):
        raise MemoryValidationError("Memory 'metadata' must be a JSON object if provided.")

    return {
        "memory_key": memory_key,
        "memory_type": mem_type,
        "topic": topic,
        "summary": summary,
        "confidence": round(confidence, 3),
        "status": status,
        "metadata": metadata,
    }


def parse_and_validate_extraction_json(raw_text: str) -> list[dict[str, Any]]:
    """Parse raw model JSON output (stripping markdown fences) and validate every memory item."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise MemoryValidationError("Empty extraction payload.")

    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise MemoryValidationError(f"Invalid JSON from memory extractor: {exc}") from exc

    if isinstance(parsed, dict):
        if "memories" in parsed and isinstance(parsed["memories"], list):
            items = parsed["memories"]
        else:
            raise MemoryValidationError("JSON object must contain a 'memories' list.")
    elif isinstance(parsed, list):
        items = parsed
    else:
        raise MemoryValidationError("Extraction output must be a JSON list or {'memories': [...]}.")

    return [validate_memory_item(it) for it in items]


# ---------------------------------------------------------------------------
# Rule-Based + AST Fallback Extraction
# ---------------------------------------------------------------------------

_PREFERENCE_PATTERNS: list[tuple[str, str, str]] = [
    (r"\b(concise|short|brief)\b", "preference:style:concise", "Prefers concise, step-by-step hints."),
    (r"\b(example|analog(y|ies)|visual)\b", "preference:style:examples", "Learns best with concrete examples."),
    (r"\b(detailed|deep|explain why)\b", "preference:style:detailed", "Prefers detailed conceptual explanations."),
]

_STRUGGLE_PATTERNS: list[tuple[str, str, str, str]] = [
    (r"\boff[- ]by[- ]one\b|range\(|indexerror", "Loops", "weakness:loops:off_by_one", "Tends to make off-by-one boundary errors in loops and range()."),
    (r"\binfinite loop\b|while\s+true", "Loops", "weakness:loops:termination", "Forgets to update loop termination conditions in while loops."),
    (r"\bindentationerror\b|\bindent", "If-else", "weakness:syntax:indentation", "Struggles with consistent 4-space indentation in blocks."),
    (r"\btypeerror\b|\bint\(|\binput\(\)", "Data types", "weakness:datatypes:type_conversion", "Forgets to convert string input/types before arithmetic."),
    (r"\bnone\b.*append|sort\(\)", "Lists", "weakness:lists:inplace_return", "Assigns in-place list methods (.append/.sort) expecting a returned list."),
    (r"\bkeyerror\b|dict|\.get\(", "Dictionaries", "weakness:dictionaries:key_lookup", "Needs practice with safe dictionary key lookup (.get / in)."),
    (r"\bmissing return\b|returns? none", "Functions", "weakness:functions:return_statement", "Sometimes prints inside a function instead of returning a value."),
    (r"\brecursion|base case|recursionerror\b", "Functions", "weakness:functions:recursion_base_case", "Struggles with defining recursion base cases."),
]


def rule_based_extract_memories(
    *,
    conversation_text: str = "",
    student_code: str = "",
    topic: str = "General",
    error_message: str = "",
    passed: bool | None = None,
) -> list[dict[str, Any]]:
    """Deterministic fallback extractor using AST static analysis and keyword patterns."""
    extracted: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    combined = f"{conversation_text}\n{error_message}".lower()

    # 1. AST analysis on student Python code
    if student_code and student_code.strip():
        issues = analyze_python_code(student_code)
        for issue in issues[:3]:
            code = str(issue.get("code", "ast_issue")).lower()
            msg = str(issue.get("message", "")).strip()
            key = normalize_memory_key(f"mistake_pattern:{topic}:{code}")
            if key not in seen_keys and msg:
                seen_keys.add(key)
                extracted.append(
                    validate_memory_item(
                        {
                            "memory_key": key,
                            "memory_type": "mistake_pattern",
                            "topic": topic or "General",
                            "summary": msg[:250],
                            "confidence": 0.8,
                            "metadata": {"ast_code": code},
                        }
                    )
                )

    # 2. Struggle patterns from conversation / errors
    for pattern, pat_topic, key, summary in _STRUGGLE_PATTERNS:
        if re.search(pattern, combined, flags=re.IGNORECASE):
            norm_key = normalize_memory_key(key)
            if norm_key not in seen_keys:
                seen_keys.add(norm_key)
                extracted.append(
                    validate_memory_item(
                        {
                            "memory_key": norm_key,
                            "memory_type": "weakness",
                            "topic": pat_topic if topic == "General" else topic,
                            "summary": summary,
                            "confidence": 0.75,
                        }
                    )
                )

    # 3. Learning preferences
    for pattern, key, summary in _PREFERENCE_PATTERNS:
        if re.search(pattern, combined, flags=re.IGNORECASE):
            norm_key = normalize_memory_key(key)
            if norm_key not in seen_keys:
                seen_keys.add(norm_key)
                extracted.append(
                    validate_memory_item(
                        {
                            "memory_key": norm_key,
                            "memory_type": "preference",
                            "topic": "Preferences",
                            "summary": summary,
                            "confidence": 0.7,
                        }
                    )
                )

    # 4. Strength on clean pass
    if passed is True and topic and topic != "General":
        key = normalize_memory_key(f"strength:{topic}")
        if key not in seen_keys:
            seen_keys.add(key)
            extracted.append(
                validate_memory_item(
                    {
                        "memory_key": key,
                        "memory_type": "strength",
                        "topic": topic,
                        "summary": f"Demonstrated solid understanding of {topic} by passing test cases.",
                        "confidence": 0.75,
                    }
                )
            )

    return extracted


# ---------------------------------------------------------------------------
# Extraction Pipeline (Model-Agnostic + Validated + Tombstone-Safe)
# ---------------------------------------------------------------------------


def _build_extraction_prompt(conversation_text: str, student_code: str, topic: str, error_message: str) -> str:
    return (
        "Extract durable student learning memories as strict JSON.\n"
        'Return ONLY a JSON object: {"memories": [{"memory_key": "...", "memory_type": '
        '"weakness|strength|mistake_pattern|preference|goal|concept_mastery", '
        '"topic": "...", "summary": "...", "confidence": 0.0-1.0}]}.\n'
        "Do NOT include full code solutions. Keep summaries concise (1 sentence).\n"
        f"Topic: {topic}\n"
        f"Error: {error_message[:300]}\n"
        f"Student Code:\n{student_code[:800]}\n"
        f"Conversation:\n{conversation_text[:1500]}"
    )


def extract_memories_from_interaction(
    *,
    student_id: int,
    conversation_text: str = "",
    student_code: str = "",
    topic: str = "General",
    error_message: str = "",
    passed: bool | None = None,
    question_id: int | str | None = None,
    agent_name: str = "tutor_agent",
    model_callable: Callable[[str], str] | None = None,
    model_name: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Extract, validate, and persist memories from a student interaction.

    Skips chats already processed (via `processed_memory_chats`) and never
    recreates memories whose `memory_key` is in `memory_tombstones`.
    """
    check_memory_permission(agent_name, "write", student_id=student_id)

    chat_hash = compute_chat_hash(conversation_text, question_id=question_id, student_code=student_code)
    if db_is_chat_processed(student_id, chat_hash, db_path=db_path):
        return {"skipped": True, "reason": "already_processed", "created": [], "merged": [], "superseded": []}

    items: list[dict[str, Any]] | None = None
    used_model = model_name or "rule_based"

    if model_callable is not None:
        try:
            prompt = _build_extraction_prompt(conversation_text, student_code, topic, error_message)
            raw_json = model_callable(prompt)
            items = parse_and_validate_extraction_json(raw_json)
            used_model = model_name or "custom_model"
        except Exception:
            items = None

    if items is None:
        items = rule_based_extract_memories(
            conversation_text=conversation_text,
            student_code=student_code,
            topic=topic,
            error_message=error_message,
            passed=passed,
        )
        used_model = "rule_based"

    created_ids: list[int] = []
    merged_ids: list[int] = []
    superseded_ids: list[int] = []
    skipped_tombstones: list[str] = []

    for item in items:
        key = item["memory_key"]
        if db_is_memory_tombstoned(student_id, key, db_path=db_path):
            skipped_tombstones.append(key)
            continue

        result = upsert_memory_item(
            student_id=student_id,
            item=item,
            source_chat_hash=chat_hash,
            model_source=used_model,
            actor=agent_name,
            db_path=db_path,
        )
        if result["action"] == "created":
            created_ids.append(result["id"])
        elif result["action"] == "merged":
            merged_ids.append(result["id"])
        elif result["action"] == "superseded":
            created_ids.append(result["id"])
            superseded_ids.extend(result.get("superseded_ids", []))

    db_mark_chat_processed(student_id, chat_hash, db_path=db_path)
    return {
        "skipped": False,
        "chat_hash": chat_hash,
        "model_source": used_model,
        "created": created_ids,
        "merged": merged_ids,
        "superseded": superseded_ids,
        "skipped_tombstones": skipped_tombstones,
    }


def _are_contradictory(existing: dict[str, Any], incoming: dict[str, Any]) -> bool:
    """Detect direct contradictions on the same topic (e.g., weakness vs strength, or opposing preferences)."""
    e_type = existing.get("memory_type", "")
    i_type = incoming.get("memory_type", "")
    e_topic = str(existing.get("topic", "")).strip().lower()
    i_topic = str(incoming.get("topic", "")).strip().lower()

    if e_topic == i_topic and {e_type, i_type} == {"weakness", "strength"}:
        return True
    if e_type == "preference" and i_type == "preference":
        e_sum = existing.get("summary", "").lower()
        i_sum = incoming.get("summary", "").lower()
        if ("concise" in e_sum and "detailed" in i_sum) or ("detailed" in e_sum and "concise" in i_sum):
            return True
    return False


def upsert_memory_item(
    *,
    student_id: int,
    item: dict[str, Any],
    source_chat_hash: str = "",
    model_source: str = "rule_based",
    actor: str = "system",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Insert, merge duplicate, or supersede contradictory active memories."""
    validated = validate_memory_item(item)
    key = validated["memory_key"]

    # 1. Exact key duplicate -> merge (increment occurrence_count, boost confidence)
    existing = db_get_memory_by_key(student_id, key, statuses=("active",), db_path=db_path)
    if existing is not None:
        new_count = int(existing.get("occurrence_count", 1)) + 1
        new_conf = min(0.99, round(max(float(existing.get("confidence", 0.7)), validated["confidence"]) + 0.05, 3))
        updated = db_update_memory(
            existing["id"],
            student_id,
            action="merged",
            reason="duplicate memory merged",
            actor=actor,
            db_path=db_path,
            summary=validated["summary"] if len(validated["summary"]) >= len(existing["summary"]) else existing["summary"],
            confidence=new_conf,
            occurrence_count=new_count,
            model_source=model_source,
        )
        return {"action": "merged", "id": existing["id"], "memory": updated}

    # 2. Check for contradictory active memories in the same topic
    active_topic_mems = db_list_student_memories(
        student_id,
        statuses=("active",),
        topic=validated["topic"],
        db_path=db_path,
    )
    superseded_ids: list[int] = []
    for old in active_topic_mems:
        if _are_contradictory(old, validated):
            db_update_memory(
                old["id"],
                student_id,
                action="superseded",
                reason=f"superseded by {validated['memory_type']} ({key})",
                actor=actor,
                db_path=db_path,
                status="superseded",
            )
            superseded_ids.append(int(old["id"]))

    new_id = db_insert_memory(
        student_id=student_id,
        memory_key=key,
        memory_type=validated["memory_type"],
        topic=validated["topic"],
        summary=validated["summary"],
        confidence=validated["confidence"],
        status="active",
        occurrence_count=1,
        correct_streak=0,
        source_chat_hash=source_chat_hash,
        model_source=model_source,
        metadata=validated["metadata"],
        actor=actor,
        reason="extracted" if not superseded_ids else "replaced contradictory memory",
        db_path=db_path,
    )
    return {
        "action": "superseded" if superseded_ids else "created",
        "id": new_id,
        "superseded_ids": superseded_ids,
    }


def list_memories(
    student_id: int,
    *,
    agent_name: str = "tutor_agent",
    acting_student_id: int | None = None,
    statuses: tuple[str, ...] | None = ("active",),
    topic: str | None = None,
    memory_type: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Authorized read of student memories."""
    check_memory_permission(agent_name, "read", student_id=student_id, acting_student_id=acting_student_id)
    return db_list_student_memories(
        student_id,
        statuses=statuses,
        topic=topic,
        memory_type=memory_type,
        db_path=db_path,
    )


def edit_memory(
    memory_id: int,
    student_id: int,
    *,
    summary: str | None = None,
    topic: str | None = None,
    memory_type: str | None = None,
    status: str | None = None,
    confidence: float | None = None,
    agent_name: str = "memory_manager",
    acting_student_id: int | None = None,
    reason: str = "edited by student",
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Authorized edit of an existing student memory with audit logging."""
    check_memory_permission(agent_name, "write", student_id=student_id, acting_student_id=acting_student_id)
    existing = db_get_memory_by_id(memory_id, student_id, db_path=db_path)
    if existing is None:
        return None
    candidate = {
        "memory_key": existing["memory_key"],
        "memory_type": memory_type or existing["memory_type"],
        "topic": topic or existing["topic"],
        "summary": summary if summary is not None else existing["summary"],
        "confidence": confidence if confidence is not None else existing["confidence"],
        "status": status or existing["status"],
        "metadata": existing.get("metadata", {}),
    }
    validated = validate_memory_item(candidate)
    return db_update_memory(
        memory_id,
        student_id,
        action="edited",
        reason=reason,
        actor=agent_name,
        db_path=db_path,
        memory_type=validated["memory_type"],
        topic=validated["topic"],
        summary=validated["summary"],
        confidence=validated["confidence"],
        status=validated["status"],
    )


def delete_memory(
    memory_id: int,
    student_id: int,
    *,
    agent_name: str = "memory_manager",
    acting_student_id: int | None = None,
    reason: str = "deleted by student",
    db_path: Path | str | None = None,
) -> bool:
    """Authorized soft-delete + tombstone + audit history entry."""
    check_memory_permission(agent_name, "delete", student_id=student_id, acting_student_id=acting_student_id)
    return db_delete_memory(
        memory_id,
        student_id,
        reason=reason,
        actor=agent_name,
        add_tombstone=True,
        db_path=db_path,
    )


def get_memory_audit_history(
    student_id: int,
    *,
    agent_name: str = "memory_manager",
    acting_student_id: int | None = None,
    memory_id: int | None = None,
    limit: int = 100,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Authorized read of memory change history."""
    check_memory_permission(agent_name, "read", student_id=student_id, acting_student_id=acting_student_id)
    return db_get_memory_history(student_id, memory_id=memory_id, limit=limit, db_path=db_path)


# ---------------------------------------------------------------------------
# Stage 3: Weakness Resolution & Token-Budgeted Retrieval
# ---------------------------------------------------------------------------


def record_topic_outcome(
    *,
    student_id: int,
    topic: str,
    passed: bool,
    resolution_threshold: int = 3,
    agent_name: str = "tutor_agent",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Update active weakness/mistake streaks for a topic; resolve after repeated correct attempts."""
    check_memory_permission(agent_name, "write", student_id=student_id)
    if not topic:
        return {"resolved_ids": [], "updated_ids": []}

    active_mems = db_list_student_memories(
        student_id,
        statuses=("active",),
        topic=topic,
        db_path=db_path,
    )
    resolved_ids: list[int] = []
    updated_ids: list[int] = []

    for mem in active_mems:
        if mem.get("memory_type") not in ("weakness", "mistake_pattern"):
            continue
        if passed:
            new_streak = int(mem.get("correct_streak", 0)) + 1
            if new_streak >= resolution_threshold:
                db_update_memory(
                    mem["id"],
                    student_id,
                    action="resolved",
                    reason=f"Resolved after {new_streak} consecutive correct attempts in {topic}",
                    actor=agent_name,
                    db_path=db_path,
                    status="resolved",
                    correct_streak=new_streak,
                )
                resolved_ids.append(int(mem["id"]))
            else:
                db_update_memory(
                    mem["id"],
                    student_id,
                    action="updated",
                    reason=f"Correct attempt streak {new_streak}/{resolution_threshold} in {topic}",
                    actor=agent_name,
                    db_path=db_path,
                    correct_streak=new_streak,
                )
                updated_ids.append(int(mem["id"]))
        else:
            if int(mem.get("correct_streak", 0)) != 0:
                db_update_memory(
                    mem["id"],
                    student_id,
                    action="updated",
                    reason=f"Reset streak after incorrect attempt in {topic}",
                    actor=agent_name,
                    db_path=db_path,
                    correct_streak=0,
                )
                updated_ids.append(int(mem["id"]))

    return {"resolved_ids": resolved_ids, "updated_ids": updated_ids}


_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "into", "when",
        "what", "why", "how", "your", "you", "are", "was", "have", "has",
        "not", "but", "can", "use", "using", "code", "python",
        "student", "tutor", "error", "line", "value",
    }
)


def _extract_keywords(text: str) -> set[str]:
    """Extract normalized non-stopword tokens (with simple plural stripping)."""
    words: set[str] = set()
    for raw in re.findall(r"[a-z0-9_]{3,}", (text or "").lower()):
        if raw in _STOPWORDS:
            continue
        norm = raw[:-1] if len(raw) > 4 and raw.endswith("s") and not raw.endswith("ss") else raw
        if norm not in _STOPWORDS:
            words.add(norm)
    return words


def _compute_corpus_idf(memories: list[dict[str, Any]]) -> dict[str, float]:
    """Compute smoothed inverse document frequency across active memory summaries."""
    n_docs = max(1, len(memories))
    df: dict[str, int] = {}
    for mem in memories:
        tokens = _extract_keywords(str(mem.get("summary", "")))
        for tok in tokens:
            df[tok] = df.get(tok, 0) + 1
    return {tok: math.log(1.0 + (n_docs / (1.0 + count))) for tok, count in df.items()}


def _score_memory_relevance(
    mem: dict[str, Any],
    *,
    topic: str = "",
    query_text: str = "",
    idf_map: dict[str, float] | None = None,
) -> tuple[float, int, float]:
    """Compute (relevance_score, keyword_overlap_count, idf_overlap_score)."""
    score = 0.0
    m_topic = str(mem.get("topic", "")).strip().lower()
    target_topic = str(topic or "").strip().lower()
    m_type = str(mem.get("memory_type", "")).strip().lower()

    topic_matched = bool(target_topic and m_topic == target_topic)
    if topic_matched:
        score += 3.5
    elif m_type == "preference" and not target_topic:
        score += 2.0
    elif m_type == "goal" and not target_topic:
        score += 1.6

    type_weights = {
        "weakness": 1.6,
        "mistake_pattern": 1.5,
        "preference": 1.0,
        "goal": 0.9,
        "concept_mastery": 0.8,
        "strength": 0.6,
    }
    score += type_weights.get(m_type, 0.5)

    q_words = _extract_keywords(query_text)
    m_words = _extract_keywords(str(mem.get("summary", "")))
    shared = q_words & m_words if (q_words and m_words) else set()
    overlap = len(shared)

    idf_overlap = 0.0
    if shared:
        if idf_map:
            idf_overlap = sum(idf_map.get(tok, 1.0) for tok in shared)
        else:
            idf_overlap = float(overlap)
        # Normalize by summary length so concise, specific matches rank higher
        norm_factor = math.sqrt(max(1, len(m_words)))
        score += min(5.5, (idf_overlap / norm_factor) * 4.0)

    # Penalize unrelated topics unless semantic/IDF overlap is strong
    if target_topic and not topic_matched and idf_overlap < 2.2:
        score -= 2.2

    score += float(mem.get("confidence", 0.7)) * 0.8
    score += min(0.6, int(mem.get("occurrence_count", 1)) * 0.1)
    return round(score, 4), overlap, round(idf_overlap, 4)


def retrieve_relevant_memories(
    student_id: int,
    *,
    topic: str = "",
    query_text: str = "",
    token_budget: int = 250,
    max_items: int = 8,
    min_relevance: float | None = None,
    agent_name: str = "tutor_agent",
    acting_student_id: int | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Retrieve the highest-relevance active memories strictly within token_budget."""
    check_memory_permission(agent_name, "read", student_id=student_id, acting_student_id=acting_student_id)
    active = db_list_student_memories(student_id, statuses=("active",), db_path=db_path)

    threshold = (
        min_relevance
        if min_relevance is not None
        else (4.2 if topic.strip() else 0.0)
    )
    idf_map = _compute_corpus_idf(active)

    scored: list[tuple[float, int, dict[str, Any]]] = []
    for mem in active:
        rel, overlap, _idf_ov = _score_memory_relevance(
            mem, topic=topic, query_text=query_text, idf_map=idf_map
        )
        if rel >= threshold:
            scored.append((rel, overlap, mem))

    scored.sort(key=lambda item: (-item[0], -item[1], -float(item[2].get("confidence", 0.0)), -int(item[2].get("id", 0))))

    # Relative-margin filter: when query_text differentiates a strong match, drop weak tail distractors
    if query_text.strip() and scored:
        top_score = scored[0][0]
        scored = [(rel, ov, mem) for rel, ov, mem in scored if rel >= top_score - 1.5]

    selected: list[dict[str, Any]] = []
    tokens_used = 0
    budget = max(0, int(token_budget))

    for rel, ov, mem in scored:
        if len(selected) >= max_items:
            break
        line = f"- [{mem['memory_type']}|{mem['topic']}] {mem['summary']}"
        cost = estimate_tokens(line)
        if tokens_used + cost <= budget:
            enriched = dict(mem)
            enriched["relevance_score"] = rel
            enriched["keyword_overlap"] = ov
            enriched["estimated_tokens"] = cost
            selected.append(enriched)
            tokens_used += cost

    return {
        "memories": selected,
        "tokens_used": tokens_used,
        "token_budget": budget,
        "total_active": len(active),
        "formatted_context": format_memory_context(selected),
    }


def format_memory_context(memories: list[dict[str, Any]]) -> str:
    """Format selected memories into a compact, token-efficient prompt block."""
    if not memories:
        return ""
    lines = ["Persistent Student Learning Memory:"]
    for mem in memories:
        lines.append(f"- [{mem['memory_type']} | {mem['topic']}] {mem['summary']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Stage 6: Portable JSON Export & Import
# ---------------------------------------------------------------------------


def export_memories_json(
    student_id: int,
    *,
    agent_name: str = "memory_manager",
    acting_student_id: int | None = None,
    include_inactive: bool = False,
    db_path: Path | str | None = None,
) -> str:
    """Export a student's memories as a portable, schema-versioned JSON string."""
    check_memory_permission(agent_name, "export", student_id=student_id, acting_student_id=acting_student_id)
    statuses = ("active", "resolved", "superseded") if include_inactive else ("active",)
    rows = db_list_student_memories(student_id, statuses=statuses, db_path=db_path)
    exported_items = [
        {
            "memory_key": r["memory_key"],
            "memory_type": r["memory_type"],
            "topic": r["topic"],
            "summary": r["summary"],
            "confidence": r["confidence"],
            "status": r["status"],
            "occurrence_count": r.get("occurrence_count", 1),
            "correct_streak": r.get("correct_streak", 0),
            "model_source": r.get("model_source", "rule_based"),
            "metadata": r.get("metadata", {}),
        }
        for r in rows
    ]
    payload = {
        "schema_version": "1.0",
        "student_id": int(student_id),
        "count": len(exported_items),
        "memories": exported_items,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def import_memories_json(
    student_id: int,
    raw_json: str,
    *,
    agent_name: str = "memory_manager",
    acting_student_id: int | None = None,
    respect_tombstones: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Validate and import portable JSON memories for a student."""
    check_memory_permission(agent_name, "import", student_id=student_id, acting_student_id=acting_student_id)
    if not isinstance(raw_json, str) or not raw_json.strip():
        raise MemoryValidationError("Import JSON payload is empty.")
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise MemoryValidationError(f"Invalid JSON file: {exc}") from exc

    if isinstance(parsed, dict):
        items = parsed.get("memories")
        if not isinstance(items, list):
            raise MemoryValidationError("Import JSON object must contain a 'memories' list.")
    elif isinstance(parsed, list):
        items = parsed
    else:
        raise MemoryValidationError("Import JSON must be an object with 'memories' or a list.")

    created = 0
    merged = 0
    skipped_tombstoned = 0

    for raw_item in items:
        validated = validate_memory_item(raw_item)
        key = validated["memory_key"]
        if db_is_memory_tombstoned(student_id, key, db_path=db_path):
            if respect_tombstones:
                skipped_tombstoned += 1
                continue
            db_clear_tombstone(student_id, key, db_path=db_path)

        res = upsert_memory_item(
            student_id=student_id,
            item=validated,
            model_source=str(raw_item.get("model_source", "imported")) if isinstance(raw_item, dict) else "imported",
            actor=f"{agent_name}:import",
            db_path=db_path,
        )
        if res["action"] in ("created", "superseded"):
            created += 1
        elif res["action"] == "merged":
            merged += 1

    return {
        "imported": created + merged,
        "created": created,
        "merged": merged,
        "skipped_tombstoned": skipped_tombstoned,
    }


