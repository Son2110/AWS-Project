"""Structured JSON logger with sensitive-field redaction."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

REDACTED = "[REDACTED]"
SENSITIVE_KEYS = frozenset(
    {
        "privatekey",
        "private_key",
        "certificatepem",
        "password",
        "newpassword",
        "new_password",
        "oldpassword",
        "temporarypassword",
        "authorization",
        "token",
        "id_token",
        "access_token",
        "refresh_token",
        "session",
        "code",
        "confirmationcode",
        "secret",
        "client_secret",
    }
)


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: (REDACTED if str(k).lower() in SENSITIVE_KEYS else _redact(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def log_event(level: str, message: str, **fields: Any) -> None:
    """Emit a single-line JSON log record safe for CloudWatch Logs."""
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "level": level.upper(),
        "message": message,
        "service": os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "smart-office"),
    }
    if fields:
        entry["data"] = _redact(fields)

    rendered = json.dumps(entry, default=str)
    logger = logging.getLogger("smart_office")
    if not logger.handlers:
        logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    lvl = getattr(logging, level.upper(), logging.INFO)
    logger.log(lvl, rendered)
