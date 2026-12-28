"""Shared search helpers."""

ESCAPE = "\\"


def like_pattern(search: str) -> str:
    """Build a LIKE pattern that treats user wildcards as literal text."""
    escaped = (
        search.replace(ESCAPE, ESCAPE * 2)
        .replace("%", f"{ESCAPE}%")
        .replace("_", f"{ESCAPE}_")
    )
    return f"%{escaped}%"
