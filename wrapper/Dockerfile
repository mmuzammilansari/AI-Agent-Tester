# Chat wrapper: POST /chat in front of an LLM provider (default) or a chat widget.
#   docker build -t agent-tester-wrapper wrapper
#   docker build -t agent-tester-wrapper --build-arg WITH_BROWSER=1 wrapper   # widget mode (+Chromium)

FROM python:3.12-slim-bookworm
ARG WITH_BROWSER=0
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN pip install --no-cache-dir uv==0.11.32 && useradd --system --uid 10001 --create-home app
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN if [ "$WITH_BROWSER" = "1" ]; then EXTRA="--extra widget"; else EXTRA=""; fi \
 && uv sync --locked --no-dev --no-install-project $EXTRA
COPY src ./src
RUN if [ "$WITH_BROWSER" = "1" ]; then EXTRA="--extra widget"; else EXTRA=""; fi \
 && uv sync --locked --no-dev --no-editable $EXTRA \
 && if [ "$WITH_BROWSER" = "1" ]; then /app/.venv/bin/playwright install --with-deps chromium; fi \
 && rm -rf /root/.cache

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 HOST=auto PORT=8002
USER app
EXPOSE 8002
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8002\")}/health', timeout=4)" || exit 1
CMD ["chat-wrapper"]
