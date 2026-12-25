"""Personalized learning and progress tracking service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from database import (
    get_attempt_dates,
    get_code_lines_written,
    get_learning_progress,
    get_questions,
    get_recent_activity,
    get_student,
    get_topic_performance,
)
from question_bank import TOPICS


def get_dashboard_summary(
    student_id: int = 1,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Compute real-time dashboard metrics from SQLite records."""
    student = get_student(student_id, db_path=db_path) or {
        "id": student_id,
        "name": "Student",
        "learning_level": "Beginner",
        "theme": "dark",
        "daily_goal": 3,
    }
    progress_rows = get_learning_progress(student_id, db_path=db_path)
    topic_rows = get_topic_performance(student_id, db_path=db_path)
    recent = get_recent_activity(student_id, limit=8, db_path=db_path)
    all_questions = get_questions(db_path=db_path)

    total_questions = len(all_questions)
    attempted_questions = sum(1 for r in progress_rows if r["status"] in ("in_progress", "solved"))
    solved_questions = sum(1 for r in progress_rows if r["status"] == "solved")
    total_hints = sum(int(r["hints_used"]) for r in progress_rows)
    total_time = round(sum(float(r["time_spent_seconds"]) for r in progress_rows), 1)

    overall_progress = round((solved_questions / total_questions) * 100.0, 1) if total_questions else 0.0

    # Strongest & weakest topics from actual attempts
    strongest_topic = "Not enough data"
    weakest_topic = "Not enough data"
    if topic_rows:
        sorted_by_score = sorted(topic_rows, key=lambda r: (r["mastery_score"], r["solved_count"]), reverse=True)
        strongest_topic = f"{sorted_by_score[0]['topic']} ({sorted_by_score[0]['mastery_score']:.0f}%)"
        weakest_row = sorted(topic_rows, key=lambda r: (r["mastery_score"], -r["mistake_count"]))[0]
        weakest_topic = f"{weakest_row['topic']} ({weakest_row['mastery_score']:.0f}%)"

    recommended = recommend_next_question(student_id, db_path=db_path)

    # Weekly target & streak from real attempt dates
    attempt_dates = set(get_attempt_dates(student_id, db_path=db_path))
    today = datetime.now(timezone.utc).date()
    monday = today - timedelta(days=today.weekday())
    week_days: list[dict[str, Any]] = []
    for offset, label in enumerate(["M", "T", "W", "T", "F", "S", "S"]):
        day_date = monday + timedelta(days=offset)
        day_str = day_date.strftime("%Y-%m-%d")
        week_days.append(
            {
                "label": label,
                "date": day_str,
                "active": day_str in attempt_dates,
                "is_today": day_date == today,
            }
        )
    active_days_this_week = sum(1 for d in week_days if d["active"])

    # Consecutive day streak ending today or yesterday
    streak_days = 0
    cursor = today if today.strftime("%Y-%m-%d") in attempt_dates else (today - timedelta(days=1))
    while cursor.strftime("%Y-%m-%d") in attempt_dates:
        streak_days += 1
        cursor -= timedelta(days=1)

    # Full topic breakdown (including unattempted topics as 0% so charts are complete)
    perf_map = {r["topic"]: r for r in topic_rows}
    topic_breakdown: list[dict[str, Any]] = []
    for topic in TOPICS:
        if topic in perf_map:
            row = perf_map[topic]
            topic_breakdown.append(
                {
                    "topic": topic,
                    "attempted": row["attempted_count"],
                    "solved": row["solved_count"],
                    "mistakes": row["mistake_count"],
                    "hints_used": row["hints_used"],
                    "mastery_score": row["mastery_score"],
                }
            )
        else:
            topic_breakdown.append(
                {
                    "topic": topic,
                    "attempted": 0,
                    "solved": 0,
                    "mistakes": 0,
                    "hints_used": 0,
                    "mastery_score": 0.0,
                }
            )

    return {
        "student": student,
        "total_questions": total_questions,
        "attempted_questions": attempted_questions,
        "solved_questions": solved_questions,
        "overall_progress": overall_progress,
        "current_level": student.get("learning_level", "Beginner"),
        "strongest_topic": strongest_topic,
        "weakest_topic": weakest_topic,
        "total_hints": total_hints,
        "total_time_seconds": total_time,
        "recent_activity": recent,
        "recommended_question": recommended,
        "topic_breakdown": topic_breakdown,
        "attempted_topic_records": topic_rows,
        "week_days": week_days,
        "active_days_this_week": active_days_this_week,
        "streak_days": streak_days,
        "all_questions": all_questions,
        "progress_rows": progress_rows,
        "code_lines_written": get_code_lines_written(student_id, db_path=db_path),
    }


def recommend_next_question(
    student_id: int = 1,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Recommend the best next question based on weak topics and unsolved items."""
    all_questions = get_questions(db_path=db_path)
    if not all_questions:
        return None

    progress_rows = get_learning_progress(student_id, db_path=db_path)
    status_map = {r["question_id"]: r["status"] for r in progress_rows}
    unsolved = [q for q in all_questions if status_map.get(q["id"], "not_started") != "solved"]

    if not unsolved:
        return all_questions[0]

    # Prefer unsolved questions in the student's weakest attempted topic
    topic_rows = get_topic_performance(student_id, db_path=db_path)
    if topic_rows:
        weakest_topics = [r["topic"] for r in sorted(topic_rows, key=lambda r: r["mastery_score"])]
        for weak_topic in weakest_topics:
            matches = [q for q in unsolved if q["topic"] == weak_topic]
            if matches:
                return matches[0]

    # Otherwise recommend first unsolved Beginner question, or first unsolved
    beginner = [q for q in unsolved if q["difficulty"] == "Beginner"]
    return beginner[0] if beginner else unsolved[0]
