"""Widget mode (experimental): drive a public website's chat widget in headless Chromium.

For each message: open the page (or reuse the session's page), type into WIDGET_INPUT_SELECTOR,
press send, wait until a new element matching WIDGET_REPLY_SELECTOR appears and its text stops
changing for WIDGET_SETTLE_MS, then return that text.

* session_id -> one browser page per session, so the widget's own memory carries the
  conversation (multi-turn tests work). Pages close after SESSION_TTL_S or when there are
  more than MAX_SESSIONS. No session_id -> a fresh page per message, closed afterwards.
* The `history` field of /chat is ignored here: the widget keeps its own history.
* Only test widgets you are allowed to test, and respect the site's terms and rate limits.
  Selectors break when the site changes its HTML: re-check them in the browser dev tools.

* WIDGET_STORAGE_STATE: cookies/local storage saved by `chat-wrapper-widget login`, loaded
  into every page, for widgets that only answer signed-in visitors.
* health_check(): launches the browser, opens WIDGET_URL and looks for the selectors. Served at
  GET /health?check=true and by `chat-wrapper-widget check`.

Needs:  uv sync --extra widget  &&  uv run playwright install --with-deps chromium
        (or WIDGET_BROWSER_CHANNEL=chrome / msedge to use a browser that is already installed)
"""
import asyncio
import logging
import time
from collections import OrderedDict
from pathlib import Path

from chat_wrapper.config import Settings
from chat_wrapper.llm_backend import UpstreamError

log = logging.getLogger("chat_wrapper.widget")


class WidgetBackend:
    def __init__(self, s: Settings):
        self.s = s
        self._pw = None
        self._browser = None
        self._start_lock = asyncio.Lock()
        self._pages: OrderedDict[str, tuple[float, object, asyncio.Lock]] = OrderedDict()
        self._slots = asyncio.Semaphore(s.max_concurrent)

    async def _ensure_browser(self):
        async with self._start_lock:
            if self._browser is None:
                try:
                    from playwright.async_api import async_playwright
                except ImportError:
                    raise UpstreamError(500, "Widget mode needs Playwright: uv sync --extra widget, "
                                             "then uv run playwright install chromium") from None
                self._pw = await async_playwright().start()
                try:
                    self._browser = await self._pw.chromium.launch(
                        headless=self.s.widget_headless, channel=self.s.widget_browser_channel or None)
                except Exception as e:
                    await self._pw.stop()
                    self._pw = None
                    hint = (f"is {self.s.widget_browser_channel} installed?" if self.s.widget_browser_channel
                            else "run: uv run playwright install chromium, or set WIDGET_BROWSER_CHANNEL=chrome")
                    raise UpstreamError(500, f"The browser didn't start ({type(e).__name__}); {hint}") from None
        return self._browser

    @property
    def browser_running(self) -> bool:
        return self._browser is not None and self._browser.is_connected()

    def _storage_state(self) -> str | None:
        path = self.s.widget_storage_state
        if not path:
            return None
        if not Path(path).is_file():
            raise UpstreamError(500, f"WIDGET_STORAGE_STATE file {path!r} not found: "
                                     "run `uv run chat-wrapper-widget login` first")
        return path

    async def health_check(self) -> dict:
        """Start the browser, open the page, find the selectors. Never raises; says what failed."""
        out: dict = {"browser": "not started", "page": "not opened", "input_found": False,
                     "signed_in_state": bool(self.s.widget_storage_state)}
        page = None
        try:
            browser = await self._ensure_browser()
            out["browser"] = f"ok ({browser.browser_type.name} {browser.version})"
            page = await self._new_page()
            out["page"] = "ok"
            root = self._root(page)
            timeout = min(self.s.widget_reply_timeout_s, 10) * 1000
            try:
                await root.locator(self.s.widget_input_selector).first.wait_for(state="visible", timeout=timeout)
                out["input_found"] = True
            except Exception:
                out["error"] = "WIDGET_INPUT_SELECTOR matched nothing visible on the page"
            if self.s.widget_send_selector and out["input_found"]:
                out["send_found"] = await root.locator(self.s.widget_send_selector).count() > 0
                if not out["send_found"]:
                    out["error"] = "WIDGET_SEND_SELECTOR matched nothing"
            out["replies_on_page"] = await root.locator(self.s.widget_reply_selector).count()
        except UpstreamError as e:
            out["error"] = e.message
        except Exception as e:               # navigation errors, bad selectors, closed browser
            out["error"] = f"{type(e).__name__}: {str(e).splitlines()[0][:200] if str(e) else ''}".rstrip(": ")
        finally:
            if page is not None:
                await _close_page(page)
        out["ok"] = "error" not in out
        return out

    async def aclose(self) -> None:
        for _, page, _ in self._pages.values():
            await _close_page(page)
        self._pages.clear()
        if self._browser is not None:
            await self._browser.close()
        if self._pw is not None:
            await self._pw.stop()

    async def _new_page(self):
        browser = await self._ensure_browser()
        context = await browser.new_context(storage_state=self._storage_state())
        page = await context.new_page()
        try:
            await page.goto(self.s.widget_url, wait_until="domcontentloaded",
                            timeout=self.s.widget_reply_timeout_s * 1000)
            if self.s.widget_open_selector:
                await self._root(page).locator(self.s.widget_open_selector).first.click(
                    timeout=self.s.widget_reply_timeout_s * 1000)
        except Exception:
            await _close_page(page)
            raise
        return page

    def _root(self, page):
        return page.frame_locator(self.s.widget_frame_selector) if self.s.widget_frame_selector else page

    async def _session_page(self, sid: str):
        now = time.monotonic()
        for old in [k for k, (t, _, _) in self._pages.items() if now - t > self.s.session_ttl_s]:
            await _close_page(self._pages.pop(old)[1])
        if sid not in self._pages:
            self._pages[sid] = (now, await self._new_page(), asyncio.Lock())
            while len(self._pages) > self.s.max_sessions:
                await _close_page(self._pages.popitem(last=False)[1][1])
        _, page, lock = self._pages[sid]
        self._pages[sid] = (now, page, lock)
        self._pages.move_to_end(sid)
        return page, lock

    async def _ask(self, page, message: str) -> str:
        root = self._root(page)
        replies = root.locator(self.s.widget_reply_selector)
        before = await replies.count()
        box = root.locator(self.s.widget_input_selector).first
        await box.fill(message)
        if self.s.widget_send_selector:
            await root.locator(self.s.widget_send_selector).first.click()
        else:
            await box.press("Enter")

        deadline = time.monotonic() + self.s.widget_reply_timeout_s
        last, stable_since = None, 0.0
        while time.monotonic() < deadline:
            if await replies.count() > before:
                text = (await replies.last.inner_text()).strip()
                if text and text == last:
                    if time.monotonic() - stable_since >= self.s.widget_settle_ms / 1000:
                        return text
                else:
                    last, stable_since = text, time.monotonic()
            await asyncio.sleep(0.2)
        if last:
            return last                      # still streaming at the deadline: keep what we have
        raise UpstreamError(504, "The widget didn't answer in time (check WIDGET_REPLY_SELECTOR)")

    async def reply(self, history, message: str, session_id: str | None = None) -> str:
        async with self._slots:
            try:
                if session_id:
                    page, lock = await self._session_page(session_id)
                    async with lock:
                        return await self._ask(page, message)
                page = await self._new_page()
                try:
                    return await self._ask(page, message)
                finally:
                    await _close_page(page)
            except UpstreamError:
                raise
            except Exception as e:           # Playwright timeouts, navigation errors, closed pages
                log.warning("widget error: %s", type(e).__name__)
                if session_id and session_id in self._pages:
                    await _close_page(self._pages.pop(session_id)[1])
                raise UpstreamError(502, f"The widget failed ({type(e).__name__}). Check the URL and selectors.") from None


async def _close_page(page) -> None:
    try:
        await page.context.close()
    except Exception:
        log.debug("_close_page: Exception ignored", exc_info=True)
