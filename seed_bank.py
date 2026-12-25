"""Idempotent bulk validator and importer for CodeMentor AI's preloaded question bank.

Usage:
    python seed_bank.py                                  # Import legacy 48 + question_bank_data/*.jsonl
    python seed_bank.py --file path/to/new_batch.jsonl   # Import a specific future batch
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from database import bulk_insert_question_bank, get_connection, get_question_bank_counts, init_db
from question_bank import get_all_questions

BANK_DIFFICULTIES = ("Easy", "Medium", "Hard")

BANK_QUESTION_TYPES = (
    "Coding",
    "MCQ",
    "Output Prediction",
    "Debugging",
    "Code Completion",
    "Conceptual",
    "Find-the-Error",
    "Algorithm Challenge",
)

BANK_TOPICS = (
    "Programming Fundamentals",
    "Variables and Data Types",
    "Operators and Expressions",
    "Conditional Statements",
    "Loops",
    "Functions",
    "Recursion",
    "Arrays",
    "Strings",
    "Searching Algorithms",
    "Sorting Algorithms",
    "Linked Lists",
    "Stacks and Queues",
    "Hashing",
    "Trees and Binary Search Trees",
    "Graphs",
    "Greedy Algorithms",
    "Dynamic Programming",
    "Object-Oriented Programming",
    "Exception Handling",
    "Collections and Data Structures",
    "Basic Database and SQL",
)

_LEGACY_TOPIC_MAP = {
    "Variables": "Variables and Data Types",
    "Data types": "Variables and Data Types",
    "Operators": "Operators and Expressions",
    "If-else": "Conditional Statements",
    "Loops": "Loops",
    "Strings": "Strings",
    "Lists": "Arrays",
    "Tuples": "Collections and Data Structures",
    "Dictionaries": "Hashing",
    "Functions": "Functions",
}

_LEGACY_DIFF_MAP = {
    "Beginner": "Easy",
    "Intermediate": "Medium",
    "Advanced": "Hard",
}

DATA_DIR = Path(__file__).resolve().parent / "question_bank_data"


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9\s]", " ", (text or "").lower()).split())


def make_bank_fingerprint(item: dict[str, Any]) -> str:
    """Create a stable fingerprint combining normalized title, description, topic, and type."""
    title_norm = _normalize(str(item.get("title", "")))
    desc_norm = _normalize(str(item.get("description", "")))[:180]
    topic_norm = _normalize(str(item.get("topic", "")))
    qtype_norm = _normalize(str(item.get("question_type", "")))
    digest = hashlib.sha1(f"{qtype_norm}|{topic_norm}|{title_norm}|{desc_norm}".encode("utf-8")).hexdigest()[:16]
    return f"{qtype_norm}:{topic_norm}:{title_norm[:48]}:{digest}"


VALID_QUALITY_STATUSES = ("Draft", "Validated", "Published")


def _describe_input_format(sample_input: str, description: str) -> str:
    """Derive a clear, specific Input Format description from a legacy question's sample input."""
    lines = [ln for ln in (sample_input or "").replace("\r\n", "\n").splitlines() if ln.strip()]
    if not lines:
        return "No input is required for this problem."
    if len(lines) == 1:
        tokens = lines[0].split()
        if len(tokens) == 1:
            t = tokens[0]
            try:
                int(t)
                return "A single line containing one integer value."
            except ValueError:
                try:
                    float(t)
                    return "A single line containing one numeric (floating-point) value."
                except ValueError:
                    return "A single line containing a string value."
        return f"A single line containing {len(tokens)} space-separated values."
    return f"{len(lines)} lines of input values matching the problem description (see examples below)."


def _describe_output_format(expected_output: str) -> str:
    """Derive a clear, specific Output Format description from a legacy question's expected output."""
    lines = [ln for ln in (expected_output or "").replace("\r\n", "\n").splitlines() if ln.strip()]
    if not lines:
        return "Print the required result to standard output (or an empty line when no match exists)."
    if len(lines) == 1:
        return "Print a single line containing the exact computed result without extra labels or trailing spaces."
    return f"Print {len(lines)} lines containing each computed result in exact order (no extra labels)."


def _build_examples_from_tests(
    sample_tests: list[dict[str, Any]],
    existing_examples: list[dict[str, Any]] | None = None,
    explanation_hint: str = "",
) -> list[dict[str, str]]:
    """Ensure every coding/algorithm question carries at least 2 structured examples with explanations."""
    if existing_examples and len(existing_examples) >= 2:
        out = []
        for ex in existing_examples:
            if isinstance(ex, dict):
                out.append(
                    {
                        "input": str(ex.get("input", "")),
                        "output": str(ex.get("output", ex.get("expected_output", ""))),
                        "explanation": str(ex.get("explanation") or explanation_hint or "Output matches the problem rules applied to the given input.").strip(),
                    }
                )
        return out
    out = []
    for idx, tc in enumerate(sample_tests[:3], start=1):
        inp = str(tc.get("input", "")).rstrip("\n")
        exp_out = str(tc.get("expected_output", "")).rstrip("\n")
        expl = str(tc.get("explanation") or "").strip()
        if not expl:
            expl = (
                f"Processing input `{inp.replace(chr(10), ' | ') or '(empty)'}` according to the problem rules produces `{exp_out.replace(chr(10), ' | ') or '(empty)'}`."
                if idx == 1
                else f"Edge/alternate case verifying `{inp.replace(chr(10), ' | ') or '(empty)'}` produces `{exp_out.replace(chr(10), ' | ') or '(empty)'}`."
            )
        out.append({"input": inp, "output": exp_out, "explanation": expl})
    return out


def validate_bank_item(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """Validate a single question bank item strictly before batch insertion."""
    if not isinstance(raw, dict):
        return None, "Not a dict object"

    title = str(raw.get("title") or "").strip()
    description = str(raw.get("description") or "").strip()
    if len(title) < 4:
        return None, "Title missing or too short (< 4 chars)"
    if len(description) < 15:
        return None, "Description missing or too short (< 15 chars)"
    if "solve the given problem" in description.lower():
        return None, "Description is too vague ('solve the given problem')"

    topic = str(raw.get("topic") or "").strip()
    if topic not in BANK_TOPICS:
        return None, f"Invalid topic '{topic}'"

    difficulty = str(raw.get("difficulty") or "").strip().title()
    if difficulty not in BANK_DIFFICULTIES:
        return None, f"Invalid difficulty '{difficulty}'"

    qtype = str(raw.get("question_type") or "").strip()
    if qtype not in BANK_QUESTION_TYPES:
        return None, f"Invalid question_type '{qtype}'"

    hints = raw.get("hints") or []
    if not isinstance(hints, list) or len(hints) < 1:
        hints = [f"Break this {topic} problem down into small logical steps."]
    hints = [str(h).strip() for h in hints if str(h).strip()]
    while len(hints) < 3:
        hints.append(
            [
                f"Focus on the core {topic} principle first.",
                "Trace one small example step by step on paper.",
                "Double-check boundary conditions and exact output format.",
            ][len(hints)]
        )

    constraints = raw.get("constraints") or []
    if isinstance(constraints, str):
        constraints = [constraints]
    constraints = [str(c).strip() for c in constraints if str(c).strip()]

    supported_langs = raw.get("supported_languages") or ["Python"]
    if not isinstance(supported_langs, list) or not supported_langs:
        supported_langs = ["Python"]

    sample_tests = raw.get("sample_tests") or []
    hidden_tests = raw.get("hidden_tests") or []
    options = raw.get("options") or []
    correct_answer = raw.get("correct_answer", "")
    starter_code = str(raw.get("starter_code") or "").strip()
    solution_code = str(raw.get("solution_code") or "").strip()
    explanation = str(raw.get("explanation") or "").strip()
    input_format = str(raw.get("input_format") or "").strip()
    output_format = str(raw.get("output_format") or "").strip()
    clarification = str(raw.get("clarification") or "").strip()
    quality_status = str(raw.get("quality_status") or "Published").strip().title()
    if quality_status not in VALID_QUALITY_STATUSES:
        quality_status = "Published"

    examples: list[dict[str, str]] = []
    if qtype in ("Coding", "Algorithm Challenge"):
        if not isinstance(sample_tests, list) or len(sample_tests) < 2:
            return None, f"{qtype} requires at least 2 sample_tests"
        for tc in sample_tests:
            if not isinstance(tc, dict) or "expected_output" not in tc:
                return None, "Invalid sample_test entry"
        if not input_format:
            input_format = _describe_input_format(str(sample_tests[0].get("input", "")), description)
        if not output_format:
            output_format = _describe_output_format(str(sample_tests[0].get("expected_output", "")))
        if not constraints:
            constraints = ["Inputs fit within standard integer/string memory bounds."]
        examples = _build_examples_from_tests(sample_tests, raw.get("examples"), explanation)
        if not clarification:
            clarification = "Match exact spacing, capitalization, and line breaks required in the output format."
    elif qtype == "MCQ":
        if not isinstance(options, list) or len(options) < 2:
            return None, "MCQ requires at least 2 options"
        opts = [str(o).strip() for o in options if str(o).strip()]
        ans_list = correct_answer if isinstance(correct_answer, list) else [str(correct_answer).strip()]
        if not ans_list or not all(a in opts for a in ans_list):
            return None, "MCQ correct_answer must match options"
        options = opts
    elif qtype == "Output Prediction":
        if not starter_code or str(correct_answer).strip() == "":
            return None, "Output Prediction requires starter_code and correct_answer"
    elif qtype in ("Debugging", "Code Completion", "Find-the-Error"):
        if not starter_code:
            return None, f"{qtype} requires starter_code"
        if not explanation and not str(correct_answer).strip():
            return None, f"{qtype} requires explanation or correct_answer"
    elif qtype == "Conceptual":
        if not explanation and not str(correct_answer).strip():
            return None, "Conceptual requires explanation or correct_answer"

    pid = str(raw.get("id") or "").strip()
    if not pid:
        short_hash = hashlib.sha1(f"{title}|{topic}|{qtype}".encode("utf-8")).hexdigest()[:10].upper()
        pid = f"CM-{short_hash}"

    normalized = {
        "id": pid,
        "title": title,
        "description": description,
        "topic": topic,
        "subtopic": str(raw.get("subtopic") or topic).strip(),
        "difficulty": difficulty,
        "question_type": qtype,
        "supported_languages": [str(l) for l in supported_langs],
        "input_format": input_format,
        "output_format": output_format,
        "constraints": constraints,
        "sample_tests": sample_tests,
        "hidden_tests": hidden_tests,
        "examples": examples,
        "clarification": clarification,
        "quality_status": quality_status,
        "starter_code": starter_code,
        "options": options,
        "correct_answer": correct_answer,
        "solution_code": solution_code,
        "explanation": explanation,
        "hints": hints[:3],
        "evaluation_criteria": str(raw.get("evaluation_criteria") or explanation or f"Accurate {topic} solution.").strip(),
        "source": str(raw.get("source") or "CodeMentor AI Original").strip(),
        "license": str(raw.get("license") or "CodeMentor-Original").strip(),
        "legacy_question_id": raw.get("legacy_question_id"),
    }
    normalized["fingerprint"] = make_bank_fingerprint(normalized)
    return normalized, ""


def build_legacy_bank_items() -> list[dict[str, Any]]:
    """Convert the 48 existing legacy questions into rich, complete question_bank records."""
    items: list[dict[str, Any]] = []
    for q in get_all_questions():
        sample_tests = q.get("test_cases", [])
        input_fmt = _describe_input_format(str(q.get("sample_input", "")), str(q.get("description", "")))
        output_fmt = _describe_output_format(str(q.get("expected_output", "")))
        examples = _build_examples_from_tests(sample_tests)
        items.append(
            {
                "id": f"CM-LEG-{int(q['id']):04d}",
                "title": q["title"],
                "description": q["description"],
                "topic": _LEGACY_TOPIC_MAP.get(q["topic"], "Programming Fundamentals"),
                "subtopic": q["topic"],
                "difficulty": _LEGACY_DIFF_MAP.get(q["difficulty"], "Easy"),
                "question_type": "Coding",
                "supported_languages": ["Python", "JavaScript", "Java", "C", "C++"],
                "input_format": input_fmt,
                "output_format": output_fmt,
                "constraints": [
                    "Read all values from standard input (stdin).",
                    "Print output matching the exact formatting shown in the examples.",
                ],
                "sample_tests": sample_tests,
                "hidden_tests": [],
                "examples": examples,
                "clarification": "Avoid printing interactive prompts inside `input()` (e.g., use `input()`, not `input('Enter n:')`).",
                "quality_status": "Published",
                "starter_code": q.get("starter_code", ""),
                "solution_code": q.get("solution_code", ""),
                "explanation": " ".join(q.get("hints", [])),
                "hints": q.get("hints", []),
                "evaluation_criteria": "Passes all stdin/stdout test cases with exact formatting.",
                "source": "CodeMentor AI Original (Migrated Core Bank)",
                "license": "CodeMentor-Original",
                "legacy_question_id": int(q["id"]),
            }
        )
    return items


def load_batch_file(path: Path) -> list[dict[str, Any]]:
    """Load questions from a .jsonl or .json array file."""
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("questions"), list):
        return data["questions"]
    raise ValueError(f"Unsupported JSON format in {path}")


def seed_all_batches(
    *,
    db_path: Path | str | None = None,
    files: list[Path] | None = None,
    include_legacy: bool = True,
    update_existing: bool = False,
) -> dict[str, Any]:
    """Validate, deduplicate, and bulk-insert question bank items into SQLite idempotently."""
    init_db(db_path)

    raw_items: list[dict[str, Any]] = []
    if include_legacy:
        raw_items.extend(build_legacy_bank_items())

    target_files = files if files is not None else sorted(DATA_DIR.glob("*.jsonl")) + sorted(DATA_DIR.glob("*.json"))
    for fp in target_files:
        if fp.exists():
            raw_items.extend(load_batch_file(fp))

    valid_items: list[dict[str, Any]] = []
    seen_fps: set[str] = set()
    seen_titles: set[str] = set()
    seen_ids: set[str] = set()
    duplicates_rejected = 0
    invalid_rejected = 0
    invalid_reasons: list[str] = []

    for raw in raw_items:
        norm, err = validate_bank_item(raw)
        if norm is None:
            invalid_rejected += 1
            if len(invalid_reasons) < 10:
                invalid_reasons.append(err)
            continue
        t_key = _normalize(norm["title"])
        if norm["id"] in seen_ids or norm["fingerprint"] in seen_fps or t_key in seen_titles:
            duplicates_rejected += 1
            continue
        seen_ids.add(norm["id"])
        seen_fps.add(norm["fingerprint"])
        seen_titles.add(t_key)
        valid_items.append(norm)

    inserted, db_dupes = bulk_insert_question_bank(valid_items, update_existing=update_existing, db_path=db_path)
    duplicates_rejected += db_dupes

    counts = get_question_bank_counts(db_path=db_path)
    return {
        "inserted_new": inserted,
        "duplicates_rejected": duplicates_rejected,
        "invalid_rejected": invalid_rejected,
        "invalid_reasons": invalid_reasons,
        "counts": counts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Bulk seed CodeMentor AI question bank.")
    parser.add_argument("--file", type=str, default=None, help="Optional single JSON/JSONL batch file to import.")
    parser.add_argument("--no-legacy", action="store_true", help="Skip importing legacy 48 questions.")
    parser.add_argument("--update-existing", action="store_true", help="Refresh existing problem metadata/descriptions without losing progress.")
    args = parser.parse_args()

    files = [Path(args.file)] if args.file else None
    report = seed_all_batches(files=files, include_legacy=not args.no_legacy, update_existing=args.update_existing)
    counts = report["counts"]
    print(f"Newly inserted:      {report['inserted_new']}")
    print(f"Duplicates rejected: {report['duplicates_rejected']}")
    print(f"Invalid rejected:    {report['invalid_rejected']}")
    if report["invalid_reasons"]:
        print("Sample invalid reasons:", report["invalid_reasons"])
    print(f"\nTotal in question_bank: {counts['total']}")
    print("By difficulty:", json.dumps(counts["by_difficulty"], indent=2))
    print("By type:", json.dumps(counts["by_type"], indent=2))
    print("By topic:", json.dumps(counts["by_topic"], indent=2))


if __name__ == "__main__":
    main()

