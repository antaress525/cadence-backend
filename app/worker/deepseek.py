"""Playwright driver for the DeepSeek web interface.

The browser uses a persistent profile so the first manual login is reused by
later runs. That first login happens in a normal, non-automated browser window
so DeepSeek's captcha accepts user input. Each task navigates back to the chat
root, which opens a new conversation and keeps the account history free of
context contamination.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from typing import Any

from playwright.async_api import (
    BrowserContext,
    Locator,
    Page,
    Playwright,
    async_playwright,
)
from playwright.async_api import (
    Error as PlaywrightError,
)
from selectolax.lexbor import LexborHTMLParser

from app.core.config import Settings
from app.worker.browser import find_system_browser, uses_playwright_channel
from app.worker.login import (
    LoginBrowserCancelled,
    LoginBrowserError,
    open_login_browser,
)

logger = logging.getLogger(__name__)

LOGIN_DETECTION_SECONDS = 15.0

INPUT_SELECTORS = (
    "#chat-input",
    "textarea[placeholder]",
    "textarea",
    '[contenteditable="true"][role="textbox"]',
    '[contenteditable="true"]',
)
SEND_SELECTORS = (
    'div[role="button"][aria-label*="send" i]',
    'button[aria-label*="send" i]',
    "div.ds-button--primary.ds-button--filled.ds-button--circle",
    'button[type="submit"]',
)
STOP_SELECTORS = (
    'div[role="button"][aria-label*="stop" i]',
    'button[aria-label*="stop" i]',
    'div[aria-label*="stop" i]',
    'button[aria-label*="arrêter" i]',
)

ANSWER_STATE_SCRIPT = """
(baseline) => {
    const blocks = Array.from(document.querySelectorAll('.ds-markdown'));
    const answers = blocks.filter((block) => {
        if (block.closest('.ds-think-content')) {
            return false;
        }
        let parent = block.parentElement;
        while (parent) {
            const className = typeof parent.className === 'string'
                ? parent.className
                : '';
            if (/think|reasoning|chain-of-thought/i.test(className)) {
                return false;
            }
            parent = parent.parentElement;
        }
        return true;
    });
    const leaves = answers.filter(
        (block) => !answers.some(
            (other) => other !== block && block.contains(other)
        )
    );
    const relevant = leaves.slice(Number(baseline) || 0);
    return {
        count: leaves.length,
        text: relevant.length
            ? relevant.map((element) => element.innerText).join('\\n\\n')
            : null,
        html: relevant.length
            ? relevant.map((element) => element.outerHTML).join('\\n')
            : null,
    };
}
"""

BLOCK_TAGS = (
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "pre",
    "blockquote",
    "table",
)
HEADING_PREFIXES = {
    "h1": "# ",
    "h2": "## ",
    "h3": "### ",
    "h4": "#### ",
    "h5": "##### ",
    "h6": "###### ",
}


class DeepSeekError(RuntimeError):
    """The DeepSeek interface could not produce an answer."""


class LoginRequired(DeepSeekError):
    """No usable DeepSeek session is available in the browser profile."""


class RunStopped(Exception):
    """The worker was asked to stop while a task was in progress."""


def html_to_text(html: str) -> str:
    """Turn the rendered assistant HTML into readable plain text.

    DeepSeek renders the answer as HTML. Selectolax extracts the block-level
    content (headings, paragraphs, list items and code blocks) so the stored
    article does not contain the web UI's markup.
    """
    tree = LexborHTMLParser(html)
    root = tree.body or tree.root
    if root is None:
        return ""

    for node in root.css("button, svg, style, script"):
        node.decompose()

    blocks: list[str] = []
    for node in root.css(",".join(BLOCK_TAGS)):
        if _has_block_ancestor(node):
            continue
        if node.tag == "pre":
            text = node.text(separator="", strip=False).strip("\n")
            if text.strip():
                blocks.append(f"```\n{text.rstrip()}\n```")
            continue
        if node.tag == "table":
            rows: list[str] = []
            for row in node.css("tr"):
                cells = [
                    " ".join(cell.text(separator="", strip=False).split())
                    for cell in row.css("td, th")
                ]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                blocks.append("\n".join(rows))
            continue

        text = " ".join(node.text(separator="", strip=False).split()).strip()
        if not text:
            continue
        if node.tag in HEADING_PREFIXES:
            text = f"{HEADING_PREFIXES[node.tag]}{text}"
        elif node.tag == "li":
            text = f"- {text}"
        elif node.tag == "blockquote":
            text = "\n".join(f"> {line}" for line in text.splitlines())
        blocks.append(text)

    if not blocks:
        # Fallback for unexpected markup without standard block elements.
        fallback = root.text(separator="", strip=False)
        return " ".join(fallback.split())

    return "\n\n".join(blocks).strip()


def _has_block_ancestor(node: Any) -> bool:
    parent = node.parent
    while parent is not None:
        if parent.tag in BLOCK_TAGS:
            return True
        parent = parent.parent
    return False


class DeepSeekClient:
    """Open one persistent browser and generate answers task after task."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None

    async def __aenter__(self) -> "DeepSeekClient":
        settings = self._settings
        settings.browser_profile.mkdir(parents=True, exist_ok=True)

        self._playwright = await async_playwright().start()
        try:
            await self._start_context()
            await self._goto_home()
            await self._ensure_logged_in(lambda: False)
        except BaseException:
            await self.__aexit__(None, None, None)
            raise
        return self

    async def _start_context(self) -> None:
        assert self._playwright is not None
        settings = self._settings
        options: dict[str, Any] = {
            "user_data_dir": str(settings.browser_profile),
            "headless": settings.headless,
            "slow_mo": settings.slow_mo_ms,
            "viewport": {"width": 1400, "height": 900},
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        channel = settings.browser_channel
        if channel and uses_playwright_channel(channel):
            options["channel"] = channel
        elif channel:
            executable = find_system_browser(channel)
            if executable is None:
                raise DeepSeekError(
                    f"Browser '{channel}' not found. Install it or leave "
                    "CADENCE_BROWSER_CHANNEL empty to use Playwright's "
                    "bundled Chromium."
                )
            options["executable_path"] = str(executable)

        try:
            self._context = (
                await self._playwright.chromium.launch_persistent_context(
                    **options
                )
            )
        except PlaywrightError as exc:
            self._context = None
            raise DeepSeekError(
                "Could not launch the Playwright browser. Make sure "
                "Chromium is installed with `uv run playwright install "
                "chromium`."
            ) from exc
        pages = self._context.pages
        self._page = pages[0] if pages else await self._context.new_page()

    async def _close_context(self) -> None:
        if self._context is not None:
            with suppress(PlaywrightError):
                await self._context.close()
        self._context = None
        self._page = None

    async def __aexit__(
        self,
        _exc_type: object,
        _exc: object,
        _traceback: object,
    ) -> None:
        await self._close_context()
        await self._stop_playwright()

    async def _stop_playwright(self) -> None:
        if self._playwright is not None:
            with suppress(PlaywrightError):
                await self._playwright.stop()
            self._playwright = None

    async def generate(
        self,
        prompt: str,
        *,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> str:
        """Start a new chat, send ``prompt`` and return the final answer."""
        await self._open_new_chat(should_stop)
        baseline = await self._answer_count()
        await self._send_prompt(prompt, baseline, should_stop)
        return await self._wait_for_answer(baseline, should_stop)

    async def _open_new_chat(self, should_stop: Callable[[], bool]) -> None:
        assert self._page is not None
        if should_stop():
            raise RunStopped
        await self._goto_home()
        await self._ensure_logged_in(should_stop)

    async def _goto_home(self) -> None:
        assert self._page is not None
        try:
            await self._page.goto(
                self._settings.deepseek_url,
                wait_until="domcontentloaded",
                timeout=60_000,
            )
        except PlaywrightError as exc:
            raise DeepSeekError("Navigation to DeepSeek failed.") from exc

    async def _wait_for_chat_input(
        self, should_stop: Callable[[], bool], *, timeout: float
    ) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            if should_stop():
                raise RunStopped
            if await self._find_visible(INPUT_SELECTORS) is not None:
                return True
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(0.5)

    async def _ensure_logged_in(self, should_stop: Callable[[], bool]) -> None:
        if await self._wait_for_chat_input(
            should_stop, timeout=LOGIN_DETECTION_SECONDS
        ):
            return
        if self._settings.headless:
            raise LoginRequired(
                "No valid DeepSeek session in the profile. Run once with "
                "CADENCE_HEADLESS=false to sign in."
            )
        await self._login_with_normal_browser(should_stop)

    async def _login_with_normal_browser(
        self, should_stop: Callable[[], bool]
    ) -> None:
        settings = self._settings
        await self._close_context()
        logger.warning(
            "Connexion DeepSeek requise. Un navigateur standard va s'ouvrir "
            "(profil persistant, %s s maximum). Connectez-vous, résolvez le "
            "captcha, puis fermez la fenêtre pour poursuivre.",
            int(settings.login_timeout_seconds),
        )
        fallback = (
            self._playwright.chromium.executable_path
            if self._playwright is not None
            else None
        )
        try:
            await open_login_browser(
                settings,
                should_stop=should_stop,
                fallback_executable=fallback,
            )
        except LoginBrowserCancelled as exc:
            raise RunStopped from exc
        except LoginBrowserError as exc:
            raise LoginRequired(str(exc)) from exc

        await self._start_context()
        await self._goto_home()
        if not await self._wait_for_chat_input(
            should_stop, timeout=LOGIN_DETECTION_SECONDS
        ):
            raise LoginRequired(
                "DeepSeek login not detected after the browser closed. "
                "Restart the batch to sign in again."
            )

    async def _send_prompt(
        self,
        prompt: str,
        baseline: int,
        should_stop: Callable[[], bool],
    ) -> None:
        if should_stop():
            raise RunStopped
        input_box = await self._find_visible(INPUT_SELECTORS)
        if input_box is None:
            raise LoginRequired(
                "The DeepSeek input box could not be found; the session "
                "has probably expired."
            )

        try:
            await input_box.click()
            await input_box.fill(prompt)
            await asyncio.sleep(0.4)
            send_button = await self._find_visible(SEND_SELECTORS)
            if send_button is not None:
                try:
                    await send_button.click(timeout=5_000)
                except PlaywrightError:
                    await input_box.press("Enter")
            else:
                await input_box.press("Enter")
            if await self._wait_for_submission(
                input_box, baseline, should_stop
            ):
                return
            # Some UI revisions keep the button disabled; Enter is the
            # fallback that always reaches the textarea.
            await input_box.press("Enter")
            if await self._wait_for_submission(
                input_box, baseline, should_stop
            ):
                return
        except PlaywrightError as exc:
            raise DeepSeekError(
                "Could not send the prompt to DeepSeek."
            ) from exc

        raise DeepSeekError(
            "The prompt could not be sent: the input box remained filled."
        )

    async def _wait_for_submission(
        self,
        input_box: Locator,
        baseline: int,
        should_stop: Callable[[], bool],
    ) -> bool:
        for _ in range(20):
            if should_stop():
                raise RunStopped
            await asyncio.sleep(0.25)
            if not await self._input_text(input_box):
                return True
            state = await self._answer_state(baseline)
            if int(state["count"]) > baseline:
                return True
            if await self._is_generating():
                return True
        return False

    async def _input_text(self, input_box: Locator) -> str:
        try:
            content = await input_box.evaluate(
                """(element) => element.tagName.toLowerCase() === 'textarea'
                    ? element.value
                    : element.innerText"""
            )
        except PlaywrightError:
            return ""
        return str(content)

    async def _answer_count(self) -> int:
        state = await self._answer_state(0)
        return int(state["count"])

    async def _answer_state(self, baseline: int = 0) -> dict[str, Any]:
        assert self._page is not None
        try:
            state = await self._page.evaluate(ANSWER_STATE_SCRIPT, baseline)
        except PlaywrightError as exc:
            raise DeepSeekError(
                "Could not read the DeepSeek conversation."
            ) from exc
        return state

    async def _wait_for_answer(
        self,
        baseline: int,
        should_stop: Callable[[], bool],
    ) -> str:
        assert self._page is not None
        settings = self._settings
        loop = asyncio.get_running_loop()
        deadline = loop.time() + settings.response_timeout_seconds
        last_text: str | None = None
        stable_since: float | None = None
        last_html: str | None = None

        while loop.time() < deadline:
            if should_stop():
                raise RunStopped

            state = await self._answer_state(baseline)
            if int(state["count"]) > baseline:
                text = str(state["text"] or "")
                html = state["html"]
                if text.strip():
                    last_html = str(html or "")
                    if text == last_text and not await self._is_generating():
                        if stable_since is None:
                            stable_since = loop.time()
                        elif (
                            loop.time() - stable_since
                            >= settings.response_stable_seconds
                        ):
                            content = html_to_text(last_html)
                            if not content.strip():
                                raise DeepSeekError(
                                    "DeepSeek generation produced an "
                                    "empty response."
                                )
                            return content
                    else:
                        stable_since = None
                    last_text = text
                else:
                    stable_since = None
            await asyncio.sleep(0.75)

        raise DeepSeekError(
            "DeepSeek did not finish generating after "
            f"{int(settings.response_timeout_seconds)} s."
        )

    async def _is_generating(self) -> bool:
        assert self._page is not None
        for selector in STOP_SELECTORS:
            locator = self._page.locator(selector)
            try:
                if await locator.count() and await locator.first.is_visible():
                    return True
            except PlaywrightError:
                continue
        return False

    async def _find_visible(
        self, selectors: tuple[str, ...]
    ) -> Locator | None:
        assert self._page is not None
        for selector in selectors:
            locator = self._page.locator(selector).first
            try:
                if await locator.is_visible():
                    return locator
            except PlaywrightError:
                continue
        return None
