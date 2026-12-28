"""Tests for browser discovery and the manual login command."""

from pathlib import Path

import pytest

import app.worker.browser as browser_module
from app.core.config import Settings
from app.worker import login
from app.worker.browser import find_system_browser, uses_playwright_channel
from app.worker.login import build_login_command, resolve_login_browser


def test_executable_path_is_used_as_is(tmp_path: Path) -> None:
    browser = tmp_path / "custom-browser"
    browser.write_text("#!/bin/sh\n", encoding="utf-8")

    assert find_system_browser(str(browser)) == browser


def test_unknown_channel_returns_none(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        browser_module.shutil,
        "which",
        lambda _name: None,
    )
    monkeypatch.setattr(
        browser_module.platform,
        "system",
        lambda: "UnknownOS",
    )

    assert find_system_browser("does-not-exist") is None


def test_playwright_channel_detection() -> None:
    assert uses_playwright_channel("chrome")
    assert uses_playwright_channel("chromium")
    assert not uses_playwright_channel("brave")
    assert not uses_playwright_channel(None)


def test_login_command_has_no_automation_flags(tmp_path: Path) -> None:
    executable = tmp_path / "browser"
    command = build_login_command(
        executable, tmp_path / "profile", "https://chat.deepseek.com/"
    )

    assert command[0] == str(executable)
    assert f"--user-data-dir={tmp_path / 'profile'}" in command
    assert command[-1] == "https://chat.deepseek.com/"
    joined = " ".join(command)
    assert "AutomationControlled" not in joined
    assert "enable-automation" not in joined
    assert "remote-debugging" not in joined


def test_login_browser_defaults_to_playwright_chromium(
    tmp_path: Path,
) -> None:
    fallback = tmp_path / "chromium"
    fallback.write_text("#!/bin/sh\n", encoding="utf-8")
    settings = Settings()

    assert resolve_login_browser(settings, fallback) == fallback


def test_login_browser_uses_configured_channel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured = Path("/opt/brave-browser")
    monkeypatch.setattr(
        login, "find_system_browser", lambda channel: configured
    )
    settings = Settings(browser_channel="brave")

    assert resolve_login_browser(settings, Path("/fallback")) == configured
