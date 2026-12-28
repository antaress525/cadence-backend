"""Manual DeepSeek login in a normal browser window.

DeepSeek's captcha can refuse input from a Playwright-controlled browser
because automation is detectable. This helper launches the same browser
binary as a plain subprocess on the persistent profile — no remote debugging
port, no automation flags — so the human verification can be solved normally.
The worker then reuses the cookies saved in that profile.

Run it directly before a batch::

    uv run python -m app.worker.login

The worker also calls it automatically when it needs an interactive login.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from playwright.async_api import async_playwright

from app.core.config import Settings
from app.worker.browser import find_system_browser

logger = logging.getLogger(__name__)


class LoginBrowserError(RuntimeError):
    """The normal login browser could not be opened or finished."""


class LoginBrowserTimeout(LoginBrowserError):
    """The login browser was still open when the time limit was reached."""


class LoginBrowserCancelled(LoginBrowserError):
    """The batch was stopped while waiting for the login browser."""


def resolve_login_browser(
    settings: Settings, fallback_executable: str | Path | None = None
) -> Path | None:
    """Pick the browser binary used for the manual login window.

    It mirrors the worker's choice so both use the same engine and profile:
    Playwright channels such as ``chrome`` resolve to the installed browser,
    custom channels (``brave``, a path, ...) resolve to their executable, and
    the default is Playwright's bundled Chromium.
    """
    channel = settings.browser_channel
    bundled_channels = {"chromium", "chromium-tip-of-tree"}
    if channel and channel.strip().lower() in bundled_channels:
        browser = None
    else:
        browser = find_system_browser(channel) if channel else None
    if browser is not None:
        return browser
    if fallback_executable:
        fallback = Path(fallback_executable)
        if fallback.is_file():
            return fallback
    return None


async def _bundled_chromium_executable() -> Path | None:
    playwright = await async_playwright().start()
    try:
        executable = Path(playwright.chromium.executable_path)
        return executable if executable.is_file() else None
    finally:
        with suppress(Exception):
            await playwright.stop()


def build_login_command(
    executable: Path, profile: Path, url: str
) -> list[str]:
    """Build a plain browser command line, free of automation flags."""
    return [
        str(executable),
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-search-engine-choice-screen",
        url,
    ]


async def open_login_browser(
    settings: Settings,
    *,
    should_stop: Callable[[], bool] = lambda: False,
    fallback_executable: str | Path | None = None,
) -> None:
    """Open DeepSeek in a normal browser and wait for the user to close it.

    The browser runs as an independent process sharing the worker's profile.
    Once the user has logged in and closed the window, the profile contains
    the session cookies and Playwright can reuse them.
    """
    executable = resolve_login_browser(settings, fallback_executable)
    if executable is None:
        executable = await _bundled_chromium_executable()
    if executable is None:
        raise LoginBrowserError(
            "No browser available for the manual login. Install one or run "
            "`uv run playwright install chromium`."
        )

    profile = settings.browser_profile.expanduser().resolve()
    profile.mkdir(parents=True, exist_ok=True)
    command = build_login_command(executable, profile, settings.deepseek_url)
    logger.info(
        "Ouverture du navigateur de connexion (%s) sur le profil %s.",
        executable,
        profile,
    )

    try:
        process = await asyncio.create_subprocess_exec(*command)
    except OSError as exc:
        raise LoginBrowserError(
            f"Could not launch the login browser ({executable}): {exc}"
        ) from exc

    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.login_timeout_seconds
    try:
        while True:
            if should_stop():
                raise LoginBrowserCancelled(
                    "Stop requested during the manual login."
                )
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise LoginBrowserTimeout(
                    "DeepSeek login not completed after "
                    f"{int(settings.login_timeout_seconds)} s. Sign in in "
                    "the open browser, close the window, then restart the "
                    "batch."
                )
            try:
                await asyncio.wait_for(
                    process.wait(), timeout=min(0.5, remaining)
                )
                break
            except TimeoutError:
                continue
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
            with suppress(TimeoutError, ProcessLookupError):
                await asyncio.wait_for(process.wait(), timeout=10)

    if process.returncode:
        raise LoginBrowserError(
            "The login browser exited with code "
            f"{process.returncode}. Check that no other browser or worker "
            f"is already using the profile {profile}."
        )


async def _main() -> int:
    logging.basicConfig(level=logging.INFO)
    settings = Settings.from_env()
    print(
        "Un navigateur va s'ouvrir sur DeepSeek. Connectez-vous (et résolvez "
        "le captcha), puis fermez la fenêtre pour enregistrer la session."
    )
    try:
        await open_login_browser(settings)
    except LoginBrowserError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(
        "Fenêtre fermée. La session est enregistrée dans "
        f"{settings.browser_profile}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
