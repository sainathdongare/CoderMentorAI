"""Simple, secure email & password authentication service for CodeMentor AI.

Security features:
- Memory-hard password hashing via stdlib `hashlib.scrypt` with random per-user salt
- Constant-time hash verification via `hmac.compare_digest`
- Server-side revocable sessions stored hashed in SQLite (`auth_sessions`)
- SQLite-backed rate limiting across register, login, and password change
- Brute-force account lockout after repeated failed logins
- Authenticated password change requiring the current password
- Non-enumerating responses on login
- Zero password hashes or tokens ever exposed in returned user objects
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from database import get_connection, init_db

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")

SCRYPT_N = 16384  # 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
SESSION_HOURS = 24
REMEMBER_ME_DAYS = 30


def _utc_now_dt() -> datetime:
    return datetime.now(timezone.utc)


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _sanitize_user(row: Any) -> dict[str, Any]:
    """Return a safe public user dictionary with zero secrets."""
    return {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "full_name": str(row["name"]),
        "email": str(row["email"]),
        "learning_level": str(row["learning_level"]),
        "theme": str(row["theme"]),
        "daily_goal": int(row["daily_goal"]),
        "hint_preference": str(row["hint_preference"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


# ==================== PASSWORD HASHING & VALIDATION ====================

def hash_password(password: str) -> str:
    """Hash a plaintext password using scrypt with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt hash in constant time."""
    if not password or not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6:
        return False
    try:
        _, n_s, r_s, p_s, salt_hex, expected_hex = parts
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(bytes.fromhex(expected_hex)),
        )
        return hmac.compare_digest(derived.hex(), expected_hex)
    except (ValueError, TypeError):
        return False


def validate_email(email: str) -> str | None:
    """Return normalized lowercase email if valid, else None."""
    cleaned = (email or "").strip().lower()
    if not cleaned or len(cleaned) > 254 or not EMAIL_REGEX.match(cleaned):
        return None
    return cleaned


def validate_password_strength(password: str) -> tuple[bool, str]:
    """Validate password complexity requirements."""
    pw = password or ""
    if len(pw) < 8:
        return False, "Password must be at least 8 characters long."
    if not re.search(r"[A-Z]", pw):
        return False, "Password must include at least one uppercase letter."
    if not re.search(r"[a-z]", pw):
        return False, "Password must include at least one lowercase letter."
    if not re.search(r"\d", pw):
        return False, "Password must include at least one number."
    if not re.search(r"[^A-Za-z0-9]", pw):
        return False, "Password must include at least one special character (e.g., !@#$%)."
    return True, ""


# ==================== RATE LIMITING ====================

def _check_rate_limit(
    bucket_key: str,
    action: str,
    *,
    max_attempts: int,
    window_minutes: int,
    db_path: Path | str | None = None,
) -> bool:
    """Return True if action is allowed, False if rate-limited. Records the attempt when allowed."""
    now = _utc_now_dt()
    cutoff = _fmt(now - timedelta(minutes=window_minutes))
    norm_key = (bucket_key or "global").strip().lower()
    with get_connection(db_path) as conn:
        count = int(
            conn.execute(
                "SELECT COUNT(*) FROM auth_rate_limits WHERE bucket_key = ? AND action = ? AND created_at >= ?",
                (norm_key, action, cutoff),
            ).fetchone()[0]
        )
        if count >= max_attempts:
            return False
        conn.execute(
            "INSERT INTO auth_rate_limits (bucket_key, action, created_at) VALUES (?, ?, ?)",
            (norm_key, action, _fmt(now)),
        )
    return True


def _create_session(
    student_id: int,
    *,
    remember_me: bool = False,
    db_path: Path | str | None = None,
) -> str:
    """Create a revocable server-side session and return its opaque plaintext token."""
    raw_session = secrets.token_urlsafe(32)
    now = _utc_now_dt()
    ttl = timedelta(days=REMEMBER_ME_DAYS) if remember_me else timedelta(hours=SESSION_HOURS)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO auth_sessions (student_id, session_token_hash, remember_me, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (student_id, _hash_token(raw_session), 1 if remember_me else 0, _fmt(now + ttl), _fmt(now)),
        )
    return raw_session


# ==================== PUBLIC AUTH ENDPOINTS (SERVICE LAYER) ====================

def register_user(
    full_name: str,
    email: str,
    password: str,
    confirm_password: str,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Register a new student account ready for immediate login (no email verification)."""
    init_db(db_path)
    name = (full_name or "").strip()
    if len(name) < 2:
        return {"ok": False, "error": "Please enter your full name (at least 2 characters)."}

    norm_email = validate_email(email)
    if not norm_email:
        return {"ok": False, "error": "Please enter a valid email address."}

    if not _check_rate_limit(norm_email, "register", max_attempts=5, window_minutes=15, db_path=db_path):
        return {"ok": False, "error": "Too many registration attempts. Please try again later."}

    pw_ok, pw_err = validate_password_strength(password)
    if not pw_ok:
        return {"ok": False, "error": pw_err}

    if password != confirm_password:
        return {"ok": False, "error": "Password and confirm password do not match."}

    now = _fmt(_utc_now_dt())
    pw_hash = hash_password(password)
    with get_connection(db_path) as conn:
        existing = conn.execute("SELECT id FROM students WHERE LOWER(email) = ?", (norm_email,)).fetchone()
        if existing is not None:
            return {
                "ok": False,
                "error": "This account already exists. Please log in.",
                "already_exists": True,
            }
        cur = conn.execute(
            """
            INSERT INTO students (
                name, email, password_hash, is_email_verified,
                learning_level, theme, daily_goal, hint_preference,
                created_at, updated_at
            ) VALUES (?, ?, ?, 1, 'Beginner', 'dark', 3, 'Guided', ?, ?)
            """,
            (name, norm_email, pw_hash, now, now),
        )
        student_id = int(cur.lastrowid)

    return {
        "ok": True,
        "user_id": student_id,
        "email": norm_email,
        "message": "Account created successfully! Please log in with your email and password.",
    }


def login_user(
    email: str,
    password: str,
    *,
    remember_me: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Authenticate a student account with rate limiting and brute-force lockout."""
    init_db(db_path)
    norm_email = validate_email(email)
    if not norm_email or not password:
        return {"ok": False, "error": "Please enter a valid email address and password."}

    if not _check_rate_limit(norm_email, "login", max_attempts=10, window_minutes=15, db_path=db_path):
        return {"ok": False, "error": "Too many login attempts. Please wait 15 minutes and try again."}

    now = _utc_now_dt()
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM students WHERE LOWER(email) = ?", (norm_email,)).fetchone()
        if row is None or not row["password_hash"]:
            # Do not reveal whether the email exists
            return {"ok": False, "error": "Invalid email or password."}

        locked_until = _parse(row["locked_until"])
        if locked_until is not None and now < locked_until:
            return {
                "ok": False,
                "error": "Account temporarily locked due to repeated failed attempts. Please try again later.",
            }

        if not verify_password(password, str(row["password_hash"])):
            fails = int(row["failed_login_attempts"] or 0) + 1
            new_lock = _fmt(now + timedelta(minutes=LOCKOUT_MINUTES)) if fails >= MAX_FAILED_LOGINS else None
            conn.execute(
                "UPDATE students SET failed_login_attempts = ?, locked_until = ?, updated_at = ? WHERE id = ?",
                (fails, new_lock, _fmt(now), int(row["id"])),
            )
            if new_lock:
                return {
                    "ok": False,
                    "error": f"Account temporarily locked for {LOCKOUT_MINUTES} minutes after too many failed attempts.",
                }
            return {"ok": False, "error": "Invalid email or password."}

        # Reset lockout counter on valid login
        conn.execute(
            "UPDATE students SET failed_login_attempts = 0, locked_until = NULL, updated_at = ? WHERE id = ?",
            (_fmt(now), int(row["id"])),
        )
        user_dict = _sanitize_user(row)

    session_token = _create_session(user_dict["id"], remember_me=remember_me, db_path=db_path)
    return {
        "ok": True,
        "session_token": session_token,
        "user": user_dict,
    }


def get_authenticated_user(
    session_token: str | None,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """Validate a server-side session token and return the safe user dict, or None."""
    if not session_token:
        return None
    init_db(db_path)
    tok_hash = _hash_token(session_token)
    now = _utc_now_dt()
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT s.*, sess.expires_at AS sess_expires, sess.revoked_at AS sess_revoked
            FROM auth_sessions sess
            JOIN students s ON s.id = sess.student_id
            WHERE sess.session_token_hash = ?
            LIMIT 1
            """,
            (tok_hash,),
        ).fetchone()
    if row is None or row["sess_revoked"] is not None:
        return None
    exp = _parse(row["sess_expires"])
    if exp is None or now > exp:
        return None
    return _sanitize_user(row)


def logout_session(session_token: str | None, *, db_path: Path | str | None = None) -> None:
    """Revoke a session server-side so it cannot be reused."""
    if not session_token:
        return
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE auth_sessions SET revoked_at = ? WHERE session_token_hash = ? AND revoked_at IS NULL",
            (_fmt(_utc_now_dt()), _hash_token(session_token)),
        )


def change_password(
    student_id: int,
    current_password: str,
    new_password: str,
    confirm_password: str,
    *,
    current_session_token: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Change the password for an authenticated user after verifying their current password."""
    init_db(db_path)
    if not current_password or not new_password or not confirm_password:
        return {"ok": False, "error": "Please fill in all password fields."}

    if not _check_rate_limit(f"user:{student_id}", "change_password", max_attempts=10, window_minutes=15, db_path=db_path):
        return {"ok": False, "error": "Too many password change attempts. Please try again later."}

    pw_ok, pw_err = validate_password_strength(new_password)
    if not pw_ok:
        return {"ok": False, "error": pw_err}

    if new_password != confirm_password:
        return {"ok": False, "error": "New password and confirm password do not match."}

    if new_password == current_password:
        return {"ok": False, "error": "New password must be different from your current password."}

    now = _fmt(_utc_now_dt())
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT id, password_hash FROM students WHERE id = ?",
            (student_id,),
        ).fetchone()
        if row is None or not row["password_hash"]:
            return {"ok": False, "error": "Password change is only available for registered accounts."}

        if not verify_password(current_password, str(row["password_hash"])):
            return {"ok": False, "error": "Current password is incorrect."}

        new_hash = hash_password(new_password)
        conn.execute(
            """
            UPDATE students
            SET password_hash = ?, failed_login_attempts = 0, locked_until = NULL, updated_at = ?
            WHERE id = ?
            """,
            (new_hash, now, student_id),
        )
        # Revoke all other active sessions after password change
        if current_session_token:
            conn.execute(
                """
                UPDATE auth_sessions
                SET revoked_at = ?
                WHERE student_id = ? AND revoked_at IS NULL AND session_token_hash != ?
                """,
                (now, student_id, _hash_token(current_session_token)),
            )
        else:
            conn.execute(
                "UPDATE auth_sessions SET revoked_at = ? WHERE student_id = ? AND revoked_at IS NULL",
                (now, student_id),
            )

    return {"ok": True, "message": "Password updated successfully."}

