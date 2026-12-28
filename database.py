"""SQLite persistence layer for CodeMentor AI."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "codementor.db"


def get_db_path() -> Path:
    """Return the active SQLite database path."""
    env_path = os.environ.get("CODEMENTOR_DB_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def get_connection(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row factory and foreign keys enabled."""
    target = Path(db_path) if db_path is not None else get_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str | None = None) -> None:
    """Create all database tables if they do not exist and ensure a default student."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT DEFAULT '',
                learning_level TEXT NOT NULL DEFAULT 'Beginner',
                theme TEXT NOT NULL DEFAULT 'dark',
                daily_goal INTEGER NOT NULL DEFAULT 3,
                hint_preference TEXT NOT NULL DEFAULT 'Guided',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                sample_input TEXT NOT NULL,
                expected_output TEXT NOT NULL,
                topic TEXT NOT NULL,
                difficulty TEXT NOT NULL,
                starter_code TEXT NOT NULL,
                test_cases_json TEXT NOT NULL,
                hints_json TEXT NOT NULL,
                solution_code TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                question_id INTEGER NOT NULL,
                submitted_code TEXT NOT NULL,
                passed INTEGER NOT NULL DEFAULT 0,
                passed_cases INTEGER NOT NULL DEFAULT 0,
                total_cases INTEGER NOT NULL DEFAULT 0,
                error_message TEXT DEFAULT '',
                hints_used INTEGER NOT NULL DEFAULT 0,
                time_spent_seconds REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
                FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS learning_progress (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                question_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'not_started',
                best_code TEXT DEFAULT '',
                hints_used INTEGER NOT NULL DEFAULT 0,
                attempts_count INTEGER NOT NULL DEFAULT 0,
                time_spent_seconds REAL NOT NULL DEFAULT 0.0,
                last_attempted_at TEXT,
                solved_at TEXT,
                UNIQUE(student_id, question_id),
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
                FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS topic_performance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                topic TEXT NOT NULL,
                attempted_count INTEGER NOT NULL DEFAULT 0,
                solved_count INTEGER NOT NULL DEFAULT 0,
                mistake_count INTEGER NOT NULL DEFAULT 0,
                hints_used INTEGER NOT NULL DEFAULT 0,
                mastery_score REAL NOT NULL DEFAULT 0.0,
                updated_at TEXT NOT NULL,
                UNIQUE(student_id, topic),
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tutor_conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                question_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                message TEXT NOT NULL,
                hint_level INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
                FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS generated_questions (
                id TEXT PRIMARY KEY,
                student_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'Python',
                topic TEXT NOT NULL,
                subtopic TEXT DEFAULT '',
                difficulty TEXT NOT NULL,
                title TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'curated',
                created_at TEXT NOT NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS practice_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                question_ref TEXT NOT NULL,
                category TEXT NOT NULL,
                topic TEXT NOT NULL,
                subtopic TEXT DEFAULT '',
                difficulty TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'Python',
                is_correct INTEGER NOT NULL DEFAULT 0,
                verdict TEXT NOT NULL DEFAULT 'incorrect',
                verification_mode TEXT NOT NULL DEFAULT 'ai_feedback_only',
                error_type TEXT DEFAULT '',
                submitted_answer TEXT DEFAULT '',
                feedback_summary TEXT DEFAULT '',
                time_spent_seconds REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS question_bank (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                topic TEXT NOT NULL,
                subtopic TEXT NOT NULL DEFAULT '',
                difficulty TEXT NOT NULL,
                question_type TEXT NOT NULL,
                supported_languages_json TEXT NOT NULL DEFAULT '["Python"]',
                input_format TEXT NOT NULL DEFAULT '',
                output_format TEXT NOT NULL DEFAULT '',
                constraints_json TEXT NOT NULL DEFAULT '[]',
                sample_tests_json TEXT NOT NULL DEFAULT '[]',
                hidden_tests_json TEXT NOT NULL DEFAULT '[]',
                examples_json TEXT NOT NULL DEFAULT '[]',
                clarification TEXT NOT NULL DEFAULT '',
                quality_status TEXT NOT NULL DEFAULT 'Published',
                starter_code TEXT NOT NULL DEFAULT '',
                options_json TEXT NOT NULL DEFAULT '[]',
                correct_answer_json TEXT NOT NULL DEFAULT '""',
                solution_code TEXT NOT NULL DEFAULT '',
                explanation TEXT NOT NULL DEFAULT '',
                hints_json TEXT NOT NULL DEFAULT '[]',
                evaluation_criteria TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'CodeMentor AI Original',
                license TEXT NOT NULL DEFAULT 'CodeMentor-Original',
                fingerprint TEXT NOT NULL UNIQUE,
                legacy_question_id INTEGER,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_qb_topic ON question_bank(topic);
            CREATE INDEX IF NOT EXISTS idx_qb_difficulty ON question_bank(difficulty);
            CREATE INDEX IF NOT EXISTS idx_qb_type ON question_bank(question_type);
            CREATE INDEX IF NOT EXISTS idx_qb_title ON question_bank(title);

            CREATE TABLE IF NOT EXISTS bank_progress (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                problem_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'unsolved',
                attempts_count INTEGER NOT NULL DEFAULT 0,
                last_verdict TEXT NOT NULL DEFAULT '',
                best_answer TEXT NOT NULL DEFAULT '',
                last_attempted_at TEXT,
                solved_at TEXT,
                UNIQUE(student_id, problem_id),
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
                FOREIGN KEY (problem_id) REFERENCES question_bank(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS auth_tokens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                purpose TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS auth_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                session_token_hash TEXT NOT NULL UNIQUE,
                remember_me INTEGER NOT NULL DEFAULT 0,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS auth_rate_limits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bucket_key TEXT NOT NULL,
                action TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_auth_rl_lookup ON auth_rate_limits(bucket_key, action, created_at);

            CREATE TABLE IF NOT EXISTS student_memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                memory_key TEXT NOT NULL,
                memory_type TEXT NOT NULL,
                topic TEXT NOT NULL DEFAULT 'General',
                summary TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 0.7,
                status TEXT NOT NULL DEFAULT 'active',
                occurrence_count INTEGER NOT NULL DEFAULT 1,
                correct_streak INTEGER NOT NULL DEFAULT 0,
                source_chat_hash TEXT DEFAULT '',
                model_source TEXT DEFAULT 'rule_based',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_mem_student_status ON student_memories(student_id, status);
            CREATE INDEX IF NOT EXISTS idx_mem_student_key ON student_memories(student_id, memory_key);
            CREATE INDEX IF NOT EXISTS idx_mem_student_topic ON student_memories(student_id, topic);

            CREATE TABLE IF NOT EXISTS memory_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                memory_id INTEGER,
                student_id INTEGER NOT NULL,
                memory_key TEXT NOT NULL,
                action TEXT NOT NULL,
                old_value_json TEXT NOT NULL DEFAULT '{}',
                new_value_json TEXT NOT NULL DEFAULT '{}',
                reason TEXT DEFAULT '',
                actor TEXT NOT NULL DEFAULT 'system',
                created_at TEXT NOT NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_mem_hist_student ON memory_history(student_id, created_at);

            CREATE TABLE IF NOT EXISTS memory_tombstones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                memory_key TEXT NOT NULL,
                source_chat_hash TEXT DEFAULT '',
                deleted_at TEXT NOT NULL,
                reason TEXT DEFAULT '',
                UNIQUE(student_id, memory_key),
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS processed_memory_chats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                chat_hash TEXT NOT NULL,
                processed_at TEXT NOT NULL,
                UNIQUE(student_id, chat_hash),
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );
            """
        )

        # Safe additive migrations for authentication columns on students
        st_cols = {r[1] for r in conn.execute("PRAGMA table_info(students)").fetchall()}
        if "password_hash" not in st_cols:
            conn.execute("ALTER TABLE students ADD COLUMN password_hash TEXT NOT NULL DEFAULT ''")
        if "is_email_verified" not in st_cols:
            conn.execute("ALTER TABLE students ADD COLUMN is_email_verified INTEGER NOT NULL DEFAULT 0")
        if "failed_login_attempts" not in st_cols:
            conn.execute("ALTER TABLE students ADD COLUMN failed_login_attempts INTEGER NOT NULL DEFAULT 0")
        if "locked_until" not in st_cols:
            conn.execute("ALTER TABLE students ADD COLUMN locked_until TEXT")

        # Unique index for non-empty lowercase emails (preserves legacy empty emails if any)
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_students_email_unique "
            "ON students(LOWER(email)) WHERE email != ''"
        )

        # Safe additive migrations for existing question_bank tables
        qb_cols = {r[1] for r in conn.execute("PRAGMA table_info(question_bank)").fetchall()}
        if "examples_json" not in qb_cols:
            conn.execute("ALTER TABLE question_bank ADD COLUMN examples_json TEXT NOT NULL DEFAULT '[]'")
        if "clarification" not in qb_cols:
            conn.execute("ALTER TABLE question_bank ADD COLUMN clarification TEXT NOT NULL DEFAULT ''")
        if "quality_status" not in qb_cols:
            conn.execute("ALTER TABLE question_bank ADD COLUMN quality_status TEXT NOT NULL DEFAULT 'Published'")

        row = conn.execute("SELECT id FROM students LIMIT 1").fetchone()
        if row is None:
            now = _utc_now()
            conn.execute(
                """
                INSERT INTO students (name, email, learning_level, theme, daily_goal, hint_preference, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ("Alex Learner", "alex@codementor.local", "Beginner", "dark", 3, "Guided", now, now),
            )


def seed_questions(questions: list[dict[str, Any]], db_path: Path | str | None = None) -> None:
    """Insert or update the question bank in SQLite."""
    now = _utc_now()
    with get_connection(db_path) as conn:
        for q in questions:
            conn.execute(
                """
                INSERT INTO questions (
                    id, title, description, sample_input, expected_output,
                    topic, difficulty, starter_code, test_cases_json,
                    hints_json, solution_code, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    description = excluded.description,
                    sample_input = excluded.sample_input,
                    expected_output = excluded.expected_output,
                    topic = excluded.topic,
                    difficulty = excluded.difficulty,
                    starter_code = excluded.starter_code,
                    test_cases_json = excluded.test_cases_json,
                    hints_json = excluded.hints_json,
                    solution_code = excluded.solution_code
                """,
                (
                    q["id"],
                    q["title"],
                    q["description"],
                    q["sample_input"],
                    q["expected_output"],
                    q["topic"],
                    q["difficulty"],
                    q["starter_code"],
                    json.dumps(q["test_cases"]),
                    json.dumps(q["hints"]),
                    q["solution_code"],
                    now,
                ),
            )


def _deserialize_question(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["test_cases"] = json.loads(data.pop("test_cases_json"))
    data["hints"] = json.loads(data.pop("hints_json"))
    return data


def get_student(student_id: int = 1, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Fetch a student profile by ID."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
        return dict(row) if row else None


def update_student(
    student_id: int,
    *,
    name: str | None = None,
    email: str | None = None,
    learning_level: str | None = None,
    theme: str | None = None,
    daily_goal: int | None = None,
    hint_preference: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Update fields on the student profile."""
    fields: list[str] = []
    values: list[Any] = []
    for col, val in [
        ("name", name),
        ("email", email),
        ("learning_level", learning_level),
        ("theme", theme),
        ("daily_goal", daily_goal),
        ("hint_preference", hint_preference),
    ]:
        if val is not None:
            fields.append(f"{col} = ?")
            values.append(val)
    if not fields:
        return get_student(student_id, db_path)
    fields.append("updated_at = ?")
    values.append(_utc_now())
    values.append(student_id)
    with get_connection(db_path) as conn:
        conn.execute(f"UPDATE students SET {', '.join(fields)} WHERE id = ?", values)
    return get_student(student_id, db_path)


def get_questions(
    *,
    topic: str | None = None,
    difficulty: str | None = None,
    search: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return questions filtered by topic, difficulty, and search query."""
    query = "SELECT * FROM questions WHERE 1=1"
    params: list[Any] = []
    if topic and topic != "All":
        query += " AND topic = ?"
        params.append(topic)
    if difficulty and difficulty != "All":
        query += " AND difficulty = ?"
        params.append(difficulty)
    if search:
        query += " AND (LOWER(title) LIKE ? OR LOWER(description) LIKE ?)"
        like = f"%{search.strip().lower()}%"
        params.extend([like, like])
    query += " ORDER BY id ASC"
    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [_deserialize_question(r) for r in rows]


def get_question_by_id(question_id: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Return a single question by ID."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
        return _deserialize_question(row) if row else None


def _recompute_topic_performance(conn: sqlite3.Connection, student_id: int, topic: str) -> None:
    """Recompute topic_performance row from actual attempts and learning_progress."""
    row = conn.execute(
        """
        SELECT
            COUNT(lp.id) AS attempted_count,
            COALESCE(SUM(CASE WHEN lp.status = 'solved' THEN 1 ELSE 0 END), 0) AS solved_count,
            COALESCE(SUM(lp.hints_used), 0) AS hints_used
        FROM learning_progress lp
        JOIN questions q ON q.id = lp.question_id
        WHERE lp.student_id = ? AND q.topic = ?
        """,
        (student_id, topic),
    ).fetchone()

    mistake_row = conn.execute(
        """
        SELECT COUNT(a.id) AS mistake_count
        FROM attempts a
        JOIN questions q ON q.id = a.question_id
        WHERE a.student_id = ? AND q.topic = ? AND a.passed = 0
        """,
        (student_id, topic),
    ).fetchone()

    attempted = int(row["attempted_count"] or 0)
    solved = int(row["solved_count"] or 0)
    hints_used = int(row["hints_used"] or 0)
    mistakes = int(mistake_row["mistake_count"] or 0)

    if attempted > 0:
        solve_ratio = (solved / attempted) * 100.0
        hint_penalty = min(hints_used * 3.0, 20.0)
        mistake_penalty = min(mistakes * 2.0, 20.0)
        mastery = max(0.0, min(100.0, round(solve_ratio - hint_penalty * 0.4 - mistake_penalty * 0.3, 1)))
    else:
        mastery = 0.0

    now = _utc_now()
    conn.execute(
        """
        INSERT INTO topic_performance (
            student_id, topic, attempted_count, solved_count,
            mistake_count, hints_used, mastery_score, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(student_id, topic) DO UPDATE SET
            attempted_count = excluded.attempted_count,
            solved_count = excluded.solved_count,
            mistake_count = excluded.mistake_count,
            hints_used = excluded.hints_used,
            mastery_score = excluded.mastery_score,
            updated_at = excluded.updated_at
        """,
        (student_id, topic, attempted, solved, mistakes, hints_used, mastery, now),
    )


def record_attempt(
    *,
    student_id: int,
    question_id: int,
    submitted_code: str,
    passed: bool,
    passed_cases: int,
    total_cases: int,
    error_message: str = "",
    hints_used: int = 0,
    time_spent_seconds: float = 0.0,
    db_path: Path | str | None = None,
) -> None:
    """Record a submission attempt and update learning progress and topic mastery."""
    now = _utc_now()
    with get_connection(db_path) as conn:
        q_row = conn.execute("SELECT topic FROM questions WHERE id = ?", (question_id,)).fetchone()
        if q_row is None:
            raise ValueError(f"Question {question_id} does not exist.")
        topic = q_row["topic"]

        conn.execute(
            """
            INSERT INTO attempts (
                student_id, question_id, submitted_code, passed,
                passed_cases, total_cases, error_message, hints_used,
                time_spent_seconds, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                student_id,
                question_id,
                submitted_code,
                1 if passed else 0,
                passed_cases,
                total_cases,
                error_message,
                hints_used,
                round(time_spent_seconds, 2),
                now,
            ),
        )

        existing = conn.execute(
            "SELECT * FROM learning_progress WHERE student_id = ? AND question_id = ?",
            (student_id, question_id),
        ).fetchone()

        if existing is None:
            status = "solved" if passed else "in_progress"
            solved_at = now if passed else None
            conn.execute(
                """
                INSERT INTO learning_progress (
                    student_id, question_id, status, best_code,
                    hints_used, attempts_count, time_spent_seconds,
                    last_attempted_at, solved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    student_id,
                    question_id,
                    status,
                    submitted_code,
                    hints_used,
                    1,
                    round(time_spent_seconds, 2),
                    now,
                    solved_at,
                ),
            )
        else:
            new_status = "solved" if (existing["status"] == "solved" or passed) else "in_progress"
            solved_at = existing["solved_at"] or (now if passed else None)
            best_code = submitted_code if (passed or existing["status"] != "solved") else existing["best_code"]
            total_hints = max(int(existing["hints_used"]), hints_used)
            total_time = round(float(existing["time_spent_seconds"]) + time_spent_seconds, 2)
            conn.execute(
                """
                UPDATE learning_progress
                SET status = ?,
                    best_code = ?,
                    hints_used = ?,
                    attempts_count = attempts_count + 1,
                    time_spent_seconds = ?,
                    last_attempted_at = ?,
                    solved_at = ?
                WHERE student_id = ? AND question_id = ?
                """,
                (
                    new_status,
                    best_code,
                    total_hints,
                    total_time,
                    now,
                    solved_at,
                    student_id,
                    question_id,
                ),
            )

        _recompute_topic_performance(conn, student_id, topic)

        # Update student's learning level automatically based on solved count
        solved_total = conn.execute(
            "SELECT COUNT(*) AS cnt FROM learning_progress WHERE student_id = ? AND status = 'solved'",
            (student_id,),
        ).fetchone()["cnt"]
        if solved_total >= 25:
            new_level = "Advanced"
        elif solved_total >= 10:
            new_level = "Intermediate"
        else:
            new_level = "Beginner"
        conn.execute(
            "UPDATE students SET learning_level = ?, updated_at = ? WHERE id = ?",
            (new_level, now, student_id),
        )


def get_learning_progress(student_id: int = 1, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    """Return progress joined with question metadata."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                q.id AS question_id,
                q.title,
                q.topic,
                q.difficulty,
                COALESCE(lp.status, 'not_started') AS status,
                COALESCE(lp.hints_used, 0) AS hints_used,
                COALESCE(lp.attempts_count, 0) AS attempts_count,
                COALESCE(lp.time_spent_seconds, 0.0) AS time_spent_seconds,
                lp.last_attempted_at,
                lp.solved_at
            FROM questions q
            LEFT JOIN learning_progress lp
                ON lp.question_id = q.id AND lp.student_id = ?
            ORDER BY q.id ASC
            """,
            (student_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_topic_performance(student_id: int = 1, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    """Return topic-wise performance metrics from the database."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT * FROM topic_performance
            WHERE student_id = ?
            ORDER BY mastery_score ASC, topic ASC
            """,
            (student_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_recent_activity(
    student_id: int = 1, limit: int = 10, db_path: Path | str | None = None
) -> list[dict[str, Any]]:
    """Return recent submission attempts with question details."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                a.id,
                a.question_id,
                q.title AS question_title,
                q.topic,
                q.difficulty,
                a.passed,
                a.passed_cases,
                a.total_cases,
                a.hints_used,
                a.time_spent_seconds,
                a.created_at
            FROM attempts a
            JOIN questions q ON q.id = a.question_id
            WHERE a.student_id = ?
            ORDER BY a.id DESC
            LIMIT ?
            """,
            (student_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_attempt_dates(student_id: int = 1, db_path: Path | str | None = None) -> list[str]:
    """Return distinct UTC dates (YYYY-MM-DD) on which the student made attempts."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT DATE(created_at) AS attempt_date
            FROM attempts
            WHERE student_id = ?
            ORDER BY attempt_date DESC
            """,
            (student_id,),
        ).fetchall()
        return [str(r["attempt_date"]) for r in rows if r["attempt_date"]]


def get_code_lines_written(student_id: int = 1, db_path: Path | str | None = None) -> int:
    """Return total non-empty lines of code submitted across all attempts."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT submitted_code FROM attempts WHERE student_id = ?",
            (student_id,),
        ).fetchall()
        total = 0
        for r in rows:
            code = r["submitted_code"] or ""
            total += sum(1 for ln in code.splitlines() if ln.strip())
        return total


def add_tutor_message(
    student_id: int,
    question_id: int,
    role: str,
    message: str,
    hint_level: int = 0,
    db_path: Path | str | None = None,
) -> None:
    """Persist a tutor chat message."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO tutor_conversations (student_id, question_id, role, message, hint_level, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (student_id, question_id, role, message, hint_level, _utc_now()),
        )


def get_tutor_messages(
    student_id: int, question_id: int, db_path: Path | str | None = None
) -> list[dict[str, Any]]:
    """Retrieve tutor conversation history for a student and question."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, role, message, hint_level, created_at
            FROM tutor_conversations
            WHERE student_id = ? AND question_id = ?
            ORDER BY id ASC
            """,
            (student_id, question_id),
        ).fetchall()
        return [dict(r) for r in rows]


def clear_tutor_messages(
    student_id: int, question_id: int, db_path: Path | str | None = None
) -> None:
    """Clear tutor conversation history for a specific question."""
    with get_connection(db_path) as conn:
        conn.execute(
            "DELETE FROM tutor_conversations WHERE student_id = ? AND question_id = ?",
            (student_id, question_id),
        )


def reset_student_progress(student_id: int = 1, db_path: Path | str | None = None) -> None:
    """Reset all attempts, progress, topic performance, tutor messages, and practice history."""
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM attempts WHERE student_id = ?", (student_id,))
        conn.execute("DELETE FROM learning_progress WHERE student_id = ?", (student_id,))
        conn.execute("DELETE FROM topic_performance WHERE student_id = ?", (student_id,))
        conn.execute("DELETE FROM tutor_conversations WHERE student_id = ?", (student_id,))
        conn.execute("DELETE FROM generated_questions WHERE student_id = ?", (student_id,))
        conn.execute("DELETE FROM practice_history WHERE student_id = ?", (student_id,))
        conn.execute(
            "UPDATE students SET learning_level = 'Beginner', updated_at = ? WHERE id = ?",
            (_utc_now(), student_id),
        )


def save_generated_question(
    question: dict[str, Any],
    student_id: int = 1,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Persist a validated dynamically generated question."""
    now = _utc_now()
    qid = str(question["id"])
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO generated_questions (
                id, student_id, category, language, topic, subtopic,
                difficulty, title, fingerprint, payload_json, source, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                payload_json = excluded.payload_json,
                source = excluded.source
            """,
            (
                qid,
                student_id,
                str(question.get("category", "Coding")),
                str(question.get("language", "Python")),
                str(question.get("topic", "Variables")),
                str(question.get("subtopic", "")),
                str(question.get("difficulty", "Beginner")),
                str(question.get("title", "Untitled Challenge")),
                str(question.get("fingerprint", "")),
                json.dumps(question),
                str(question.get("source", "curated")),
                now,
            ),
        )
    saved = dict(question)
    saved["created_at"] = now
    return saved


def get_generated_questions(
    student_id: int = 1,
    *,
    category: str | None = None,
    topic: str | None = None,
    difficulty: str | None = None,
    language: str | None = None,
    limit: int = 50,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Fetch stored dynamically generated questions with optional filters."""
    query = "SELECT payload_json, created_at, source FROM generated_questions WHERE student_id = ?"
    params: list[Any] = [student_id]
    if category and category != "All":
        query += " AND category = ?"
        params.append(category)
    if topic and topic != "All":
        query += " AND topic = ?"
        params.append(topic)
    if difficulty and difficulty != "All":
        query += " AND difficulty = ?"
        params.append(difficulty)
    if language and language != "All":
        query += " AND language = ?"
        params.append(language)
    query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    params.append(limit)
    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
    results: list[dict[str, Any]] = []
    for r in rows:
        item = json.loads(r["payload_json"])
        item["created_at"] = r["created_at"]
        item["source"] = r["source"]
        results.append(item)
    return results


def get_seen_question_history(
    student_id: int = 1,
    db_path: Path | str | None = None,
) -> list[dict[str, str]]:
    """Return titles and fingerprints of previously generated and attempted questions to prevent repeats."""
    seen: list[dict[str, str]] = []
    with get_connection(db_path) as conn:
        gen_rows = conn.execute(
            "SELECT id, title, topic, category, fingerprint FROM generated_questions WHERE student_id = ?",
            (student_id,),
        ).fetchall()
        for r in gen_rows:
            seen.append(
                {
                    "id": str(r["id"]),
                    "title": str(r["title"]),
                    "topic": str(r["topic"]),
                    "category": str(r["category"]),
                    "fingerprint": str(r["fingerprint"]),
                }
            )
        att_rows = conn.execute(
            """
            SELECT DISTINCT q.id, q.title, q.topic
            FROM attempts a
            JOIN questions q ON q.id = a.question_id
            WHERE a.student_id = ?
            """,
            (student_id,),
        ).fetchall()
        for r in att_rows:
            seen.append(
                {
                    "id": f"bank_{r['id']}",
                    "title": str(r["title"]),
                    "topic": str(r["topic"]),
                    "category": "Coding",
                    "fingerprint": str(r["title"]).strip().lower(),
                }
            )
    return seen


def record_practice_history(
    *,
    student_id: int,
    question_ref: str,
    category: str,
    topic: str,
    difficulty: str,
    language: str = "Python",
    subtopic: str = "",
    is_correct: bool = False,
    verdict: str = "incorrect",
    verification_mode: str = "ai_feedback_only",
    error_type: str = "",
    submitted_answer: str = "",
    feedback_summary: str = "",
    time_spent_seconds: float = 0.0,
    db_path: Path | str | None = None,
) -> None:
    """Record an evaluated attempt across any question category."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO practice_history (
                student_id, question_ref, category, topic, subtopic, difficulty,
                language, is_correct, verdict, verification_mode, error_type,
                submitted_answer, feedback_summary, time_spent_seconds, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                student_id,
                str(question_ref),
                category,
                topic,
                subtopic,
                difficulty,
                language,
                1 if is_correct else 0,
                verdict,
                verification_mode,
                error_type,
                submitted_answer[:4000],
                feedback_summary[:1000],
                round(float(time_spent_seconds), 2),
                _utc_now(),
            ),
        )


def get_practice_history(
    student_id: int = 1,
    *,
    limit: int = 50,
    topic: str | None = None,
    category: str | None = None,
    difficulty: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return recent evaluated practice history rows."""
    query = "SELECT * FROM practice_history WHERE student_id = ?"
    params: list[Any] = [student_id]
    if topic and topic != "All":
        query += " AND topic = ?"
        params.append(topic)
    if category and category != "All":
        query += " AND category = ?"
        params.append(category)
    if difficulty and difficulty != "All":
        query += " AND difficulty = ?"
        params.append(difficulty)
    query += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_practice_analytics(
    student_id: int = 1,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Compute combined accuracy, topic-wise, difficulty-wise, and mistake analytics from real SQLite records."""
    with get_connection(db_path) as conn:
        # Combine attempts (predefined bank) + practice_history (dynamic/all categories)
        att_rows = conn.execute(
            """
            SELECT q.topic, q.difficulty, a.passed AS is_correct, a.error_message, a.time_spent_seconds, a.created_at, 'Coding' AS category
            FROM attempts a
            JOIN questions q ON q.id = a.question_id
            WHERE a.student_id = ?
            """,
            (student_id,),
        ).fetchall()
        ph_rows = conn.execute(
            """
            SELECT topic, difficulty, is_correct, error_type AS error_message, time_spent_seconds, created_at, category
            FROM practice_history
            WHERE student_id = ?
            """,
            (student_id,),
        ).fetchall()

    combined = [dict(r) for r in att_rows] + [dict(r) for r in ph_rows]
    combined.sort(key=lambda r: str(r.get("created_at", "")))

    total_attempted = len(combined)
    total_correct = sum(1 for r in combined if int(r.get("is_correct") or 0) == 1)
    total_incorrect = total_attempted - total_correct
    overall_accuracy = round((total_correct / total_attempted) * 100.0, 1) if total_attempted else 0.0
    avg_time = round(
        sum(float(r.get("time_spent_seconds") or 0.0) for r in combined) / total_attempted, 1
    ) if total_attempted else 0.0

    by_topic: dict[str, dict[str, Any]] = {}
    by_diff: dict[str, dict[str, Any]] = {
        "Beginner": {"attempted": 0, "correct": 0, "incorrect": 0, "accuracy": 0.0},
        "Intermediate": {"attempted": 0, "correct": 0, "incorrect": 0, "accuracy": 0.0},
        "Advanced": {"attempted": 0, "correct": 0, "incorrect": 0, "accuracy": 0.0},
    }
    by_cat: dict[str, dict[str, Any]] = {}
    repeated_mistakes: dict[str, int] = {}

    for r in combined:
        t = str(r.get("topic") or "General")
        d = str(r.get("difficulty") or "Beginner")
        c = str(r.get("category") or "Coding")
        ok = int(r.get("is_correct") or 0) == 1

        t_bucket = by_topic.setdefault(
            t, {"topic": t, "attempted": 0, "correct": 0, "incorrect": 0, "accuracy": 0.0, "total_time": 0.0}
        )
        t_bucket["attempted"] += 1
        t_bucket["total_time"] += float(r.get("time_spent_seconds") or 0.0)
        if ok:
            t_bucket["correct"] += 1
        else:
            t_bucket["incorrect"] += 1

        d_bucket = by_diff.setdefault(d, {"attempted": 0, "correct": 0, "incorrect": 0, "accuracy": 0.0})
        d_bucket["attempted"] += 1
        if ok:
            d_bucket["correct"] += 1
        else:
            d_bucket["incorrect"] += 1

        c_bucket = by_cat.setdefault(c, {"attempted": 0, "correct": 0, "incorrect": 0, "accuracy": 0.0})
        c_bucket["attempted"] += 1
        if ok:
            c_bucket["correct"] += 1
        else:
            c_bucket["incorrect"] += 1

        if not ok:
            err = str(r.get("error_message") or "").strip()
            if err:
                key = err.splitlines()[-1][:60]
                repeated_mistakes[key] = repeated_mistakes.get(key, 0) + 1

    for bucket in list(by_topic.values()) + list(by_diff.values()) + list(by_cat.values()):
        att = bucket["attempted"]
        bucket["accuracy"] = round((bucket["correct"] / att) * 100.0, 1) if att else 0.0

    top_mistakes = sorted(repeated_mistakes.items(), key=lambda kv: kv[1], reverse=True)[:5]

    return {
        "total_attempted": total_attempted,
        "total_correct": total_correct,
        "total_incorrect": total_incorrect,
        "overall_accuracy": overall_accuracy,
        "avg_time_seconds": avg_time,
        "by_topic": sorted(by_topic.values(), key=lambda r: (r["accuracy"], -r["incorrect"])),
        "by_difficulty": by_diff,
        "by_category": by_cat,
        "recent_outcomes": [int(r.get("is_correct") or 0) == 1 for r in combined[-10:]],
        "repeated_mistakes": [{"error": k, "count": v} for k, v in top_mistakes],
    }


# ==================== SCALABLE PRELOADED QUESTION BANK QUERIES ====================

def bulk_insert_question_bank(
    items: list[dict[str, Any]],
    *,
    update_existing: bool = False,
    db_path: Path | str | None = None,
) -> tuple[int, int]:
    """Batch-insert validated question_bank items idempotently using executemany.

    When update_existing=True, refreshes metadata/descriptions on matching IDs
    without deleting bank_progress or student attempts.
    Returns `(inserted_count, skipped_duplicate_count)`.
    """
    if not items:
        return 0, 0
    now = _utc_now()
    with get_connection(db_path) as conn:
        before = conn.execute("SELECT COUNT(*) FROM question_bank").fetchone()[0]
        rows = [
            (
                str(it["id"]),
                str(it["title"]),
                str(it["description"]),
                str(it["topic"]),
                str(it.get("subtopic", "")),
                str(it["difficulty"]),
                str(it["question_type"]),
                json.dumps(it.get("supported_languages", ["Python"])),
                str(it.get("input_format", "")),
                str(it.get("output_format", "")),
                json.dumps(it.get("constraints", [])),
                json.dumps(it.get("sample_tests", [])),
                json.dumps(it.get("hidden_tests", [])),
                json.dumps(it.get("examples", [])),
                str(it.get("clarification", "")),
                str(it.get("quality_status", "Published")),
                str(it.get("starter_code", "")),
                json.dumps(it.get("options", [])),
                json.dumps(it.get("correct_answer", "")),
                str(it.get("solution_code", "")),
                str(it.get("explanation", "")),
                json.dumps(it.get("hints", [])),
                str(it.get("evaluation_criteria", "")),
                str(it.get("source", "CodeMentor AI Original")),
                str(it.get("license", "CodeMentor-Original")),
                str(it["fingerprint"]),
                it.get("legacy_question_id"),
                now,
            )
            for it in items
        ]
        sql = (
            """
            INSERT INTO question_bank (
                id, title, description, topic, subtopic, difficulty, question_type,
                supported_languages_json, input_format, output_format, constraints_json,
                sample_tests_json, hidden_tests_json, examples_json, clarification, quality_status,
                starter_code, options_json, correct_answer_json, solution_code, explanation,
                hints_json, evaluation_criteria, source, license, fingerprint, legacy_question_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                description = excluded.description,
                topic = excluded.topic,
                subtopic = excluded.subtopic,
                difficulty = excluded.difficulty,
                question_type = excluded.question_type,
                supported_languages_json = excluded.supported_languages_json,
                input_format = excluded.input_format,
                output_format = excluded.output_format,
                constraints_json = excluded.constraints_json,
                sample_tests_json = excluded.sample_tests_json,
                hidden_tests_json = excluded.hidden_tests_json,
                examples_json = excluded.examples_json,
                clarification = excluded.clarification,
                quality_status = excluded.quality_status,
                starter_code = excluded.starter_code,
                options_json = excluded.options_json,
                correct_answer_json = excluded.correct_answer_json,
                solution_code = excluded.solution_code,
                explanation = excluded.explanation,
                hints_json = excluded.hints_json,
                evaluation_criteria = excluded.evaluation_criteria,
                source = excluded.source,
                license = excluded.license
            """
            if update_existing
            else """
            INSERT OR IGNORE INTO question_bank (
                id, title, description, topic, subtopic, difficulty, question_type,
                supported_languages_json, input_format, output_format, constraints_json,
                sample_tests_json, hidden_tests_json, examples_json, clarification, quality_status,
                starter_code, options_json, correct_answer_json, solution_code, explanation,
                hints_json, evaluation_criteria, source, license, fingerprint, legacy_question_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """
        )
        conn.executemany(sql, rows)
        after = conn.execute("SELECT COUNT(*) FROM question_bank").fetchone()[0]
    inserted = int(after) - int(before)
    skipped = len(items) - inserted
    return inserted, skipped


def get_question_bank_counts(
    student_id: int = 1,
    *,
    include_drafts: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Return fast SQL-aggregated counts by topic, difficulty, question_type, quality_status, and student status."""
    vis = "1=1" if include_drafts else "quality_status IN ('Validated', 'Published')"
    with get_connection(db_path) as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM question_bank WHERE {vis}").fetchone()[0])
        total_all = int(conn.execute("SELECT COUNT(*) FROM question_bank").fetchone()[0])
        by_quality = {
            r["quality_status"]: int(r["cnt"])
            for r in conn.execute("SELECT quality_status, COUNT(*) AS cnt FROM question_bank GROUP BY quality_status").fetchall()
        }
        by_diff = {
            r["difficulty"]: int(r["cnt"])
            for r in conn.execute(f"SELECT difficulty, COUNT(*) AS cnt FROM question_bank WHERE {vis} GROUP BY difficulty").fetchall()
        }
        by_type = {
            r["question_type"]: int(r["cnt"])
            for r in conn.execute(f"SELECT question_type, COUNT(*) AS cnt FROM question_bank WHERE {vis} GROUP BY question_type ORDER BY cnt DESC").fetchall()
        }
        by_topic = {
            r["topic"]: int(r["cnt"])
            for r in conn.execute(f"SELECT topic, COUNT(*) AS cnt FROM question_bank WHERE {vis} GROUP BY topic ORDER BY topic ASC").fetchall()
        }
        status_rows = conn.execute(
            """
            SELECT
                COUNT(DISTINCT CASE WHEN status = 'solved' THEN pid END) AS solved_cnt,
                COUNT(DISTINCT CASE WHEN status = 'attempted' THEN pid END) AS attempted_cnt
            FROM (
                SELECT bp.problem_id AS pid, bp.status AS status
                FROM bank_progress bp
                JOIN question_bank qb ON qb.id = bp.problem_id
                WHERE bp.student_id = ? AND qb.quality_status IN ('Validated', 'Published')
                UNION
                SELECT qb.id AS pid,
                       CASE WHEN lp.status = 'solved' THEN 'solved' ELSE 'attempted' END AS status
                FROM learning_progress lp
                JOIN question_bank qb ON qb.legacy_question_id = lp.question_id
                WHERE lp.student_id = ? AND lp.status IN ('solved', 'in_progress')
                  AND qb.quality_status IN ('Validated', 'Published')
            )
            """,
            (student_id, student_id),
        ).fetchone()
    solved = int(status_rows["solved_cnt"] or 0)
    attempted = int(status_rows["attempted_cnt"] or 0)
    return {
        "total": total,
        "total_all": total_all,
        "by_quality": by_quality,
        "by_difficulty": by_diff,
        "by_type": by_type,
        "by_topic": by_topic,
        "solved": solved,
        "attempted": attempted,
        "unsolved": max(0, total - solved),
    }


def query_question_bank(
    student_id: int = 1,
    *,
    topic: str | None = None,
    difficulty: str | None = None,
    question_type: str | None = None,
    status: str | None = None,
    search: str | None = None,
    sort_by: str = "id",
    page: int = 1,
    page_size: int = 20,
    include_drafts: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Paginated, public-safe query over question_bank.

    SECURITY: Never returns hidden_tests_json, correct_answer_json, or solution_code.
    VISIBILITY: Excludes Draft questions unless include_drafts=True.
    """
    where = ["1=1"] if include_drafts else ["qb.quality_status IN ('Validated', 'Published')"]
    params: list[Any] = [student_id, student_id]
    if topic and topic != "All":
        where.append("qb.topic = ?")
        params.append(topic)
    if difficulty and difficulty != "All":
        where.append("qb.difficulty = ?")
        params.append(difficulty)
    if question_type and question_type != "All":
        where.append("qb.question_type = ?")
        params.append(question_type)
    if search and search.strip():
        like = f"%{search.strip().lower()}%"
        where.append("(LOWER(qb.title) LIKE ? OR LOWER(qb.description) LIKE ? OR LOWER(qb.subtopic) LIKE ?)")
        params.extend([like, like, like])
    eff_status = (
        "CASE WHEN bp.status = 'solved' OR lp.status = 'solved' THEN 'solved' "
        "WHEN bp.status = 'attempted' OR lp.status = 'in_progress' THEN 'attempted' "
        "ELSE 'unsolved' END"
    )
    if status and status != "All":
        st_low = status.lower()
        if st_low == "solved":
            where.append(f"({eff_status}) = 'solved'")
        elif st_low == "attempted":
            where.append(f"({eff_status}) IN ('attempted', 'solved')")
        elif st_low == "unsolved":
            where.append(f"({eff_status}) != 'solved'")

    order_map = {
        "id": "CASE WHEN qb.id LIKE 'CM-LEG-%' THEN 0 ELSE 1 END ASC, qb.id ASC",
        "title": "qb.title ASC",
        "topic": "qb.topic ASC, qb.title ASC",
        "difficulty": "CASE qb.difficulty WHEN 'Easy' THEN 1 WHEN 'Medium' THEN 2 WHEN 'Hard' THEN 3 ELSE 4 END ASC, qb.id ASC",
        "type": "qb.question_type ASC, qb.id ASC",
    }
    order_sql = order_map.get(sort_by, "qb.id ASC")
    where_sql = " AND ".join(where)
    safe_page_size = max(1, min(100, int(page_size)))
    safe_page = max(1, int(page))
    offset = (safe_page - 1) * safe_page_size

    with get_connection(db_path) as conn:
        total_matches = int(
            conn.execute(
                f"""
                SELECT COUNT(*)
                FROM question_bank qb
                LEFT JOIN bank_progress bp ON bp.problem_id = qb.id AND bp.student_id = ?
                LEFT JOIN learning_progress lp ON lp.question_id = qb.legacy_question_id AND lp.student_id = ?
                WHERE {where_sql}
                """,
                params,
            ).fetchone()[0]
        )
        rows = conn.execute(
            f"""
            SELECT
                qb.id, qb.title, qb.topic, qb.subtopic, qb.difficulty, qb.question_type,
                qb.supported_languages_json, qb.source, qb.license, qb.legacy_question_id,
                {eff_status} AS status,
                MAX(COALESCE(bp.attempts_count, 0), COALESCE(lp.attempts_count, 0)) AS attempts_count
            FROM question_bank qb
            LEFT JOIN bank_progress bp ON bp.problem_id = qb.id AND bp.student_id = ?
            LEFT JOIN learning_progress lp ON lp.question_id = qb.legacy_question_id AND lp.student_id = ?
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            params + [safe_page_size, offset],
        ).fetchall()

    items = []
    for r in rows:
        d = dict(r)
        d["supported_languages"] = json.loads(d.pop("supported_languages_json"))
        items.append(d)

    total_pages = max(1, (total_matches + safe_page_size - 1) // safe_page_size)
    return {
        "items": items,
        "total": total_matches,
        "page": safe_page,
        "page_size": safe_page_size,
        "total_pages": total_pages,
    }


def get_public_bank_problem(
    problem_id: str,
    student_id: int = 1,
    *,
    include_drafts: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Return a public-safe view of a single problem (NO hidden tests, NO solution, NO correct answer)."""
    vis = "" if include_drafts else "AND qb.quality_status IN ('Validated', 'Published')"
    with get_connection(db_path) as conn:
        row = conn.execute(
            f"""
            SELECT
                qb.id, qb.title, qb.description, qb.topic, qb.subtopic, qb.difficulty,
                qb.question_type, qb.supported_languages_json, qb.input_format, qb.output_format,
                qb.constraints_json, qb.sample_tests_json, qb.examples_json, qb.clarification,
                qb.quality_status, qb.starter_code, qb.options_json,
                qb.hints_json, qb.evaluation_criteria, qb.source, qb.license, qb.legacy_question_id,
                CASE WHEN bp.status = 'solved' OR lp.status = 'solved' THEN 'solved'
                     WHEN bp.status = 'attempted' OR lp.status = 'in_progress' THEN 'attempted'
                     ELSE 'unsolved' END AS status,
                MAX(COALESCE(bp.attempts_count, 0), COALESCE(lp.attempts_count, 0)) AS attempts_count
            FROM question_bank qb
            LEFT JOIN bank_progress bp ON bp.problem_id = qb.id AND bp.student_id = ?
            LEFT JOIN learning_progress lp ON lp.question_id = qb.legacy_question_id AND lp.student_id = ?
            WHERE qb.id = ? {vis}
            """,
            (student_id, student_id, str(problem_id)),
        ).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["supported_languages"] = json.loads(data.pop("supported_languages_json"))
    data["constraints"] = json.loads(data.pop("constraints_json"))
    data["sample_tests"] = json.loads(data.pop("sample_tests_json"))
    data["examples"] = json.loads(data.pop("examples_json"))
    data["options"] = json.loads(data.pop("options_json"))
    data["hints"] = json.loads(data.pop("hints_json"))
    return data


def get_bank_problem_for_grading(
    problem_id: str,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Backend-only fetch including hidden tests, correct answer, solution, and explanation."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM question_bank WHERE id = ?", (str(problem_id),)).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["supported_languages"] = json.loads(data.pop("supported_languages_json"))
    data["constraints"] = json.loads(data.pop("constraints_json"))
    data["sample_tests"] = json.loads(data.pop("sample_tests_json"))
    data["hidden_tests"] = json.loads(data.pop("hidden_tests_json"))
    data["examples"] = json.loads(data.pop("examples_json"))
    data["options"] = json.loads(data.pop("options_json"))
    data["correct_answer"] = json.loads(data.pop("correct_answer_json"))
    data["hints"] = json.loads(data.pop("hints_json"))
    return data


def get_bank_problem_by_legacy_id(
    legacy_question_id: int,
    student_id: int = 1,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Map an integer legacy question ID (1..48) to its central question_bank record."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id FROM question_bank WHERE legacy_question_id = ? LIMIT 1",
            (int(legacy_question_id),),
        ).fetchone()
    if row is None:
        return None
    return get_public_bank_problem(str(row["id"]), student_id=student_id, db_path=db_path)


def record_bank_progress(
    *,
    student_id: int,
    problem_id: str,
    passed: bool,
    verdict: str,
    submitted_answer: str = "",
    db_path: Path | str | None = None,
) -> None:
    """Upsert student progress for a question_bank problem."""
    now = _utc_now()
    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM bank_progress WHERE student_id = ? AND problem_id = ?",
            (student_id, str(problem_id)),
        ).fetchone()
        if existing is None:
            conn.execute(
                """
                INSERT INTO bank_progress (
                    student_id, problem_id, status, attempts_count, last_verdict,
                    best_answer, last_attempted_at, solved_at
                ) VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (
                    student_id,
                    str(problem_id),
                    "solved" if passed else "attempted",
                    verdict,
                    submitted_answer[:4000],
                    now,
                    now if passed else None,
                ),
            )
        else:
            new_status = "solved" if (existing["status"] == "solved" or passed) else "attempted"
            solved_at = existing["solved_at"] or (now if passed else None)
            best = submitted_answer[:4000] if (passed or existing["status"] != "solved") else existing["best_answer"]
            conn.execute(
                """
                UPDATE bank_progress
                SET status = ?, attempts_count = attempts_count + 1,
                    last_verdict = ?, best_answer = ?, last_attempted_at = ?, solved_at = ?
                WHERE student_id = ? AND problem_id = ?
                """,
                (new_status, verdict, best, now, solved_at, student_id, str(problem_id)),
            )


def get_adjacent_bank_problem_ids(
    problem_id: str,
    db_path: Path | str | None = None,
) -> tuple[str | None, str | None]:
    """Return `(prev_id, next_id)` in the bank for smooth question-to-question navigation."""
    with get_connection(db_path) as conn:
        prev_row = conn.execute(
            "SELECT id FROM question_bank WHERE id < ? ORDER BY id DESC LIMIT 1",
            (str(problem_id),),
        ).fetchone()
        next_row = conn.execute(
            "SELECT id FROM question_bank WHERE id > ? ORDER BY id ASC LIMIT 1",
            (str(problem_id),),
        ).fetchone()
    return (prev_row["id"] if prev_row else None, next_row["id"] if next_row else None)


# ---------------------------------------------------------------------------
# Persistent Student Memory Low-Level Helpers
# ---------------------------------------------------------------------------


def _deserialize_memory_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    try:
        item["metadata"] = json.loads(item.get("metadata_json") or "{}")
    except (json.JSONDecodeError, TypeError):
        item["metadata"] = {}
    return item


def db_list_student_memories(
    student_id: int,
    *,
    statuses: tuple[str, ...] | None = ("active",),
    topic: str | None = None,
    memory_type: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return memory rows for a single student, optionally filtered by status, topic, or type."""
    clauses = ["student_id = ?"]
    params: list[Any] = [int(student_id)]
    if statuses:
        placeholders = ",".join("?" for _ in statuses)
        clauses.append(f"status IN ({placeholders})")
        params.extend(statuses)
    if topic:
        clauses.append("LOWER(topic) = LOWER(?)")
        params.append(topic.strip())
    if memory_type:
        clauses.append("LOWER(memory_type) = LOWER(?)")
        params.append(memory_type.strip())

    sql = f"SELECT * FROM student_memories WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, id DESC"
    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_deserialize_memory_row(r) for r in rows]


def db_get_memory_by_id(
    memory_id: int,
    student_id: int,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Fetch a single memory row strictly scoped to student_id."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM student_memories WHERE id = ? AND student_id = ?",
            (int(memory_id), int(student_id)),
        ).fetchone()
    return _deserialize_memory_row(row) if row else None


def db_get_memory_by_key(
    student_id: int,
    memory_key: str,
    *,
    statuses: tuple[str, ...] | None = ("active", "resolved"),
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Fetch the most recent memory matching student_id and memory_key."""
    clauses = ["student_id = ?", "memory_key = ?"]
    params: list[Any] = [int(student_id), memory_key]
    if statuses:
        placeholders = ",".join("?" for _ in statuses)
        clauses.append(f"status IN ({placeholders})")
        params.extend(statuses)
    sql = f"SELECT * FROM student_memories WHERE {' AND '.join(clauses)} ORDER BY id DESC LIMIT 1"
    with get_connection(db_path) as conn:
        row = conn.execute(sql, params).fetchone()
    return _deserialize_memory_row(row) if row else None


def db_insert_memory(
    *,
    student_id: int,
    memory_key: str,
    memory_type: str,
    topic: str,
    summary: str,
    confidence: float = 0.7,
    status: str = "active",
    occurrence_count: int = 1,
    correct_streak: int = 0,
    source_chat_hash: str = "",
    model_source: str = "rule_based",
    metadata: dict[str, Any] | None = None,
    actor: str = "system",
    reason: str = "extracted",
    db_path: Path | str | None = None,
) -> int:
    """Insert a new student memory and log its creation in memory_history."""
    now = _utc_now()
    meta_json = json.dumps(metadata or {}, sort_keys=True)
    with get_connection(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO student_memories (
                student_id, memory_key, memory_type, topic, summary, confidence,
                status, occurrence_count, correct_streak, source_chat_hash,
                model_source, metadata_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(student_id),
                memory_key,
                memory_type,
                topic,
                summary,
                float(confidence),
                status,
                int(occurrence_count),
                int(correct_streak),
                source_chat_hash,
                model_source,
                meta_json,
                now,
                now,
            ),
        )
        mem_id = int(cur.lastrowid)
        new_val = {
            "id": mem_id,
            "memory_key": memory_key,
            "memory_type": memory_type,
            "topic": topic,
            "summary": summary,
            "confidence": float(confidence),
            "status": status,
            "occurrence_count": int(occurrence_count),
            "correct_streak": int(correct_streak),
        }
        conn.execute(
            """
            INSERT INTO memory_history (
                memory_id, student_id, memory_key, action, old_value_json,
                new_value_json, reason, actor, created_at
            ) VALUES (?, ?, ?, 'created', '{}', ?, ?, ?, ?)
            """,
            (mem_id, int(student_id), memory_key, json.dumps(new_val), reason, actor, now),
        )
    return mem_id


def db_update_memory(
    memory_id: int,
    student_id: int,
    *,
    action: str = "updated",
    reason: str = "",
    actor: str = "system",
    db_path: Path | str | None = None,
    **fields: Any,
) -> dict[str, Any] | None:
    """Update allowed fields on a student memory and append an audit entry in memory_history."""
    allowed = {
        "memory_key",
        "memory_type",
        "topic",
        "summary",
        "confidence",
        "status",
        "occurrence_count",
        "correct_streak",
        "source_chat_hash",
        "model_source",
        "metadata_json",
    }
    updates: dict[str, Any] = {}
    for k, v in fields.items():
        if k == "metadata" and isinstance(v, dict):
            updates["metadata_json"] = json.dumps(v, sort_keys=True)
        elif k in allowed:
            updates[k] = v
    if not updates:
        return db_get_memory_by_id(memory_id, student_id, db_path=db_path)

    now = _utc_now()
    with get_connection(db_path) as conn:
        existing_row = conn.execute(
            "SELECT * FROM student_memories WHERE id = ? AND student_id = ?",
            (int(memory_id), int(student_id)),
        ).fetchone()
        if existing_row is None:
            return None
        old_val = dict(existing_row)
        updates["updated_at"] = now
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        params = list(updates.values()) + [int(memory_id), int(student_id)]
        conn.execute(
            f"UPDATE student_memories SET {set_clause} WHERE id = ? AND student_id = ?",
            params,
        )
        new_row = conn.execute(
            "SELECT * FROM student_memories WHERE id = ? AND student_id = ?",
            (int(memory_id), int(student_id)),
        ).fetchone()
        new_val = dict(new_row) if new_row else {}
        conn.execute(
            """
            INSERT INTO memory_history (
                memory_id, student_id, memory_key, action, old_value_json,
                new_value_json, reason, actor, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(memory_id),
                int(student_id),
                str(new_val.get("memory_key") or old_val.get("memory_key") or ""),
                action,
                json.dumps(old_val),
                json.dumps(new_val),
                reason,
                actor,
                now,
            ),
        )
    return _deserialize_memory_row(new_row) if new_row else None


def db_delete_memory(
    memory_id: int,
    student_id: int,
    *,
    reason: str = "deleted by user",
    actor: str = "student",
    add_tombstone: bool = True,
    db_path: Path | str | None = None,
) -> bool:
    """Soft-delete a student memory, record change history, and add a tombstone to prevent recreation."""
    now = _utc_now()
    with get_connection(db_path) as conn:
        existing_row = conn.execute(
            "SELECT * FROM student_memories WHERE id = ? AND student_id = ?",
            (int(memory_id), int(student_id)),
        ).fetchone()
        if existing_row is None:
            return False
        old_val = dict(existing_row)
        mem_key = str(old_val["memory_key"])
        chat_hash = str(old_val.get("source_chat_hash") or "")
        conn.execute(
            "UPDATE student_memories SET status = 'deleted', updated_at = ? WHERE id = ? AND student_id = ?",
            (now, int(memory_id), int(student_id)),
        )
        new_val = dict(old_val)
        new_val["status"] = "deleted"
        new_val["updated_at"] = now
        conn.execute(
            """
            INSERT INTO memory_history (
                memory_id, student_id, memory_key, action, old_value_json,
                new_value_json, reason, actor, created_at
            ) VALUES (?, ?, ?, 'deleted', ?, ?, ?, ?, ?)
            """,
            (
                int(memory_id),
                int(student_id),
                mem_key,
                json.dumps(old_val),
                json.dumps(new_val),
                reason,
                actor,
                now,
            ),
        )
        if add_tombstone:
            conn.execute(
                """
                INSERT INTO memory_tombstones (student_id, memory_key, source_chat_hash, deleted_at, reason)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(student_id, memory_key) DO UPDATE SET
                    source_chat_hash = excluded.source_chat_hash,
                    deleted_at = excluded.deleted_at,
                    reason = excluded.reason
                """,
                (int(student_id), mem_key, chat_hash, now, reason),
            )
    return True


def db_is_memory_tombstoned(
    student_id: int,
    memory_key: str,
    db_path: Path | str | None = None,
) -> bool:
    """Return True if memory_key was explicitly deleted for this student."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM memory_tombstones WHERE student_id = ? AND memory_key = ? LIMIT 1",
            (int(student_id), memory_key),
        ).fetchone()
    return row is not None


def db_clear_tombstone(
    student_id: int,
    memory_key: str,
    db_path: Path | str | None = None,
) -> None:
    """Remove a tombstone (only when user explicitly imports or creates a memory manually)."""
    with get_connection(db_path) as conn:
        conn.execute(
            "DELETE FROM memory_tombstones WHERE student_id = ? AND memory_key = ?",
            (int(student_id), memory_key),
        )


def db_is_chat_processed(
    student_id: int,
    chat_hash: str,
    db_path: Path | str | None = None,
) -> bool:
    """Return True if this chat_hash has already been processed for memory extraction."""
    if not chat_hash:
        return False
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT 1 FROM processed_memory_chats WHERE student_id = ? AND chat_hash = ? LIMIT 1",
            (int(student_id), chat_hash),
        ).fetchone()
    return row is not None


def db_mark_chat_processed(
    student_id: int,
    chat_hash: str,
    db_path: Path | str | None = None,
) -> None:
    """Record a chat_hash as processed so old chats do not re-trigger extraction."""
    if not chat_hash:
        return
    now = _utc_now()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO processed_memory_chats (student_id, chat_hash, processed_at)
            VALUES (?, ?, ?)
            ON CONFLICT(student_id, chat_hash) DO NOTHING
            """,
            (int(student_id), chat_hash, now),
        )


def db_get_memory_history(
    student_id: int,
    *,
    memory_id: int | None = None,
    limit: int = 100,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return chronological memory change history for a student."""
    clauses = ["student_id = ?"]
    params: list[Any] = [int(student_id)]
    if memory_id is not None:
        clauses.append("memory_id = ?")
        params.append(int(memory_id))
    sql = (
        f"SELECT * FROM memory_history WHERE {' AND '.join(clauses)} "
        "ORDER BY created_at DESC, id DESC LIMIT ?"
    )
    params.append(int(limit))
    with get_connection(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        for col in ("old_value_json", "new_value_json"):
            key = col.replace("_json", "")
            try:
                item[key] = json.loads(item.get(col) or "{}")
            except (json.JSONDecodeError, TypeError):
                item[key] = {}
        result.append(item)
    return result
