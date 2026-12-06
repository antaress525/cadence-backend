"""Runtime configuration read from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

_TRUE_VALUES = {"1", "true", "yes", "on", "oui"}


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in _TRUE_VALUES


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"{name} doit être un nombre.") from exc


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} doit être un entier.") from exc


@dataclass(frozen=True)
class Settings:
    """Browser and pacing settings for the DeepSeek worker."""

    headless: bool = False
    browser_profile: Path = Path(".playwright/deepseek-profile")
    browser_channel: str | None = None
    user_agent: str | None = None
    slow_mo_ms: int = 0
    deepseek_url: str = "https://chat.deepseek.com/"
    login_timeout_seconds: float = 300.0
    response_timeout_seconds: float = 600.0
    response_stable_seconds: float = 6.0
    min_delay_seconds: float = 60.0
    max_delay_seconds: float = 90.0

    def __post_init__(self) -> None:
        if self.login_timeout_seconds <= 0:
            raise ValueError("CADENCE_LOGIN_TIMEOUT_SECONDS doit être > 0.")
        if self.response_timeout_seconds <= 0:
            raise ValueError("CADENCE_RESPONSE_TIMEOUT_SECONDS doit être > 0.")
        if self.response_stable_seconds < 0:
            raise ValueError("CADENCE_RESPONSE_STABLE_SECONDS doit être >= 0.")
        if self.min_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("Les pauses doivent être >= 0.")
        if self.min_delay_seconds > self.max_delay_seconds:
            raise ValueError(
                "CADENCE_MIN_DELAY_SECONDS doit être inférieur ou égal à "
                "CADENCE_MAX_DELAY_SECONDS."
            )

    @classmethod
    def from_env(cls) -> "Settings":
        """Build settings from ``CADENCE_*`` environment variables."""
        channel = os.getenv("CADENCE_BROWSER_CHANNEL", "").strip()
        user_agent = os.getenv("CADENCE_USER_AGENT", "").strip()
        return cls(
            # The window stays open by default so the first login can be done
            # manually. Set CADENCE_HEADLESS=true once the profile is saved.
            headless=_env_bool("CADENCE_HEADLESS", False),
            browser_profile=Path(
                os.getenv(
                    "CADENCE_BROWSER_PROFILE",
                    ".playwright/deepseek-profile",
                )
            ).expanduser(),
            browser_channel=channel or None,
            user_agent=user_agent or None,
            slow_mo_ms=_env_int("CADENCE_SLOW_MO_MS", 0),
            deepseek_url=os.getenv(
                "CADENCE_DEEPSEEK_URL", "https://chat.deepseek.com/"
            ),
            login_timeout_seconds=_env_float(
                "CADENCE_LOGIN_TIMEOUT_SECONDS", 300.0
            ),
            response_timeout_seconds=_env_float(
                "CADENCE_RESPONSE_TIMEOUT_SECONDS", 600.0
            ),
            response_stable_seconds=_env_float(
                "CADENCE_RESPONSE_STABLE_SECONDS", 6.0
            ),
            min_delay_seconds=_env_float("CADENCE_MIN_DELAY_SECONDS", 60.0),
            max_delay_seconds=_env_float("CADENCE_MAX_DELAY_SECONDS", 90.0),
        )
