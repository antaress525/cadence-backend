"""Playwright driver for the DeepSeek web interface.

The browser uses a persistent profile so the first manual login is reused by
later runs. Each task navigates back to the chat root, which opens a new
conversation and keeps the account history free of context contamination.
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

from settings import Settings

logger = logging.getLogger(__name__)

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
        options: dict[str, Any] = {
            "user_data_dir": str(settings.browser_profile),
            "headless": settings.headless,
            "slow_mo": settings.slow_mo_ms,
            "viewport": {"width": 1400, "height": 900},
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        if settings.browser_channel:
            options["channel"] = settings.browser_channel
        if settings.user_agent:
            options["user_agent"] = settings.user_agent

        try:
            self._context = (
                await self._playwright.chromium.launch_persistent_context(
                    **options
                )
            )
        except PlaywrightError as exc:
            await self._stop_playwright()
            raise DeepSeekError(
                "Impossible de lancer le navigateur Playwright. Vérifiez "
                "que Chromium est installé avec `uv run playwright install "
                "chromium`."
            ) from exc
        except BaseException:
            await self._stop_playwright()
            raise

        pages = self._context.pages
        try:
            self._page = pages[0] if pages else await self._context.new_page()
            await self._page.goto(
                settings.deepseek_url,
                wait_until="domcontentloaded",
                timeout=60_000,
            )
            await self._ensure_logged_in(lambda: False)
        except BaseException:
            await self.__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(
        self,
        _exc_type: object,
        _exc: object,
        _traceback: object,
    ) -> None:
        if self._context is not None:
            with suppress(PlaywrightError):
                await self._context.close()
            self._context = None
        await self._stop_playwright()
        self._page = None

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
        try:
            await self._page.goto(
                self._settings.deepseek_url,
                wait_until="domcontentloaded",
                timeout=60_000,
            )
        except PlaywrightError as exc:
            raise DeepSeekError(
                "La navigation vers DeepSeek a échoué."
            ) from exc
        await self._ensure_logged_in(should_stop)

    async def _ensure_logged_in(self, should_stop: Callable[[], bool]) -> None:
        assert self._page is not None
        settings = self._settings
        timeout = settings.login_timeout_seconds
        if settings.headless:
            timeout = min(timeout, 15.0)

        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        announced = False
        while loop.time() < deadline:
            if should_stop():
                raise RunStopped
            if await self._find_visible(INPUT_SELECTORS) is not None:
                return
            if not announced:
                announced = True
                if settings.headless:
                    raise LoginRequired(
                        "Aucune session DeepSeek valide dans le profil. "
                        "Lancez une première fois avec "
                        "CADENCE_HEADLESS=false pour vous connecter."
                    )
                logger.warning(
                    "Connectez-vous à DeepSeek dans la fenêtre ouverte "
                    "(profil persistant, %s s maximum).",
                    int(timeout),
                )
            await asyncio.sleep(1.0)

        raise LoginRequired(
            "Connexion à DeepSeek non détectée après "
            f"{int(timeout)} s. Connectez-vous dans la fenêtre ouverte, "
            "puis relancez le lot."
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
                "Le champ de saisie DeepSeek est introuvable ; la session "
                "a probablement expiré."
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
                "Impossible d'envoyer le prompt à DeepSeek."
            ) from exc

        raise DeepSeekError(
            "Le prompt n'a pas pu être envoyé : le champ de saisie est "
            "resté rempli."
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
                "Impossible de lire la conversation DeepSeek."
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
                                    "La génération DeepSeek a produit une "
                                    "réponse vide."
                                )
                            return content
                    else:
                        stable_since = None
                    last_text = text
                else:
                    stable_since = None
            await asyncio.sleep(0.75)

        raise DeepSeekError(
            "DeepSeek n'a pas terminé la génération après "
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
