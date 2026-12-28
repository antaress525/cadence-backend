"""Browser executable discovery shared by the login window and Playwright."""

from __future__ import annotations

import platform
import shutil
from pathlib import Path

# Channel names natively understood by Playwright's chromium launcher. A
# channel like ``brave`` is not known to Playwright and is resolved to an
# executable path instead.
PLAYWRIGHT_CHANNELS = frozenset(
    {
        "chrome",
        "chrome-beta",
        "chrome-dev",
        "chrome-canary",
        "msedge",
        "msedge-beta",
        "msedge-dev",
        "msedge-canary",
        "chromium",
        "chromium-tip-of-tree",
    }
)

_ALIASES: dict[str, tuple[str, ...]] = {
    "chrome": ("google-chrome", "google-chrome-stable", "chrome"),
    "google-chrome": ("google-chrome", "google-chrome-stable", "chrome"),
    "google-chrome-stable": (
        "google-chrome",
        "google-chrome-stable",
        "chrome",
    ),
    "chromium": ("chromium", "chromium-browser"),
    "chromium-browser": ("chromium", "chromium-browser"),
    "brave": ("brave-browser", "brave"),
    "brave-browser": ("brave-browser", "brave"),
    "msedge": ("microsoft-edge", "microsoft-edge-stable", "msedge"),
    "microsoft-edge": (
        "microsoft-edge",
        "microsoft-edge-stable",
        "msedge",
    ),
    "edge": ("microsoft-edge", "microsoft-edge-stable", "msedge"),
    "vivaldi": ("vivaldi-stable", "vivaldi"),
    "vivaldi-stable": ("vivaldi-stable", "vivaldi"),
}

_MACOS_PATHS: dict[str, str] = {
    "chrome": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome": (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    ),
    "google-chrome-stable": (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    ),
    "chromium": "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "chromium-browser": "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "brave": "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "brave-browser": (
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"
    ),
    "msedge": "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "microsoft-edge": (
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"
    ),
    "edge": "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "vivaldi": ("/Applications/Vivaldi.app/Contents/MacOS/Vivaldi"),
    "vivaldi-stable": ("/Applications/Vivaldi.app/Contents/MacOS/Vivaldi"),
}

_WINDOWS_PATHS: dict[str, tuple[str, ...]] = {
    "chrome": (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ),
    "google-chrome": (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ),
    "google-chrome-stable": (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ),
    "chromium": (
        r"C:\Program Files\Chromium\Application\chrome.exe",
        r"C:\Program Files (x86)\Chromium\Application\chrome.exe",
    ),
    "chromium-browser": (
        r"C:\Program Files\Chromium\Application\chrome.exe",
        r"C:\Program Files (x86)\Chromium\Application\chrome.exe",
    ),
    "brave": (
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application"
        r"\brave.exe",
    ),
    "brave-browser": (
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application"
        r"\brave.exe",
    ),
    "msedge": (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ),
    "microsoft-edge": (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ),
    "edge": (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ),
    "vivaldi": (
        r"C:\Program Files\Vivaldi\Application\vivaldi.exe",
        r"C:\Program Files (x86)\Vivaldi\Application\vivaldi.exe",
    ),
    "vivaldi-stable": (
        r"C:\Program Files\Vivaldi\Application\vivaldi.exe",
        r"C:\Program Files (x86)\Vivaldi\Application\vivaldi.exe",
    ),
}


def uses_playwright_channel(channel: str | None) -> bool:
    """Whether ``channel`` is a browser channel Playwright can launch."""
    return bool(channel) and channel.strip().lower() in PLAYWRIGHT_CHANNELS


def _alias_names(alias: str) -> tuple[str, ...]:
    key = alias.strip().lower()
    return _ALIASES.get(key, (key,))


def _platform_paths(alias: str) -> list[Path]:
    key = alias.strip().lower()
    system = platform.system()
    if system == "Darwin":
        path = _MACOS_PATHS.get(key)
        return [Path(path)] if path else []
    if system == "Windows":
        return [Path(path) for path in _WINDOWS_PATHS.get(key, ())]
    paths: list[Path] = []
    for name in _alias_names(key):
        paths.extend(
            [
                Path("/usr/bin") / name,
                Path("/usr/local/bin") / name,
                Path("/snap/bin") / name,
            ]
        )
    return paths


def find_system_browser(channel: str | None = None) -> Path | None:
    """Resolve an installed Chromium-based browser to its executable.

    ``channel`` may be a path to an executable, a browser name such as
    ``chrome``, ``brave`` or ``msedge``. When omitted, common installed
    browsers are probed. ``None`` is returned when nothing matches.
    """
    if channel:
        expanded = Path(channel).expanduser()
        if expanded.is_file():
            return expanded
        for name in _alias_names(channel):
            found = shutil.which(name)
            if found:
                return Path(found)
        for candidate in _platform_paths(channel):
            if candidate.is_file():
                return candidate
        return None

    for alias in ("chrome", "chromium", "brave", "msedge", "vivaldi"):
        for name in _alias_names(alias):
            found = shutil.which(name)
            if found:
                return Path(found)
        for candidate in _platform_paths(alias):
            if candidate.is_file():
                return candidate
    return None
