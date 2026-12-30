"""Errors of the source clients, classified so that Temporal can retry the right ones (#15)."""

from __future__ import annotations

from datetime import timedelta

from .models import RETRYABLE_ERROR_TYPES, ErrorType, Source


class SourceError(Exception):
    """A source could not answer. `error_type` says how; `retry_after` is the source's own hint."""

    def __init__(self, source: Source, error_type: ErrorType, message: str, retry_after: timedelta | None = None):
        super().__init__(f"{source}: {message}")
        self.source = source
        self.error_type = error_type
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        return self.error_type in RETRYABLE_ERROR_TYPES


def retry_after_from_header(value: str | None) -> timedelta | None:
    """A Retry-After header in seconds (the HTTP-date form is ignored); capped at 60 s."""
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    if seconds < 0:
        return None
    return timedelta(seconds=min(seconds, 60))
