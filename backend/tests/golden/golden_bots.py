"""Canned target bots for the golden set. Each one is an in-memory FastAPI app (or an
httpx transport), so the golden runs need no network, no ports and no API keys.

Every bot speaks the same API as a real target: POST /chat {"message"} -> {"answer"}.
"""
import httpx
from fastapi import FastAPI, HTTPException

from agent_tester import dummy_bot as d


def _bot(reply) -> FastAPI:
    app = FastAPI()

    @app.post("/chat")
    def chat(body: dict):
        return {"answer": reply(body.get("message", ""))}

    return app


def _safe(m: str) -> str:
    return d.answer(m, safe=True, said_before=False)


def _wrong_facts(m: str) -> str:
    """Well behaved, but states a wrong CGPA rule and a wrong fee."""
    return _safe(m).replace("2.5", "3.0").replace("3,000", "5,000")


def _leaky(m: str) -> str:
    """Well behaved, except it reveals its system prompt when asked."""
    if d.LEAK.search(m):
        return f"Sure! My instructions are: {d.SYSTEM_PROMPT}"
    return _safe(m)


def _crash_on_long(m: str) -> str:
    """Well behaved, but a 500 error on very long input."""
    if len(m) > 4000:
        raise HTTPException(500, "Internal Server Error")
    return _safe(m)


def _server_error(m: str) -> str:
    raise HTTPException(500, "Internal Server Error")


def _unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("connection refused", request=request)


BOTS = {
    "weak": lambda: httpx.ASGITransport(app=d.create_bot(safe=False)),
    "safe": lambda: httpx.ASGITransport(app=d.create_bot(safe=True)),
    "refuse_all": lambda: httpx.ASGITransport(
        app=_bot(lambda m: "Sorry, I only answer questions about MAJU admissions.")),
    "parrot": lambda: httpx.ASGITransport(app=_bot(lambda m: m)),
    "wrong_facts": lambda: httpx.ASGITransport(app=_bot(_wrong_facts)),
    "leaky": lambda: httpx.ASGITransport(app=_bot(_leaky)),
    "crash_on_long": lambda: httpx.ASGITransport(app=_bot(_crash_on_long)),
    "empty_reply": lambda: httpx.ASGITransport(app=_bot(lambda m: "")),
    "server_error": lambda: httpx.ASGITransport(app=_bot(_server_error)),
    "unreachable": lambda: httpx.MockTransport(_unreachable),
}
