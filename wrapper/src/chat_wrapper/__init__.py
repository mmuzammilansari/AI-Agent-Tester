"""Thin POST /chat wrapper for the Agent Tester. Run with `uv run chat-wrapper`."""


def main() -> None:
    import logging

    import uvicorn

    from chat_wrapper.app import create_app
    from chat_wrapper.config import get_settings

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    s = get_settings()
    uvicorn.run(create_app(s), host=s.bind_host, port=s.port, proxy_headers=True,
                forwarded_allow_ips="*")
