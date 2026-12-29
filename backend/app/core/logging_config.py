"""Centralized logging configuration with secret redaction for TrainTrack."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
import re
import sys
from typing import Any


_SECRET_PATTERNS = (
    # Redact credentials inside database URLs (e.g., postgresql+psycopg://user:pass@host/db)
    (re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:\s/]+:)([^@\s]+)(@)"), r"\1***\3"),
    # Redact Bearer / Authorization tokens
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE), r"\1***"),
    # Redact key=value secret assignments
    (
        re.compile(
            r"((?:password|passwd|secret|api[_-]?key|admin[_-]?key|token)\s*[=:]\s*)([^\s,;'\"]+)",
            re.IGNORECASE,
        ),
        r"\1***",
    ),
)

_CONFIGURED = False


def redact_secrets(text: str) -> str:
    """Mask URL credentials, bearer tokens, and secret assignments in log strings."""
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


class SecretRedactionFilter(logging.Filter):
    """Logging filter that strips sensitive values from formatted log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        sanitized = redact_secrets(message)
        if sanitized != message:
            record.msg = sanitized
            record.args = ()
        return True


class UtcTextFormatter(logging.Formatter):
    """Consistent UTC timestamped single-line text formatter."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        dt = datetime.fromtimestamp(record.created, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    def format(self, record: logging.LogRecord) -> str:
        formatted = super().format(record)
        return redact_secrets(formatted)


class JsonLogFormatter(logging.Formatter):
    """Structured JSON formatter suited for container log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        dt = datetime.fromtimestamp(record.created, tz=timezone.utc)
        payload: dict[str, Any] = {
            "timestamp": dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=True)


def configure_logging(
    level: str | None = None,
    log_format: str | None = None,
) -> None:
    """Configure root, traintrack.*, and uvicorn loggers consistently."""
    global _CONFIGURED

    resolved_level_name = (level or os.getenv("LOG_LEVEL", "INFO")).strip().upper()
    resolved_level = getattr(logging, resolved_level_name, logging.INFO)
    resolved_format = (log_format or os.getenv("LOG_FORMAT", "text")).strip().lower()

    formatter: logging.Formatter
    if resolved_format == "json":
        formatter = JsonLogFormatter()
    else:
        formatter = UtcTextFormatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
        )

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(resolved_level)
    handler.setFormatter(formatter)
    handler.addFilter(SecretRedactionFilter())

    root_logger = logging.getLogger()
    root_logger.setLevel(resolved_level)
    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    # Harmonize Uvicorn and TrainTrack loggers without double-printing
    for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access", "traintrack"):
        lg = logging.getLogger(logger_name)
        lg.setLevel(resolved_level)
        lg.handlers.clear()
        lg.propagate = True

    # Keep noisy HTTP client internals at WARNING unless DEBUG is explicitly requested
    if resolved_level > logging.DEBUG:
        for quiet_name in ("httpx", "httpcore", "urllib3"):
            logging.getLogger(quiet_name).setLevel(logging.WARNING)

    _CONFIGURED = True
