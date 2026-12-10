# Agent Tester API (FastAPI + LangGraph). Also runs the demo bot (see docker-compose.yml).
#   docker build -t agent-tester-backend backend
# Stage 1 installs the locked dependencies with uv; stage 2 copies only the virtualenv.

FROM python:3.12-slim-bookworm AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN pip install --no-cache-dir uv==0.11.32
WORKDIR /app
# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable


FROM python:3.12-slim-bookworm
# git: repo evaluation (Chunk 13) clones the repo being scanned.
# libatomic1: the Node binary bundled with the Playwright driver needs libatomic.so.1.
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates libatomic1 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --system --uid 10001 --create-home app
COPY --from=build /app/.venv /app/.venv
# Headless Chromium for website evaluation (Chunk 14): rendering, axe-core, speed numbers and
# the chat probe. About 400 MB. Build with --build-arg WEBSITE_BROWSER=0 to leave it out; the
# website checks then read the HTML only (still works, fewer checks).
ARG WEBSITE_BROWSER=1
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN if [ "$WEBSITE_BROWSER" = "1" ]; then \
      /app/.venv/bin/playwright install --with-deps --only-shell chromium && rm -rf /var/lib/apt/lists/*; \
    fi
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN sed -i 's/\r$//' /usr/local/bin/docker-entrypoint.sh && chmod +x /usr/local/bin/docker-entrypoint.sh && mkdir -p /data && chown app:app /data

# HOST=auto listens on IPv4 and IPv6 (Railway's private network needs IPv6).
# DATA_DIR holds the SQLite database: mount a volume here (Railway Volume or a docker-compose named volume).
# REPO_WORK_DIR: scanned repos live here only during a scan (not on the volume).
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 \
    APP_ENV=prod HOST=auto PORT=8000 DATA_DIR=/data REPO_WORK_DIR=/tmp/repos
WORKDIR /app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=4)" || exit 1

ENTRYPOINT ["docker-entrypoint.sh"]
# One process only: the run queue and the cache live in memory.
CMD ["agent-tester"]
