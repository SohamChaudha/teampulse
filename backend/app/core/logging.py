"""Structured audit logging with automatic secret redaction."""

import logging
import re
from typing import Any

SENSITIVE_KEYS = {
    "password",
    "password_hash",
    "token",
    "access_token",
    "refresh_token",
    "csrf_token",
    "secret",
    "jwt_secret_key",
    "authorization",
    "cookie",
    "set-cookie",
}

_TOKEN_PATTERN = re.compile(r"(Bearer\s+|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.?[A-Za-z0-9_-]*)", re.IGNORECASE)


def redact_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of metadata with sensitive fields masked."""
    sanitized: dict[str, Any] = {}
    for key, value in data.items():
        if key.lower() in SENSITIVE_KEYS:
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = redact_dict(value)
        elif isinstance(value, str):
            sanitized[key] = _TOKEN_PATTERN.sub("[REDACTED]", value)
        else:
            sanitized[key] = value
    return sanitized


def get_audit_logger() -> logging.Logger:
    """Configure and return the TeamPulse audit logger."""
    logger = logging.getLogger("teampulse.audit")
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def audit_log(event: str, **metadata: Any) -> None:
    """Emit a sanitized audit log entry."""
    logger = get_audit_logger()
    safe_meta = redact_dict(metadata)
    logger.info("event=%s details=%s", event, safe_meta)
