"""Shared SQLModel helpers."""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, Integer

# SQLite only auto-increments an INTEGER PRIMARY KEY, so BIGINT needs a variant.
BigIntPrimaryKey = BigInteger().with_variant(Integer, "sqlite")


def utcnow() -> datetime:
    """Current timezone-aware UTC timestamp."""
    return datetime.now(UTC)
