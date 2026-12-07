# Backend

This package uses a `src/` layout. Run commands from this directory with `uv`:

```powershell
uv sync
Copy-Item .env.example .env
uv run pytest -q
uv run python scripts/demo_chunk1.py
uv run python scripts/demo_chunk2.py
uv run python scripts/demo_chunk3.py groq
uv run dummy-bot   # then, in another terminal:
uv run python scripts/demo_chunk4.py
uv run python scripts/demo_chunk5.py
uv run agent-tester
```

See the repository root README for project scope and setup notes.
