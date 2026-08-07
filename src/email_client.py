from __future__ import annotations

import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

import httpx

from .config_loader import load_settings
from .utils.logging import get_logger

logger = get_logger("email")


class EmailClient:
    """Minimal transactional email client.

    Providers:
      - ``console``: logs the message and records it in ``self.sent`` (dev/tests)
      - ``smtp``: SMTP with STARTTLS (self-hosted)
      - ``resend``: Resend HTTP API
    """

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        cfg = cfg or load_settings().email
        self.provider = os.environ.get("FPA_EMAIL_PROVIDER", cfg.get("provider", "console"))
        self.from_addr = os.environ.get("FPA_EMAIL_FROM", cfg.get("from", "noreply@example.com"))
        self.base_url = os.environ.get("FPA_BASE_URL", cfg.get("base_url", "http://localhost:8000"))
        self.verify_path = cfg.get("verify_path", "/auth/verify")
        self.smtp_host = os.environ.get("FPA_SMTP_HOST", cfg.get("smtp_host", ""))
        self.smtp_port = int(os.environ.get("FPA_SMTP_PORT", cfg.get("smtp_port", 587)))
        self.smtp_user = os.environ.get("FPA_SMTP_USER", cfg.get("smtp_user", ""))
        self.smtp_password = os.environ.get("FPA_SMTP_PASSWORD", cfg.get("smtp_password", ""))
        self.resend_api_key = os.environ.get("FPA_RESEND_API_KEY", cfg.get("resend_api_key", ""))
        # Debug store populated in console mode (used by tests / local dev).
        self.sent: list[dict[str, Any]] = []
        self._validate_config()

    def _validate_config(self) -> None:
        """Fail fast when a non-console provider is missing its credentials."""
        if self.provider == "smtp" and not self.smtp_host:
            raise ValueError("FPA_SMTP_HOST is required when FPA_EMAIL_PROVIDER=smtp.")
        if self.provider == "resend" and not self.resend_api_key:
            raise ValueError("FPA_RESEND_API_KEY is required when FPA_EMAIL_PROVIDER=resend.")

    def verification_url(self, token: str) -> str:
        # When a frontend origin is configured, magic links land on the frontend
        # verification page; otherwise they point at the API verify endpoint.
        frontend = os.environ.get(
            "FPA_FRONTEND_ORIGIN",
            (load_settings().auth or {}).get("frontend_origin", ""),
        )
        if frontend:
            return f"{frontend.rstrip('/')}/verify-email?token={token}"
        base = self.base_url.rstrip("/")
        path = self.verify_path if self.verify_path.startswith("/") else f"/{self.verify_path}"
        return f"{base}{path}?token={token}"

    def send(self, to: str, subject: str, html: str, text: str | None = None) -> bool:
        text = text or "Please view this email in an HTML-capable client."
        if self.provider == "console":
            self.sent.append({"to": to, "subject": subject, "html": html, "text": text})
            logger.info("email_console", to=to, subject=subject)
            return True
        if self.provider == "smtp":
            return self._send_smtp(to, subject, html, text)
        if self.provider == "resend":
            return self._send_resend(to, subject, html, text)
        logger.warning("email_unknown_provider", provider=self.provider)
        return False

    def send_verification(self, to: str, verify_url: str) -> bool:
        html = (
            "<html><body>"
            "<p>Hi,</p>"
            "<p>Verify your email to activate your account by clicking the link below:</p>"
            f'<p><a href="{verify_url}">Verify email</a></p>'
            "<p>If you did not sign up, you can safely ignore this email.</p>"
            "</body></html>"
        )
        return self.send(
            to,
            subject="Verify your email",
            html=html,
            text=f"Verify your email: {verify_url}",
        )

    def _send_smtp(self, to: str, subject: str, html: str, text: str) -> bool:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self.from_addr
        msg["To"] = to
        msg.attach(MIMEText(text, "plain"))
        msg.attach(MIMEText(html, "html"))
        try:
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=15) as server:
                server.ehlo()
                server.starttls()
                server.ehlo()
                if self.smtp_user:
                    server.login(self.smtp_user, self.smtp_password)
                server.sendmail(self.from_addr, [to], msg.as_string())
            return True
        except Exception:  # noqa: BLE001
            logger.exception("email_smtp_failed", to=to)
            return False

    def _send_resend(self, to: str, subject: str, html: str, text: str) -> bool:
        try:
            resp = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {self.resend_api_key}"},
                json={
                    "from": self.from_addr,
                    "to": [to],
                    "subject": subject,
                    "html": html,
                    "text": text,
                },
                timeout=15,
            )
            if resp.status_code >= 400:
                logger.warning("email_resend_failed", to=to, status=resp.status_code)
                return False
            return True
        except Exception:  # noqa: BLE001
            logger.exception("email_resend_error", to=to)
            return False


_client: EmailClient | None = None


def get_email_client() -> EmailClient:
    """Module-level singleton EmailClient (overrideable for tests)."""
    global _client
    if _client is None:
        _client = EmailClient()
    return _client
