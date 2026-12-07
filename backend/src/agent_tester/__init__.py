def main() -> None:
    """`uv run agent-tester` starts the API server on http://127.0.0.1:8000."""
    import uvicorn

    uvicorn.run("agent_tester.api:app", host="127.0.0.1", port=8000)
