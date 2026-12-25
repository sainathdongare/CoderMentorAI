"""Adaptive programming practice engine for CodeMentor AI.

Supports 6 structured question categories:
- Conceptual
- Output Prediction
- Debugging
- Coding
- MCQ (single-correct, multiple-correct, true/false)
- Code Completion

Provides:
- Dynamic Gemini question generation with strict JSON validation & deduplication
- Curated multi-category offline fallback (never breaks when offline or rate-limited)
- Real-data adaptive difficulty adjustment (Beginner <-> Intermediate <-> Advanced)
- AI Learning Mentor recommendations with explicit WHY reasoning
- Honest evaluation distinguishing verified test execution vs AI-based feedback
"""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

import ai_tutor
from code_executor import execute_code, run_test_cases
from database import (
    get_practice_analytics,
    get_questions,
    get_seen_question_history,
    query_question_bank,
    record_practice_history,
    save_generated_question,
)
from question_bank import DIFFICULTIES, TOPICS

QUESTION_CATEGORIES = [
    "Conceptual",
    "Output Prediction",
    "Debugging",
    "Coding",
    "MCQ",
    "Code Completion",
]

MCQ_SUBTYPES = ["Single-Correct", "Multiple-Correct", "True/False"]

EXTENDED_TOPICS = list(
    dict.fromkeys(
        TOPICS
        + [
            "Arrays",
            "Searching & Sorting",
            "Linked Lists",
            "Stacks & Queues",
            "Trees & Graphs",
            "Recursion",
            "Dynamic Programming",
            "OOP",
            "Time & Space Complexity",
        ]
    )
)

DIFFICULTY_ORDER = ["Beginner", "Intermediate", "Advanced"]


def _normalize_text(text: str) -> str:
    """Normalize text for duplicate/fingerprint checks."""
    cleaned = re.sub(r"[^a-z0-9\s]", " ", (text or "").lower())
    return " ".join(cleaned.split())


def make_fingerprint(title: str, description: str, topic: str, category: str) -> str:
    """Create a deterministic normalized fingerprint to detect duplicates/superficial variations."""
    tokens = [w for w in _normalize_text(f"{title} {description[:140]}").split() if len(w) > 2]
    # Keep top sorted unique keywords (excluding generic words)
    stop = {"the", "and", "for", "with", "that", "from", "write", "given", "print", "return", "code", "program", "function", "python", "java"}
    key_words = sorted({w for w in tokens if w not in stop})[:10]
    return f"{category.lower()}|{topic.lower()}|{' '.join(key_words)}"


def _is_duplicate(candidate: dict[str, Any], seen_history: list[dict[str, str]]) -> bool:
    """Return True if candidate matches or closely duplicates a previously seen question."""
    cand_title = _normalize_text(str(candidate.get("title", "")))
    cand_fp = str(candidate.get("fingerprint", ""))
    cand_words = set(cand_fp.split("|")[-1].split()) if "|" in cand_fp else set(cand_title.split())

    for entry in seen_history:
        seen_title = _normalize_text(entry.get("title", ""))
        if cand_title and seen_title and cand_title == seen_title:
            return True
        seen_fp = entry.get("fingerprint", "")
        if cand_fp and seen_fp and cand_fp == seen_fp:
            return True
        seen_words = set(seen_fp.split("|")[-1].split()) if "|" in seen_fp else set(seen_title.split())
        if cand_words and seen_words and len(cand_words) >= 3 and len(seen_words) >= 3:
            overlap = len(cand_words & seen_words) / float(len(cand_words | seen_words))
            if overlap >= 0.72:
                return True
    return False


def validate_generated_question(raw: Any, *, default_category: str = "Coding", default_language: str = "Python", default_topic: str = "Variables", default_difficulty: str = "Beginner") -> tuple[dict[str, Any] | None, str]:
    """Strictly validate a generated question payload before showing it to students.

    Returns `(validated_question_dict, "")` on success or `(None, reason)` on failure.
    """
    if not isinstance(raw, dict):
        return None, "Payload is not a JSON object."

    title = str(raw.get("title") or "").strip()
    description = str(raw.get("description") or "").strip()
    if len(title) < 3:
        return None, "Missing or too-short 'title'."
    if len(description) < 12:
        return None, "Missing or too-short 'description'."

    category = str(raw.get("category") or default_category).strip()
    if category not in QUESTION_CATEGORIES:
        return None, f"Unsupported category '{category}'."

    difficulty = str(raw.get("difficulty") or default_difficulty).strip().title()
    if difficulty not in DIFFICULTIES:
        difficulty = default_difficulty if default_difficulty in DIFFICULTIES else "Beginner"

    topic = str(raw.get("topic") or default_topic).strip() or default_topic
    subtopic = str(raw.get("subtopic") or topic).strip()
    language = str(raw.get("language") or default_language).strip() or default_language
    constraints = raw.get("constraints") or []
    if isinstance(constraints, str):
        constraints = [constraints]
    constraints = [str(c).strip() for c in constraints if str(c).strip()]

    hints = raw.get("hints") or []
    if not isinstance(hints, list):
        return None, "'hints' must be a list."
    hints = [str(h).strip() for h in hints if str(h).strip()]
    while len(hints) < 3:
        hints.append(
            [
                f"Start by identifying the core {topic} rule needed here.",
                "Trace a tiny example on paper step by step.",
                "Double-check edge cases and output format before submitting.",
            ][len(hints)]
        )

    examples = raw.get("examples") or []
    if not isinstance(examples, list):
        examples = []
    clean_examples = []
    for ex in examples:
        if isinstance(ex, dict):
            clean_examples.append(
                {
                    "input": str(ex.get("input", "")),
                    "output": str(ex.get("output", "")),
                    "explanation": str(ex.get("explanation", "")),
                }
            )

    evaluation_criteria = str(raw.get("evaluation_criteria") or "").strip() or (
        f"Demonstrates accurate understanding of {topic} ({subtopic}) in {language}."
    )
    expected_answer = str(raw.get("expected_answer") or raw.get("expected_output") or "").strip()
    solution_code = str(raw.get("solution_code") or "").strip()
    starter_code = str(raw.get("starter_code") or raw.get("code_snippet") or "").strip()

    # Category-specific validation
    test_cases: list[dict[str, str]] = []
    options: list[str] = []
    correct_answers: list[str] = []
    mcq_subtype = str(raw.get("mcq_subtype") or "Single-Correct")

    if category == "MCQ":
        raw_opts = raw.get("options")
        raw_ans = raw.get("correct_answers")
        if not isinstance(raw_opts, list) or len(raw_opts) < 2:
            return None, "MCQ questions require at least 2 options."
        options = [str(o).strip() for o in raw_opts if str(o).strip()]
        if len(options) < 2:
            return None, "MCQ options cannot be empty."
        if isinstance(raw_ans, list):
            correct_answers = [str(a).strip() for a in raw_ans if str(a).strip() in options]
        elif isinstance(raw_ans, str) and raw_ans.strip() in options:
            correct_answers = [raw_ans.strip()]
        elif isinstance(raw.get("answer_index"), int) and 0 <= int(raw["answer_index"]) < len(options):
            correct_answers = [options[int(raw["answer_index"])]]
        if not correct_answers:
            return None, "MCQ must specify valid 'correct_answers' matching 'options'."
        if len(correct_answers) > 1:
            mcq_subtype = "Multiple-Correct"
        elif len(options) == 2 and {o.lower() for o in options} == {"true", "false"}:
            mcq_subtype = "True/False"

    elif category in ("Coding", "Debugging", "Code Completion"):
        raw_tcs = raw.get("test_cases") or []
        if isinstance(raw_tcs, list):
            for tc in raw_tcs:
                if isinstance(tc, dict) and "expected_output" in tc:
                    test_cases.append(
                        {
                            "input": str(tc.get("input", "")),
                            "expected_output": str(tc.get("expected_output", "")),
                        }
                    )
        if not starter_code and category in ("Debugging", "Code Completion"):
            return None, f"{category} questions require 'starter_code' / 'code_snippet'."
        if category == "Coding" and not test_cases and not expected_answer and not solution_code:
            return None, "Coding questions must include test_cases, expected_answer, or solution_code."

    elif category == "Output Prediction":
        if not starter_code:
            return None, "Output Prediction questions require 'code_snippet' / 'starter_code'."
        if not expected_answer:
            return None, "Output Prediction questions require 'expected_answer'."

    elif category == "Conceptual":
        if not expected_answer and not evaluation_criteria:
            return None, "Conceptual questions require 'expected_answer' or 'evaluation_criteria'."

    validated = {
        "id": str(raw.get("id") or f"gen_{uuid.uuid4().hex[:10]}"),
        "title": title,
        "description": description,
        "category": category,
        "mcq_subtype": mcq_subtype if category == "MCQ" else "",
        "language": language,
        "topic": topic,
        "subtopic": subtopic,
        "difficulty": difficulty,
        "examples": clean_examples,
        "constraints": constraints,
        "starter_code": starter_code,
        "code_snippet": starter_code,
        "options": options,
        "correct_answers": correct_answers,
        "expected_answer": expected_answer,
        "solution_code": solution_code,
        "evaluation_criteria": evaluation_criteria,
        "hints": hints[:3],
        "test_cases": test_cases,
        "source": str(raw.get("source") or "gemini"),
        "fingerprint": make_fingerprint(title, description, topic, category),
    }
    return validated, ""


# ==================== CURATED OFFLINE FALLBACK BANK (ALL 6 CATEGORIES) ====================

_CURATED_TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "Conceptual": [
        {
            "title": "Stack vs Queue Real-World Analogy",
            "topic": "Stacks & Queues",
            "subtopic": "LIFO vs FIFO",
            "difficulty": "Beginner",
            "description": "Explain the difference between a Stack and a Queue, and name one real-world use case for each.",
            "expected_answer": "Stack uses LIFO (last in, first out), e.g., undo history or function call stack. Queue uses FIFO (first in, first out), e.g., print spooler or task scheduling.",
            "evaluation_criteria": "Mentions LIFO for stack, FIFO for queue, and at least one practical example for each.",
            "hints": [
                "Think about how plates are stacked vs how people stand in a ticket line.",
                "Which end does each structure remove items from?",
                "Connect Stack to Undo/Call Stack and Queue to Task Scheduling/BFS.",
            ],
        },
        {
            "title": "Why Recursion Needs a Base Case",
            "topic": "Recursion",
            "subtopic": "Base Case & Call Stack",
            "difficulty": "Beginner",
            "description": "Explain what happens at runtime if a recursive function does not have a reachable base case, and why.",
            "expected_answer": "Without a reachable base case, the function keeps calling itself infinitely until the call stack fills up, causing a RecursionError / StackOverflowError.",
            "evaluation_criteria": "Identifies infinite recursion, call stack growth, and stack overflow / RecursionError.",
            "hints": [
                "Where does the computer remember each active function call?",
                "Every call stays on the call stack until it returns.",
                "Memory for the call stack is finite, so it overflows.",
            ],
        },
        {
            "title": "Time Complexity of Binary Search vs Linear Search",
            "topic": "Time & Space Complexity",
            "subtopic": "Big-O Notation",
            "difficulty": "Intermediate",
            "description": "Why is Binary Search O(log n) while Linear Search is O(n), and what prerequisite must hold to use Binary Search?",
            "expected_answer": "Binary Search halves the search space at each comparison, giving O(log n) time, whereas Linear Search checks elements one by one in O(n). Prerequisite: the input must be sorted.",
            "evaluation_criteria": "Mentions halving search space, O(log n) vs O(n), and sorted input requirement.",
            "hints": [
                "How many elements remain after one comparison in Binary Search?",
                "Think about dividing n by 2 repeatedly until 1 remains.",
                "What property of the array lets you safely discard half of it?",
            ],
        },
        {
            "title": "Polymorphism vs Inheritance in OOP",
            "topic": "OOP",
            "subtopic": "Core Pillars",
            "difficulty": "Intermediate",
            "description": "Contrast Inheritance and Polymorphism in object-oriented programming using one concise example.",
            "expected_answer": "Inheritance lets a subclass reuse attributes/methods from a parent class (is-a relationship). Polymorphism lets different classes share the same method interface with different behaviors (e.g., Dog.speak() vs Cat.speak()).",
            "evaluation_criteria": "Distinguishes reuse/hierarchy (inheritance) from shared interface/different behavior (polymorphism).",
            "hints": [
                "Think about 'is-a' relationships vs 'same method name, different behavior'.",
                "If both Dog and Cat extend Animal and override speak(), which concept is which?",
                "Explain both clearly with a short example.",
            ],
        },
    ],
    "Output Prediction": [
        {
            "title": "Trace Loop Accumulator Output",
            "topic": "Loops",
            "subtopic": "Range & Summation",
            "difficulty": "Beginner",
            "description": "Predict the exact output printed by this Python snippet.",
            "starter_code": "total = 0\nfor i in range(1, 6, 2):\n    total += i\nprint(total)\n",
            "expected_answer": "9",
            "evaluation_criteria": "Exact output: 9 (1 + 3 + 5).",
            "hints": [
                "Notice the third argument `2` in `range(1, 6, 2)` is the step.",
                "List each value `i` takes before reaching 6.",
                "Add `1 + 3 + 5`.",
            ],
        },
        {
            "title": "Predict String Slicing Result",
            "topic": "Strings",
            "subtopic": "Slicing & Step",
            "difficulty": "Beginner",
            "description": "Predict the exact output of the following code.",
            "starter_code": "word = 'CodeMentor'\nprint(word[0:4] + '-' + word[-2:])\n",
            "expected_answer": "Code-or",
            "evaluation_criteria": "Exact output: Code-or.",
            "hints": [
                "`word[0:4]` starts at index 0 and stops before index 4.",
                "`word[-2:]` takes the last 2 characters.",
                "Join both parts with `'-'`.",
            ],
        },
        {
            "title": "Trace Recursive Countdown Output",
            "topic": "Recursion",
            "subtopic": "Unwinding Call Stack",
            "difficulty": "Intermediate",
            "description": "Predict the exact output printed by this recursive function (note where `print` is placed!).",
            "starter_code": "def f(n):\n    if n == 0:\n        return\n    f(n - 1)\n    print(n, end=' ')\n\nf(3)\n",
            "expected_answer": "1 2 3",
            "evaluation_criteria": "Exact output: 1 2 3 (printing occurs while the call stack unwinds).",
            "hints": [
                "`f(n - 1)` runs BEFORE `print(n)`.",
                "Trace down to `f(0)` first, then watch what prints as each call returns.",
                "Returns happen in order n=1, n=2, n=3.",
            ],
        },
    ],
    "Debugging": [
        {
            "title": "Fix Off-By-One Loop Sum",
            "topic": "Loops",
            "subtopic": "Boundary Condition",
            "difficulty": "Beginner",
            "description": "This program should read `n` and print the sum of integers from `1` to `n` inclusive, but it prints the wrong total. Fix the bug.",
            "starter_code": "n = int(input())\ntotal = 0\nfor i in range(1, n):\n    total += i\nprint(total)\n",
            "solution_code": "n = int(input())\ntotal = 0\nfor i in range(1, n + 1):\n    total += i\nprint(total)\n",
            "test_cases": [
                {"input": "5\n", "expected_output": "15"},
                {"input": "1\n", "expected_output": "1"},
            ],
            "evaluation_criteria": "Includes `n` in the sum (off-by-one fix: `range(1, n + 1)`).",
            "hints": [
                "Does `range(1, 5)` include `5`?",
                "`range(start, stop)` always stops at `stop - 1`.",
                "Change `range(1, n)` to `range(1, n + 1)`.",
            ],
        },
        {
            "title": "Fix In-Place List Sort Bug",
            "topic": "Lists",
            "subtopic": "Return Value vs Mutation",
            "difficulty": "Intermediate",
            "description": "The program reads space-separated integers and should print them sorted in ascending order, but it prints `None`. Fix it.",
            "starter_code": "nums = list(map(int, input().split()))\nnums = nums.sort()\nprint(nums)\n",
            "solution_code": "nums = list(map(int, input().split()))\nnums.sort()\nprint(nums)\n",
            "test_cases": [
                {"input": "3 1 4 2\n", "expected_output": "[1, 2, 3, 4]"},
                {"input": "10 -2 0\n", "expected_output": "[-2, 0, 10]"},
            ],
            "evaluation_criteria": "Avoids assigning return value of `list.sort()` which is `None`.",
            "hints": [
                "What does `.sort()` return in Python?",
                "`.sort()` modifies the list in place and returns `None`.",
                "Call `nums.sort()` on its own line without `nums = `.",
            ],
        },
    ],
    "Coding": [
        {
            "title": "Count Vowels in a Sentence",
            "topic": "Strings",
            "subtopic": "Character Filtering",
            "difficulty": "Beginner",
            "description": "Read a line of text and print the total number of English vowels (`a, e, i, o, u`), case-insensitive.",
            "constraints": ["1 <= length <= 10^4"],
            "examples": [{"input": "CodeMentor AI", "output": "6", "explanation": "o, e, e, o, A, I"}],
            "starter_code": "text = input()\n# Count vowels and print the total\n",
            "solution_code": "text = input().lower()\nprint(sum(1 for ch in text if ch in 'aeiou'))\n",
            "test_cases": [
                {"input": "CodeMentor AI\n", "expected_output": "6"},
                {"input": "rhythm\n", "expected_output": "0"},
            ],
            "evaluation_criteria": "Counts both lowercase and uppercase vowels accurately.",
            "hints": [
                "Convert the string to lowercase first so you only check `aeiou`.",
                "Loop through each character and increment a counter if it is in `'aeiou'`.",
                "Print the final counter value.",
            ],
        },
        {
            "title": "Move Zeroes to End",
            "topic": "Arrays",
            "subtopic": "Two Pointers",
            "difficulty": "Intermediate",
            "description": "Read space-separated integers and print them with all `0`s moved to the end while keeping the relative order of non-zero elements.",
            "constraints": ["1 <= n <= 10^4"],
            "examples": [{"input": "0 1 0 3 12", "output": "1 3 12 0 0", "explanation": "Order of 1, 3, 12 preserved"}],
            "starter_code": "nums = list(map(int, input().split()))\n# Move zeroes to the end\n",
            "solution_code": "nums = list(map(int, input().split()))\nnon_zero = [x for x in nums if x != 0]\nzeros = [0] * (len(nums) - len(non_zero))\nprint(*(non_zero + zeros))\n",
            "test_cases": [
                {"input": "0 1 0 3 12\n", "expected_output": "1 3 12 0 0"},
                {"input": "0 0 1\n", "expected_output": "1 0 0"},
            ],
            "evaluation_criteria": "Preserves relative order of non-zero elements and prints space-separated integers.",
            "hints": [
                "Separate or track the position where the next non-zero element belongs.",
                "Keep non-zero numbers in their original order, then append the missing count of zeroes.",
                "Print with `' '.join(map(str, result))`.",
            ],
        },
        {
            "title": "Nth Fibonacci with Memoization",
            "topic": "Dynamic Programming",
            "subtopic": "Memoization",
            "difficulty": "Advanced",
            "description": "Read a non-negative integer `n` (0 <= n <= 60) and print the `n`-th Fibonacci number where `F(0)=0, F(1)=1`.",
            "constraints": ["0 <= n <= 60", "Avoid exponential O(2^n) recursion"],
            "examples": [{"input": "10", "output": "55", "explanation": "F(10) = 55"}],
            "starter_code": "n = int(input())\n# Compute F(n) efficiently\n",
            "solution_code": "n = int(input())\na, b = 0, 1\nfor _ in range(n):\n    a, b = b, a + b\nprint(a)\n",
            "test_cases": [
                {"input": "0\n", "expected_output": "0"},
                {"input": "10\n", "expected_output": "55"},
                {"input": "30\n", "expected_output": "832040"},
            ],
            "evaluation_criteria": "Runs in O(n) time without exponential timeout.",
            "hints": [
                "Plain recursion recomputes the same subproblems many times.",
                "Store previously computed values in a dictionary/array OR keep just the last two numbers `a, b`.",
                "Iterate `n` times updating `a, b = b, a + b` and print `a`.",
            ],
        },
    ],
    "MCQ": [
        {
            "title": "Lookup Time in a Hash Map",
            "topic": "Time & Space Complexity",
            "subtopic": "Hash Table",
            "difficulty": "Beginner",
            "mcq_subtype": "Single-Correct",
            "description": "What is the average-case time complexity of looking up a key in a hash table / dictionary?",
            "options": ["O(1)", "O(log n)", "O(n)", "O(n log n)"],
            "correct_answers": ["O(1)"],
            "expected_answer": "O(1)",
            "evaluation_criteria": "Hash functions map keys directly to bucket indices in constant average time.",
            "hints": ["Does a dictionary scan every key?", "Hashing jumps directly to a bucket.", "Average lookup is constant time."],
        },
        {
            "title": "Which Structures Are Linear?",
            "topic": "Stacks & Queues",
            "subtopic": "Data Structure Classification",
            "difficulty": "Intermediate",
            "mcq_subtype": "Multiple-Correct",
            "description": "Select ALL linear data structures from the options below.",
            "options": ["Array", "Linked List", "Binary Tree", "Queue"],
            "correct_answers": ["Array", "Linked List", "Queue"],
            "expected_answer": "Array, Linked List, Queue",
            "evaluation_criteria": "Arrays, linked lists, and queues arrange elements sequentially; trees are hierarchical.",
            "hints": ["Linear means elements are arranged in a single sequential order.", "Which option branches hierarchically?", "Select every sequential structure."],
        },
        {
            "title": "Binary Search on Unsorted Data",
            "topic": "Searching & Sorting",
            "subtopic": "Preconditions",
            "difficulty": "Beginner",
            "mcq_subtype": "True/False",
            "description": "True or False: Standard Binary Search works correctly on an unsorted array.",
            "options": ["True", "False"],
            "correct_answers": ["False"],
            "expected_answer": "False",
            "evaluation_criteria": "Binary search relies on sorted order to safely discard half the elements.",
            "hints": ["If the array isn't sorted, could the target hide in the discarded half?", "Think about what lets you compare `target < nums[mid]`.", "It requires sorted data."],
        },
    ],
    "Code Completion": [
        {
            "title": "Complete Factorial Function",
            "topic": "Recursion",
            "subtopic": "Base Case & Recursive Call",
            "difficulty": "Beginner",
            "description": "Complete the missing base case and recursive step in `factorial(n)` so the program prints `n!`.",
            "starter_code": "def factorial(n):\n    # TODO: Add base case for n <= 1\n    # TODO: Return n * factorial(n - 1)\n    pass\n\nn = int(input())\nprint(factorial(n))\n",
            "solution_code": "def factorial(n):\n    if n <= 1:\n        return 1\n    return n * factorial(n - 1)\n\nn = int(input())\nprint(factorial(n))\n",
            "test_cases": [
                {"input": "5\n", "expected_output": "120"},
                {"input": "0\n", "expected_output": "1"},
            ],
            "evaluation_criteria": "Returns 1 for n <= 1 and n * factorial(n - 1) otherwise.",
            "hints": ["What is `0!` and `1!`?", "If `n <= 1`, return `1`.", "Otherwise multiply `n` by the result for `n - 1`."],
        },
        {
            "title": "Complete Stack Palindrome Check",
            "topic": "Stacks & Queues",
            "subtopic": "LIFO Reversal",
            "difficulty": "Intermediate",
            "description": "Complete the function using a stack (list) to print `True` if the input word is a palindrome, else `False`.",
            "starter_code": "s = input().strip().lower()\nstack = list(s)\nrev = ''\n# TODO: Pop every character from stack into rev\nprint('True' if s == rev else 'False')\n",
            "solution_code": "s = input().strip().lower()\nstack = list(s)\nrev = ''\nwhile stack:\n    rev += stack.pop()\nprint('True' if s == rev else 'False')\n",
            "test_cases": [
                {"input": "RaceCar\n", "expected_output": "True"},
                {"input": "hello\n", "expected_output": "False"},
            ],
            "evaluation_criteria": "Uses stack pop operations to build reversed string.",
            "hints": ["A `while stack:` loop runs until the list is empty.", "Use `stack.pop()` to get the last character.", "Append each popped character to `rev`."],
        },
    ],
}


def _fallback_generate_question(
    *,
    category: str,
    topic: str,
    difficulty: str,
    language: str,
    seen_history: list[dict[str, str]],
    mcq_subtype: str = "Single-Correct",
) -> dict[str, Any]:
    """Select an unseen curated question matching category/topic/difficulty, or synthesize a fresh variant."""
    pool = _CURATED_TEMPLATES.get(category, _CURATED_TEMPLATES["Coding"])

    # Rank candidates by topic/difficulty match and unseen status
    def _score(item: dict[str, Any]) -> tuple[int, int, int]:
        unseen = 0 if _is_duplicate({**item, "category": category, "fingerprint": make_fingerprint(item["title"], item["description"], item["topic"], category)}, seen_history) else 1
        topic_match = 1 if item["topic"].lower() == topic.lower() else 0
        diff_match = 1 if item["difficulty"].lower() == difficulty.lower() else 0
        subtype_match = 1 if (category != "MCQ" or item.get("mcq_subtype") == mcq_subtype) else 0
        return (unseen, subtype_match + topic_match, diff_match)

    chosen = dict(sorted(pool, key=_score, reverse=True)[0])
    chosen["id"] = f"gen_{uuid.uuid4().hex[:10]}"
    chosen["category"] = category
    chosen["language"] = language
    chosen["source"] = "curated"

    # If everything in the curated pool was already seen, attach a unique practice ID so we never crash
    if _is_duplicate({**chosen, "fingerprint": make_fingerprint(chosen["title"], chosen["description"], chosen["topic"], category)}, seen_history):
        suffix = uuid.uuid4().hex[:4].upper()
        chosen["title"] = f"{chosen['title']} (Set {suffix})"
        chosen["description"] = f"{chosen['description']}\n*(Practice variation targeting **{topic}** at **{difficulty}** level in **{language}**.)*"
        chosen["topic"] = topic
        chosen["difficulty"] = difficulty

    validated, _ = validate_generated_question(
        chosen,
        default_category=category,
        default_language=language,
        default_topic=topic,
        default_difficulty=difficulty,
    )
    assert validated is not None
    return validated


def generate_adaptive_question(
    *,
    student_id: int = 1,
    category: str = "Coding",
    topic: str = "Variables",
    difficulty: str = "Beginner",
    language: str = "Python",
    mcq_subtype: str = "Single-Correct",
    db_path: Path | str | None = None,
) -> tuple[dict[str, Any], str]:
    """Generate a unique, validated question via Gemini (falling back safely to curated templates).

    Returns `(saved_question_dict, status_note)`.
    """
    seen_history = get_seen_question_history(student_id, db_path=db_path)
    avoid_titles = [h["title"] for h in seen_history[-25:]]

    if ai_tutor.get_ai_mode() == "gemini":
        schema_notes = {
            "Conceptual": "Include keys: title, description, topic, subtopic, difficulty, language, constraints (list), expected_answer (str), evaluation_criteria (str), hints (list of 3).",
            "Output Prediction": "Include keys: title, description, topic, subtopic, difficulty, language, code_snippet (str), expected_answer (exact stdout str), evaluation_criteria (str), hints (list of 3).",
            "Debugging": "Include keys: title, description, topic, subtopic, difficulty, language, starter_code (buggy runnable stdin/stdout code), solution_code (fixed code), test_cases (list of 2 dicts with input & expected_output), constraints (list), evaluation_criteria (str), hints (list of 3).",
            "Coding": "Include keys: title, description, topic, subtopic, difficulty, language, examples (list of {input,output,explanation}), constraints (list), starter_code (str), solution_code (str), test_cases (list of 2-3 dicts with input & expected_output), evaluation_criteria (str), hints (list of 3).",
            "MCQ": f"Subtype: {mcq_subtype}. Include keys: title, description, topic, subtopic, difficulty, language, mcq_subtype, options (list of 4 strings, or ['True','False'] for True/False), correct_answers (list of matching option strings), expected_answer (str), evaluation_criteria (explanation str), hints (list of 3).",
            "Code Completion": "Include keys: title, description, topic, subtopic, difficulty, language, starter_code (partial runnable code with TODO), solution_code (completed code), test_cases (list of 2 dicts with input & expected_output), constraints (list), evaluation_criteria (str), hints (list of 3).",
        }[category]

        avoid_block = (
            "DO NOT repeat or create superficial variations of these previously seen questions:\n- "
            + "\n- ".join(avoid_titles)
            if avoid_titles
            else "No previous questions yet."
        )
        prompt = (
            f"Generate ONE genuinely original {difficulty}-level **{category}** question in **{language}** "
            f"on the topic **{topic}**.\n"
            f"{schema_notes}\n"
            f"Always set category='{category}', difficulty='{difficulty}', language='{language}'.\n"
            f"{avoid_block}\n"
            "Output strictly valid JSON object only. No markdown fences or extra prose."
        )

        for attempt_idx in range(2):
            raw_text = ai_tutor._call_gemini(
                prompt + ("\nPick a completely different scenario than before." if attempt_idx == 1 else ""),
                system_instruction="You are a senior computer science curriculum author. Output strictly valid JSON only.",
            )
            if not raw_text:
                break
            cleaned = raw_text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            try:
                parsed = json.loads(cleaned)
            except (json.JSONDecodeError, TypeError, ValueError):
                continue

            validated, err = validate_generated_question(
                parsed,
                default_category=category,
                default_language=language,
                default_topic=topic,
                default_difficulty=difficulty,
            )
            if validated is None:
                continue
            if _is_duplicate(validated, seen_history):
                continue
            validated["source"] = "gemini"
            saved = save_generated_question(validated, student_id=student_id, db_path=db_path)
            return saved, "Generated dynamically with Gemini AI (validated & deduplicated)."

    fallback = _fallback_generate_question(
        category=category,
        topic=topic,
        difficulty=difficulty,
        language=language,
        seen_history=seen_history,
        mcq_subtype=mcq_subtype,
    )
    saved = save_generated_question(fallback, student_id=student_id, db_path=db_path)
    reason = ai_tutor.get_last_ai_error() or "Using validated offline curated question bank."
    return saved, reason


# ==================== ADAPTIVE DIFFICULTY & LEARNING MENTOR ====================

def compute_adaptive_difficulty(
    analytics: dict[str, Any],
    *,
    topic: str | None = None,
    current_level: str = "Beginner",
) -> dict[str, Any]:
    """Recommend the next difficulty based on actual recorded performance (never jumps 2 tiers)."""
    base_level = current_level if current_level in DIFFICULTY_ORDER else "Beginner"
    idx = DIFFICULTY_ORDER.index(base_level)

    topic_stats = None
    if topic and topic != "All":
        topic_stats = next((r for r in analytics.get("by_topic", []) if r["topic"].lower() == topic.lower()), None)

    recent = analytics.get("recent_outcomes", [])
    total = int(analytics.get("total_attempted", 0))

    if topic_stats and topic_stats["attempted"] >= 2:
        acc = float(topic_stats["accuracy"])
        basis = f"{topic} accuracy is {acc:.0f}% ({topic_stats['correct']}/{topic_stats['attempted']})"
        use_global_recent = False
    elif total >= 2:
        acc = float(analytics.get("overall_accuracy", 0.0))
        basis = f"overall accuracy is {acc:.0f}% ({analytics['total_correct']}/{total})"
        use_global_recent = True
    else:
        return {
            "recommended_difficulty": base_level,
            "action": "maintain",
            "reason": f"Starting at **{base_level}** to gather baseline performance data.",
        }

    # Smooth step-by-step adjustment
    last_three = recent[-3:] if (use_global_recent and len(recent) >= 3) else []
    if (acc >= 80.0 and (not last_three or sum(last_three) >= 2)) and idx < len(DIFFICULTY_ORDER) - 1:
        new_diff = DIFFICULTY_ORDER[idx + 1]
        return {
            "recommended_difficulty": new_diff,
            "action": "increase",
            "reason": f"Strong performance ({basis}) — gradually stepping up to **{new_diff}**.",
        }
    if acc < 50.0 and idx > 0:
        new_diff = DIFFICULTY_ORDER[idx - 1]
        return {
            "recommended_difficulty": new_diff,
            "action": "decrease",
            "reason": f"You're finding this challenging ({basis}) — stepping down to **{new_diff}** to strengthen fundamentals.",
        }
    if acc < 50.0 and idx == 0:
        return {
            "recommended_difficulty": "Beginner",
            "action": "revise",
            "reason": f"Focus on revising prerequisites ({basis}) with **Beginner** practice before advancing.",
        }
    return {
        "recommended_difficulty": base_level,
        "action": "maintain",
        "reason": f"Steady progress ({basis}) — keep practicing at **{base_level}** to build consistency.",
    }


def build_mentor_recommendations(
    student_id: int = 1,
    *,
    current_level: str = "Beginner",
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Build explainable Learning Mentor recommendations strictly from recorded student performance."""
    analytics = get_practice_analytics(student_id, db_path=db_path)
    by_topic = analytics["by_topic"]

    weak_topics = [r for r in by_topic if r["attempted"] >= 1 and float(r["accuracy"]) < 65.0]
    strong_topics = [r for r in by_topic if r["attempted"] >= 1 and float(r["accuracy"]) >= 75.0]
    adaptive = compute_adaptive_difficulty(analytics, current_level=current_level)

    plans: list[dict[str, Any]] = []
    for wt in weak_topics[:3]:
        t = wt["topic"]
        acc = wt["accuracy"]
        why = (
            f"Recommended because your **{t}** accuracy is **{acc:.0f}%** "
            f"({wt['correct']}/{wt['attempted']} correct, {wt['incorrect']} incorrect)."
        )
        steps = [
            f"Revise **{t}** fundamentals in **Learn Mode**.",
            f"Solve 2 **Beginner** **{t}** Conceptual or Output Prediction questions.",
            f"Complete 1–2 classic **{t}** Coding/Debugging challenges.",
            f"Move to **Intermediate** **{t}** problems once accuracy reaches >= 70%.",
        ]
        plans.append(
            {
                "topic": t,
                "accuracy": acc,
                "attempted": wt["attempted"],
                "why": why,
                "steps": steps,
            }
        )

    if not by_topic:
        summary = "Complete your first few practice questions across any category so I can personalize your roadmap."
    elif weak_topics:
        summary = (
            f"Your weakest recorded area is **{weak_topics[0]['topic']}** ({weak_topics[0]['accuracy']:.0f}% accuracy). "
            f"Focus on building confidence there before jumping to harder problems."
        )
    else:
        summary = (
            f"Great work! Your overall accuracy is **{analytics['overall_accuracy']:.0f}%**. "
            f"I recommend **{adaptive['recommended_difficulty']}** challenges next."
        )

    # Link recommendations directly to EXISTING question_bank IDs (never auto-generates on recommend)
    bank_recs: list[dict[str, Any]] = []
    if weak_topics:
        for wt in weak_topics[:2]:
            res = query_question_bank(
                student_id,
                topic=wt["topic"],
                difficulty="Easy",
                status="unsolved",
                page=1,
                page_size=2,
                db_path=db_path,
            )
            if not res["items"]:
                res = query_question_bank(
                    student_id, topic=wt["topic"], status="unsolved", page=1, page_size=2, db_path=db_path
                )
            bank_recs.extend(res["items"])
    if not bank_recs:
        diff_map = {"Beginner": "Easy", "Intermediate": "Medium", "Advanced": "Hard"}
        bank_diff = diff_map.get(adaptive["recommended_difficulty"], "Easy")
        res = query_question_bank(
            student_id, difficulty=bank_diff, status="unsolved", page=1, page_size=4, db_path=db_path
        )
        bank_recs = res["items"]

    # Match unsolved legacy bank coding questions for quick IDE launch
    all_bank = get_questions(db_path=db_path)
    target_topics = [w["topic"] for w in weak_topics] or [adaptive["recommended_difficulty"]]
    suggested_questions = [
        q for q in all_bank
        if any(q["topic"].lower() == tt.lower() for tt in target_topics)
    ][:4]
    if not suggested_questions:
        suggested_questions = [q for q in all_bank if q["difficulty"] == adaptive["recommended_difficulty"]][:4] or all_bank[:4]

    return {
        "analytics": analytics,
        "adaptive": adaptive,
        "weak_topics": weak_topics,
        "strong_topics": strong_topics,
        "plans": plans,
        "summary": summary,
        "suggested_questions": suggested_questions,
        "recommended_bank_problems": bank_recs[:6],
    }


# ==================== VERIFIED EVALUATION (EXECUTION vs AI FEEDBACK) ====================

def evaluate_practice_submission(
    question: dict[str, Any],
    student_answer: Any,
    *,
    student_id: int = 1,
    language: str | None = None,
    time_spent_seconds: float = 0.0,
    persist: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Evaluate a submission across any of the 6 categories.

    Clearly distinguishes:
    - verdict: 'correct' | 'compilation_syntax_error' | 'runtime_error' | 'incorrect_output' | 'logical_error'
    - verification_mode: 'verified_execution' | 'exact_check' | 'ai_feedback_only'
    Never marks coding problems correct just because Gemini says so!
    """
    category = str(question.get("category", "Coding"))
    topic = str(question.get("topic", "General"))
    subtopic = str(question.get("subtopic", topic))
    difficulty = str(question.get("difficulty", "Beginner"))
    lang = str(language or question.get("language", "Python"))
    expected = str(question.get("expected_answer", "")).strip()

    is_correct = False
    verdict = "logical_error"
    verification_mode = "ai_feedback_only"
    error_type = ""
    details: list[str] = []
    feedback = ""
    raw_answer_str = ", ".join(student_answer) if isinstance(student_answer, list) else str(student_answer or "")

    # 1. MCQ — deterministic exact check
    if category == "MCQ":
        verification_mode = "exact_check"
        selected = student_answer if isinstance(student_answer, list) else ([str(student_answer)] if student_answer else [])
        correct_set = {str(x).strip() for x in question.get("correct_answers", [])}
        selected_set = {str(x).strip() for x in selected}
        is_correct = bool(correct_set) and selected_set == correct_set
        verdict = "correct" if is_correct else "logical_error"
        error_type = "" if is_correct else "WrongChoice"
        if is_correct:
            feedback = f"**Verified Exact Match — Correct!**\n\n{question.get('evaluation_criteria', '')}"
        else:
            feedback = (
                f"**Not quite right** (good try!).\n\n"
                f"- **Your choice:** {', '.join(selected) or '(none)'}\n"
                f"- **Expected:** {', '.join(sorted(correct_set))}\n"
                f"- **Why:** {question.get('evaluation_criteria', '')}"
            )

    # 2. Output Prediction — exact normalized stdout comparison
    elif category == "Output Prediction":
        verification_mode = "exact_check"
        actual_norm = " ".join(raw_answer_str.strip().splitlines()).strip()
        exp_norm = " ".join(expected.strip().splitlines()).strip()
        is_correct = bool(exp_norm) and actual_norm == exp_norm
        verdict = "correct" if is_correct else "incorrect_output"
        error_type = "" if is_correct else "OutputMismatch"
        if is_correct:
            feedback = f"**Correct Prediction (`{expected}`)**! Your code-tracing mental model is sharp."
        else:
            feedback = (
                f"**Incorrect Output Prediction.**\n\n"
                f"- **Your prediction:** `{raw_answer_str.strip() or '(empty)'}`\n"
                f"- **Expected output:** `{expected}`\n"
                f"- **Tip:** {question['hints'][0] if question.get('hints') else 'Trace line by line.'}"
            )

    # 3. Coding / Debugging / Code Completion — REAL TEST-CASE EXECUTION whenever test_cases exist
    elif category in ("Coding", "Debugging", "Code Completion"):
        test_cases = question.get("test_cases") or []
        if test_cases and lang == str(question.get("language", lang)):
            suite = run_test_cases(raw_answer_str, test_cases, language=lang)
            verification_mode = "verified_execution"
            if suite.passed:
                is_correct = True
                verdict = "correct"
                feedback = (
                    f"**Verified Execution — Passed {suite.passed_cases}/{suite.total_cases} test cases!**\n\n"
                    f"Great work solving **{question.get('title')}** in **{lang}**."
                )
            else:
                first_err = suite.first_error or ""
                low = first_err.lower()
                if any(k in low for k in ("syntaxerror", "indentationerror", "compilationerror", "expected ';'", "javac")) or re.search(
                    r"(?:main\.java|solution\.(?:c|cpp)):\d+.*error:", low
                ):
                    verdict = "compilation_syntax_error"
                    error_type = "Syntax/CompilationError"
                elif first_err:
                    verdict = "runtime_error"
                    error_type = first_err.splitlines()[-1][:60]
                else:
                    verdict = "incorrect_output"
                    error_type = "IncorrectOutput"

                details = [f"Test {tc.index}: {'PASS' if tc.passed else 'FAIL'}" for tc in suite.results]
                feedback = (
                    f"**Verified Execution — {verdict.replace('_', ' ').title()} "
                    f"({suite.passed_cases}/{suite.total_cases} passed).**\n\n"
                    + (f"**Error:**\n```\n{first_err[:400]}\n```\n\n" if first_err else "")
                    + f"**Hint to improve:** {question['hints'][0] if question.get('hints') else 'Trace your failing case step by step.'}"
                )
        else:
            # No executable test suite — label clearly as AI-based feedback only!
            verification_mode = "ai_feedback_only"
            exec_res = execute_code(raw_answer_str, language=lang, stdin_data="")
            if not exec_res.success and exec_res.error_type in ("SyntaxError", "IndentationError", "CompilationError"):
                verdict = "compilation_syntax_error"
                error_type = exec_res.error_type
                feedback = (
                    f"**AI-Based Feedback (Unverified — No Test Cases):** Syntax/Compilation issue detected.\n\n"
                    f"```\n{exec_res.stderr[:400]}\n```"
                )
            elif not exec_res.success and exec_res.stderr:
                verdict = "runtime_error"
                error_type = exec_res.error_type or "RuntimeError"
                feedback = (
                    f"**AI-Based Feedback (Unverified — No Test Cases):** Runtime error occurred.\n\n"
                    f"```\n{exec_res.stderr[:400]}\n```"
                )
            else:
                verdict = "logical_error"
                feedback = (
                    "**AI-Based Feedback Only (Not Verified by Automated Tests):**\n"
                    "No automated test cases were attached to this question. Compare your code against the criteria:\n\n"
                    f"- {question.get('evaluation_criteria', '')}"
                )

    # 4. Conceptual — AI evaluation (clearly labeled ai_feedback_only)
    else:
        verification_mode = "ai_feedback_only"
        answer_clean = raw_answer_str.strip()
        if len(answer_clean) < 10:
            is_correct = False
            verdict = "logical_error"
            error_type = "TooBrief"
            feedback = (
                "**AI-Based Feedback:** Your answer is a bit brief. Try explaining the core *why* and giving one example!"
            )
        elif ai_tutor.get_ai_mode() == "gemini":
            prompt = (
                f"Evaluate this student's Conceptual answer on {topic} ({difficulty}).\n"
                f"Question: {question.get('description', '')}\n"
                f"Reference answer: {expected}\n"
                f"Criteria: {question.get('evaluation_criteria', '')}\n"
                f"Student answer: {answer_clean}\n\n"
                "Return ONLY valid JSON: {\"is_correct\": bool, \"feedback\": \"warm teacher feedback explaining strengths, gaps, and revision tip\"}."
            )
            raw_ai = ai_tutor._call_gemini(prompt, system_instruction="Output strictly valid JSON only.")
            parsed_ai = None
            if raw_ai:
                try:
                    parsed_ai = json.loads(raw_ai.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip())
                except (json.JSONDecodeError, TypeError, ValueError):
                    parsed_ai = None
            if isinstance(parsed_ai, dict) and isinstance(parsed_ai.get("is_correct"), bool):
                is_correct = parsed_ai["is_correct"]
                verdict = "correct" if is_correct else "logical_error"
                error_type = "" if is_correct else "ConceptualGap"
                feedback = f"**AI-Based Feedback (Conceptual Review):**\n\n{parsed_ai.get('feedback', '')}"
            else:
                # Keyword fallback check
                crit_words = {w for w in _normalize_text(expected).split() if len(w) > 4}
                ans_words = set(_normalize_text(answer_clean).split())
                overlap = (len(crit_words & ans_words) / float(len(crit_words))) if crit_words else 0.5
                is_correct = overlap >= 0.35
                verdict = "correct" if is_correct else "logical_error"
                error_type = "" if is_correct else "ConceptualGap"
                feedback = (
                    "**AI-Based Feedback (Conceptual Review):**\n\n"
                    + ("Good understanding! " if is_correct else "Good start—try covering the missing key ideas. ")
                    + f"**Reference points:** {expected}"
                )
        else:
            crit_words = {w for w in _normalize_text(expected).split() if len(w) > 4}
            ans_words = set(_normalize_text(answer_clean).split())
            overlap = (len(crit_words & ans_words) / float(len(crit_words))) if crit_words else 0.5
            is_correct = overlap >= 0.35
            verdict = "correct" if is_correct else "logical_error"
            error_type = "" if is_correct else "ConceptualGap"
            feedback = (
                "**AI-Based Feedback (Offline Heuristic Review):**\n\n"
                + ("Nice explanation! " if is_correct else "Good start—compare your answer with these key points: ")
                + f"{expected}"
            )

    if persist:
        record_practice_history(
            student_id=student_id,
            question_ref=str(question.get("id", "unknown")),
            category=category,
            topic=topic,
            subtopic=subtopic,
            difficulty=difficulty,
            language=lang,
            is_correct=is_correct,
            verdict=verdict,
            verification_mode=verification_mode,
            error_type=error_type,
            submitted_answer=raw_answer_str,
            feedback_summary=feedback[:300],
            time_spent_seconds=time_spent_seconds,
            db_path=db_path,
        )

    return {
        "is_correct": is_correct,
        "verdict": verdict,
        "verification_mode": verification_mode,
        "error_type": error_type,
        "details": details,
        "feedback_markdown": feedback,
    }
