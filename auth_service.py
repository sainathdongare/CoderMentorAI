"""Production-style email & password authentication service for CodeMentor AI.

Security features:
- Memory-hard password hashing via stdlib `hashlib.scrypt` with random per-user salt
- Constant-time hash verification via `hmac.compare_digest`
- SHA-256 hashed single-use, expiring verification OTPs & password-reset tokens
- Server-side revocable sessions stored hashed in SQLite (`auth_sessions`)
- SQLite-backed rate limiting across register, login, verify, forgot & reset endpoints
- Brute-force account lockout after repeated failed logins
- Non-enumerating responses on login, forgot-password, and resend-verification
- Zero password hashes or tokens ever exposed in returned user objects
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from database import get_connection, init_db
from email_service import send_password_reset_email, send_verification_email

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")

SCRYPT_N = 16384  # 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
TOKEN_EXPIRY_MINUTES = 30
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


def _app_base_url() -> str:
    return os.environ.get("APP_BASE_URL", "http://localhost:8501").rstrip("/")


def _sanitize_user(row: Any) -> dict[str, Any]:
    """Return a safe public user dictionary with zero secrets."""
    return {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "full_name": str(row["name"]),
        "email": str(row["email"]),
        "is_email_verified": bool(row["is_email_verified"]),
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


def _issue_token(
    student_id: int,
    purpose: str,
    raw_token: str,
    *,
    expiry_minutes: int = TOKEN_EXPIRY_MINUTES,
    db_path: Path | str | None = None,
) -> None:
    """Store a SHA-256 hashed single-use token, invalidating older unused tokens of the same purpose."""
    now = _utc_now_dt()
    expires = _fmt(now + timedelta(minutes=expiry_minutes))
    tok_hash = _hash_token(raw_token)
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE auth_tokens SET used_at = ? WHERE student_id = ? AND purpose = ? AND used_at IS NULL",
            (_fmt(now), student_id, purpose),
        )
        conn.execute(
            """
            INSERT INTO auth_tokens (student_id, token_hash, purpose, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (student_id, tok_hash, purpose, expires, _fmt(now)),
        )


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
    """Register a new unverified student account and dispatch an email verification OTP/link."""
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
            return {"ok": False, "error": "An account with this email is already registered."}
        cur = conn.execute(
            """
            INSERT INTO students (
                name, email, password_hash, is_email_verified,
                learning_level, theme, daily_goal, hint_preference,
                created_at, updated_at
            ) VALUES (?, ?, ?, 0, 'Beginner', 'dark', 3, 'Guided', ?, ?)
            """,
            (name, norm_email, pw_hash, now, now),
        )
        student_id = int(cur.lastrowid)

    otp_code = f"{secrets.randbelow(1_000_000):06d}"
    _issue_token(student_id, "verify_email", f"{norm_email}:{otp_code}", db_path=db_path)
    verify_link = f"{_app_base_url()}/?auth_view=verify&email={norm_email}&code={otp_code}"
    email_sent, email_status = send_verification_email(norm_email, name, otp_code, verify_link)

    return {
        "ok": True,
        "user_id": student_id,
        "email": norm_email,
        "email_sent": email_sent,
        "email_status": email_status,
        "message": (
            "Account created! Please check your email for the 6-digit verification code to activate your account."
            if email_sent
            else "Account created, but email delivery is not configured yet. Configure RESEND_API_KEY or SMTP_* in .env to deliver verification codes."
        ),
    }


def verify_email_code(
    email: str,
    code: str,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Activate an account using a single-use, expiring verification code."""
    init_db(db_path)
    norm_email = validate_email(email)
    cleaned_code = (code or "").strip()
    if not norm_email or not cleaned_code:
        return {"ok": False, "error": "Please enter both your email address and verification code."}

    if not _check_rate_limit(norm_email, "verify_email", max_attempts=8, window_minutes=15, db_path=db_path):
        return {"ok": False, "error": "Too many verification attempts. Please wait and try again."}

    expected_hash = _hash_token(f"{norm_email}:{cleaned_code}")
    now = _utc_now_dt()
    with get_connection(db_path) as conn:
        user = conn.execute("SELECT id, is_email_verified FROM students WHERE LOWER(email) = ?", (norm_email,)).fetchone()
        if user is None:
            return {"ok": False, "error": "Invalid or expired verification code."}
        if bool(user["is_email_verified"]):
            return {"ok": True, "message": "Your email is already verified. You can log in now."}

        tok = conn.execute(
            """
            SELECT id, expires_at, used_at FROM auth_tokens
            WHERE student_id = ? AND token_hash = ? AND purpose = 'verify_email'
            LIMIT 1
            """,
            (int(user["id"]), expected_hash),
        ).fetchone()
        if tok is None or tok["used_at"] is not None:
            return {"ok": False, "error": "Invalid or already-used verification code."}
        exp_dt = _parse(tok["expires_at"])
        if exp_dt is None or now > exp_dt:
            return {"ok": False, "error": "Verification code has expired. Please request a new code."}

        conn.execute("UPDATE auth_tokens SET used_at = ? WHERE id = ?", (_fmt(now), int(tok["id"])))
        conn.execute(
            "UPDATE students SET is_email_verified = 1, updated_at = ? WHERE id = ?",
            (_fmt(now), int(user["id"])),
        )
    return {"ok": True, "message": "Email verified successfully! You can now log in."}


def resend_verification_code(email: str, *, db_path: Path | str | None = None) -> dict[str, Any]:
    """Resend a fresh verification code without enumerating whether the email exists."""
    init_db(db_path)
    norm_email = validate_email(email)
    if not norm_email:
        return {"ok": False, "error": "Please enter a valid email address."}
    if not _check_rate_limit(norm_email, "resend_verification", max_attempts=3, window_minutes=15, db_path=db_path):
        return {"ok": False, "error": "Too many resend requests. Please wait before trying again."}

    email_sent = False
    email_status = ""
    with get_connection(db_path) as conn:
        user = conn.execute(
            "SELECT id, name, is_email_verified FROM students WHERE LOWER(email) = ?", (norm_email,)
        ).fetchone()
    if user is not None and not bool(user["is_email_verified"]):
        otp_code = f"{secrets.randbelow(1_000_000):06d}"
        _issue_token(int(user["id"]), "verify_email", f"{norm_email}:{otp_code}", db_path=db_path)
        verify_link = f"{_app_base_url()}/?auth_view=verify&email={norm_email}&code={otp_code}"
        email_sent, email_status = send_verification_email(norm_email, str(user["name"]), otp_code, verify_link)

    return {
        "ok": True,
        "email_sent": email_sent,
        "email_status": email_status,
        "message": "If an unverified account exists for that email, a new verification code has been sent.",
    }


def login_user(
    email: str,
    password: str,
    *,
    remember_me: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Authenticate a verified student account with rate limiting and brute-force lockout."""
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

        if not bool(row["is_email_verified"]):
            return {
                "ok": False,
                "error": "Your email address is not verified yet. Please verify your email before logging in.",
                "needs_verification": True,
            }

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
    if exp is None or now > exp or not bool(row["is_email_verified"]):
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


def request_password_reset(email: str, *, db_path: Path | str | None = None) -> dict[str, Any]:
    """Generate a single-use password reset token and send an email without enumerating accounts."""
    init_db(db_path)
    norm_email = validate_email(email)
    if not norm_email:
        return {"ok": False, "error": "Please enter a valid email address."}
    if not _check_rate_limit(norm_email, "forgot_password", max_attempts=3, window_minutes=15, db_path=db_path):
        return {"ok": False, "error": "Too many password reset requests. Please try again later."}

    email_sent = False
    email_status = ""
    with get_connection(db_path) as conn:
        user = conn.execute(
            "SELECT id, name FROM students WHERE LOWER(email) = ? AND password_hash != ''",
            (norm_email,),
        ).fetchone()
    if user is not None:
        raw_reset = secrets.token_urlsafe(24)
        _issue_token(int(user["id"]), "reset_password", raw_reset, db_path=db_path)
        reset_link = f"{_app_base_url()}/?auth_view=reset&token={raw_reset}"
        email_sent, email_status = send_password_reset_email(norm_email, str(user["name"]), raw_reset, reset_link)

    return {
        "ok": True,
        "email_sent": email_sent,
        "email_status": email_status,
        "message": "If an account exists for that email, a password reset link has been sent.",
    }


def reset_password_with_token(
    reset_token: str,
    new_password: str,
    confirm_password: str,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Reset a user's password using a single-use expiring token and revoke all existing sessions."""
    init_db(db_path)
    cleaned = (reset_token or "").strip()
    if not cleaned:
        return {"ok": False, "error": "Please enter your password reset token."}
    if not _check_rate_limit("reset_global", "reset_password", max_attempts=10, window_minutes=15, db_path=db_path):
        return {"ok": False, "error": "Too many reset attempts. Please try again later."}

    pw_ok, pw_err = validate_password_strength(new_password)
    if not pw_ok:
        return {"ok": False, "error": pw_err}
    if new_password != confirm_password:
        return {"ok": False, "error": "New password and confirm password do not match."}

    now = _utc_now_dt()
    tok_hash = _hash_token(cleaned)
    with get_connection(db_path) as conn:
        tok = conn.execute(
            """
            SELECT id, student_id, expires_at, used_at FROM auth_tokens
            WHERE token_hash = ? AND purpose = 'reset_password'
            LIMIT 1
            """,
            (tok_hash,),
        ).fetchone()
        if tok is None or tok["used_at"] is not None:
            return {"ok": False, "error": "Invalid or already-used password reset token."}
        exp = _parse(tok["expires_at"])
        if exp is None or now > exp:
            return {"ok": False, "error": "Password reset token has expired. Please request a new one."}

        sid = int(tok["student_id"])
        new_hash = hash_password(new_password)
        conn.execute("UPDATE auth_tokens SET used_at = ? WHERE id = ?", (_fmt(now), int(tok["id"])))
        conn.execute(
            """
            UPDATE students
            SET password_hash = ?, failed_login_attempts = 0, locked_until = NULL, updated_at = ?
            WHERE id = ?
            """,
            (new_hash, _fmt(now), sid),
        )
        # Invalidate all existing active sessions after password change
        conn.execute(
            "UPDATE auth_sessions SET revoked_at = ? WHERE student_id = ? AND revoked_at IS NULL",
            (_fmt(now), sid),
        )
    return {"ok": True, "message": "Password reset successfully! Please log in with your new password."}

