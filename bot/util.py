"""Small shared helpers (UTC time)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def utcnow_iso() -> str:
    """Current UTC time as a sortable ISO-8601 string (seconds precision)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def iso_in_days(days: int) -> str:
    """UTC timestamp ``days`` in the future, same sortable ISO-8601 format."""
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")
