"""Helpers for widget mode, run from the wrapper folder (they read wrapper/.env):

    uv run chat-wrapper-widget check            open WIDGET_URL, check the browser and selectors
    uv run chat-wrapper-widget ask "Hello"      send one message through the widget, print the reply
    uv run chat-wrapper-widget login            sign in to the site yourself in a browser window;
                                                cookies are saved to WIDGET_STORAGE_STATE

`login` is how to test a bot that only answers signed-in users when its owner won't share an API
token: you sign in with your own account, and the wrapper reuses that browser session. The saved
file holds your session cookies, so keep it private (it is git-ignored) and delete it when done.
"""
import asyncio
import json
import sys

from chat_wrapper.config import Settings

USAGE = __doc__.split("\n\n")[1]


def _settings(**overrides) -> Settings:
    return Settings(wrapper_mode="widget", **overrides)   # widget checks run even if .env says llm


async def _check(s: Settings) -> int:
    from chat_wrapper.widget_backend import WidgetBackend
    be = WidgetBackend(s)
    try:
        result = await be.health_check()
    finally:
        await be.aclose()
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


async def _ask(s: Settings, message: str) -> int:
    from chat_wrapper.llm_backend import UpstreamError
    from chat_wrapper.widget_backend import WidgetBackend
    be = WidgetBackend(s)
    try:
        print(await be.reply([], message))
        return 0
    except UpstreamError as e:
        print(f"error: {e.message}", file=sys.stderr)
        return 1
    finally:
        await be.aclose()


def _login(s: Settings, wait=input, headless: bool = False) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Needs Playwright: uv sync --extra widget", file=sys.stderr)
        return 1
    path = s.widget_storage_state or "widget-state.json"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless, channel=s.widget_browser_channel or None)
        context = browser.new_context()
        page = context.new_page()
        page.goto(s.widget_url)
        wait(f"\nA browser window opened at {s.widget_url}.\n"
             "Sign in there as you normally would, open the chat once, then come back here "
             "and press Enter... ")
        context.storage_state(path=path)
        browser.close()
    print(f"Saved the signed-in session to {path}.")
    if not s.widget_storage_state:
        print(f"Add this line to wrapper/.env:  WIDGET_STORAGE_STATE={path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in ("check", "ask", "login"):
        print(USAGE)
        return 2
    if args[0] == "login":                 # selectors may only exist after signing in: URL is enough
        s = Settings(wrapper_mode="llm", llm_provider="groq")
        if not s.widget_url:
            print("Set WIDGET_URL in wrapper/.env first", file=sys.stderr)
            return 2
        return _login(s)
    try:
        s = _settings()
    except ValueError as e:
        print(f"Fix wrapper/.env first: {e}", file=sys.stderr)
        return 2
    if args[0] == "ask":
        if len(args) < 2:
            print('usage: chat-wrapper-widget ask "your message"')
            return 2
        return asyncio.run(_ask(s, " ".join(args[1:])))
    return asyncio.run(_check(s))


if __name__ == "__main__":
    raise SystemExit(main())
