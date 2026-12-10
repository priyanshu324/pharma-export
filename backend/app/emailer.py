"""Transactional email.

The "console" backend (development and tests only) logs each message and keeps
it in the `email_outbox` collection so links can be opened locally. Production
requires SMTP settings; no sender address is hard-coded.
"""

import asyncio
import logging
import smtplib
from datetime import UTC, datetime
from email.message import EmailMessage

from pymongo.asynchronous.database import AsyncDatabase

from .config import Settings

log = logging.getLogger("app.email")


def _send_smtp(settings: Settings, to: str, subject: str, text: str) -> None:
    msg = EmailMessage()
    msg["From"] = settings.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    with smtplib.SMTP(settings.smtp_host or "", settings.smtp_port, timeout=20) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()
        if settings.smtp_username:
            smtp.login(settings.smtp_username, settings.smtp_password or "")
        smtp.send_message(msg)


async def send(db: AsyncDatabase, settings: Settings, *, to: str, subject: str, text: str, raise_errors: bool = False) -> None:
    """Send one message. Failures are logged and swallowed unless `raise_errors` (staff notifications record them)."""
    if settings.email_backend == "smtp":
        try:
            await asyncio.to_thread(_send_smtp, settings, to, subject, text)
        except (OSError, smtplib.SMTPException):
            # Never leak delivery failures to the requester (it would reveal account existence).
            log.exception("Email delivery failed (subject=%r)", subject)
            if raise_errors:
                raise
        return
    log.info("Email (console backend) to=%s subject=%r\n%s", to, subject, text)
    await db.email_outbox.insert_one({"to": to, "subject": subject, "text": text, "created_at": datetime.now(UTC)})
