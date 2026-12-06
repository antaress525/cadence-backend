"""Tests for the environment-driven runtime settings."""

import pytest

from settings import Settings

_CADENCE_VARS = (
    "CADENCE_HEADLESS",
    "CADENCE_BROWSER_PROFILE",
    "CADENCE_BROWSER_CHANNEL",
    "CADENCE_USER_AGENT",
    "CADENCE_SLOW_MO_MS",
    "CADENCE_DEEPSEEK_URL",
    "CADENCE_LOGIN_TIMEOUT_SECONDS",
    "CADENCE_RESPONSE_TIMEOUT_SECONDS",
    "CADENCE_RESPONSE_STABLE_SECONDS",
    "CADENCE_MIN_DELAY_SECONDS",
    "CADENCE_MAX_DELAY_SECONDS",
)


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _CADENCE_VARS:
        monkeypatch.delenv(name, raising=False)


def test_user_agent_is_optional() -> None:
    assert Settings.from_env().user_agent is None


def test_user_agent_is_read_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "CADENCE_USER_AGENT",
        "  Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0.0.0  ",
    )

    settings = Settings.from_env()

    assert settings.user_agent == (
        "Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0.0.0"
    )


def test_blank_user_agent_is_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CADENCE_USER_AGENT", "   ")

    assert Settings.from_env().user_agent is None
