"""Transactional email delivery service for CodeMentor AI.

Supports either:
1. Resend API (recommended): set RESEND_API_KEY and EMAIL_FROM
2. Standard SMTP with TLS: set SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, EMAIL_FROM

Credentials are read strictly from backend environment variables and never hardcoded or logged.
"""

from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path
from typing import Tuple

import requests
from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parent / ".env"


def _load_env() -> None:
    if ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=False)


def get_configured_provider() -> str | None:
    """Return 'resend', 'smtp', or None if no email provider is configured."""
    _load_env()
    if os.environ.get("RESEND_API_KEY", "").strip() and os.environ.get("EMAIL_FROM", "").strip():
        return "resend"
    if (
        os.environ.get("SMTP_HOST", "").strip()
        and os.environ.get("SMTP_USER", "").strip()
        and os.environ.get("SMTP_PASSWORD", "").strip()
        and os.environ.get("EMAIL_FROM", "").strip()
    ):
        return "smtp"
    return None


def is_email_configured() -> bool:
    """Return True if a real transactional email provider is configured."""
    return get_configured_provider() is not None


def _send_via_resend(to_email: str, subject: str, html_body: str, text_body: str) -> Tuple[bool, str]:
    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    sender = os.environ.get("EMAIL_FROM", "").strip()
    try:
        resp = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "from": sender,
                "to": [to_email],
                "subject": subject,
                "html": html_body,
                "text": text_body,
            },
            timeout=10,
        )
        if 200 <= resp.status_code < 300:
            return True, "Email sent successfully via Resend."
        if resp.status_code in (401, 403):
            return False, f"Resend rejected authorization or sender domain (HTTP {resp.status_code}). Check RESEND_API_KEY and EMAIL_FROM."
        if resp.status_code == 422:
            return False, "Resend rejected request parameters (HTTP 422). Verify EMAIL_FROM and recipient address."
        return False, f"Resend API rejected email (HTTP {resp.status_code})."
    except requests.RequestException:
        return False, "Unable to reach Resend email service. Check your network connection."


def _send_via_smtp(to_email: str, subject: str, html_body: str, text_body: str) -> Tuple[bool, str]:
    host = os.environ.get("SMTP_HOST", "").strip()
    port = int(os.environ.get("SMTP_PORT", "587").strip() or "587")
    user = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "").strip()
    sender = os.environ.get("EMAIL_FROM", "").strip()

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        context = ssl.create_default_context()
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=context, timeout=10) as server:
                server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=10) as server:
                server.starttls(context=context)
                server.login(user, password)
                server.send_message(msg)
        return True, "Email sent successfully via SMTP."
    except (smtplib.SMTPException, OSError):
        return False, "Unable to send email via SMTP. Verify SMTP settings in backend .env."


def send_email(to_email: str, subject: str, html_body: str, text_body: str) -> Tuple[bool, str]:
    """Send a transactional email via the configured backend provider."""
    provider = get_configured_provider()
    if provider == "resend":
        return _send_via_resend(to_email, subject, html_body, text_body)
    if provider == "smtp":
        return _send_via_smtp(to_email, subject, html_body, text_body)
    return (
        False,
        "No email provider configured yet. Set RESEND_API_KEY + EMAIL_FROM (or SMTP_* variables) in backend .env.",
    )


def send_verification_email(to_email: str, full_name: str, otp_code: str, verify_link: str) -> Tuple[bool, str]:
    """Send an account verification email containing a 6-digit OTP and verification link."""
    safe_name = html.escape(full_name)
    safe_otp = html.escape(otp_code)
    safe_link = html.escape(verify_link, quote=True)
    subject = "Verify your CodeMentor AI account"
    text_body = (
        f"Hi {full_name},\n\n"
        f"Welcome to CodeMentor AI! Use this verification code to activate your account:\n\n"
        f"    {otp_code}\n\n"
        f"Or open this link:\n{verify_link}\n\n"
        "This code expires in 30 minutes and can only be used once.\n"
        "If you did not create this account, you can safely ignore this email."
    )
    html_body = (
        f"<p>Hi <strong>{safe_name}</strong>,</p>"
        "<p>Welcome to <strong>CodeMentor AI</strong>! Use the verification code below to activate your account:</p>"
        f"<p style='font-size:24px;font-weight:700;letter-spacing:4px;'>{safe_otp}</p>"
        f"<p>Or click here: <a href='{safe_link}'>Verify Email</a></p>"
        "<p><small>This code expires in 30 minutes and can only be used once.</small></p>"
    )
    return send_email(to_email, subject, html_body, text_body)


def send_password_reset_email(to_email: str, full_name: str, reset_token: str, reset_link: str) -> Tuple[bool, str]:
    """Send a single-use password reset email."""
    safe_name = html.escape(full_name)
    safe_token = html.escape(reset_token)
    safe_link = html.escape(reset_link, quote=True)
    subject = "Reset your CodeMentor AI password"
    text_body = (
        f"Hi {full_name},\n\n"
        f"We received a request to reset your CodeMentor AI password.\n"
        f"Reset link (expires in 30 minutes, single use):\n{reset_link}\n\n"
        f"Reset token (if entering manually): {reset_token}\n\n"
        "If you did not request a password reset, you can safely ignore this email."
    )
    html_body = (
        f"<p>Hi <strong>{safe_name}</strong>,</p>"
        "<p>We received a request to reset your <strong>CodeMentor AI</strong> password.</p>"
        f"<p><a href='{safe_link}'>Reset Your Password</a></p>"
        f"<p>Or paste this single-use reset token on the Reset Password page: <code>{safe_token}</code></p>"
        "<p><small>This link expires in 30 minutes and becomes invalid after one use.</small></p>"
    )
    return send_email(to_email, subject, html_body, text_body)


def test_email_connection(to_email: str) -> Tuple[bool, str]:
    """Send a harmless test email to verify live provider delivery without exposing secrets."""
    recipient = (to_email or "").strip()
    if not recipient or "@" not in recipient:
        return False, "Please enter a valid recipient email address."
    return send_email(
        recipient,
        "CodeMentor AI – Email Delivery Test",
        "<p>Your <strong>CodeMentor AI</strong> transactional email integration is working!</p>",
        "Your CodeMentor AI transactional email integration is working!",
    )

