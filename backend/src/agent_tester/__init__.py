import os


def server_host() -> str:
    """Address to listen on. HOST overrides it; 'auto' (the Docker image's default) means
    every interface: '::' (IPv4 + IPv6, needed for Railway's private network) when the
    machine has IPv6, otherwise '0.0.0.0'. Local runs default to 127.0.0.1."""
    host = os.getenv("HOST", "127.0.0.1")
    if host != "auto":
        return host
    import socket
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as s:
            s.bind(("::", 0))
        return "::"
    except OSError:
        return "0.0.0.0"


def main() -> None:
    """`uv run agent-tester` starts the API server on http://127.0.0.1:8000.

    HOST and PORT env vars change the address (Railway and Render set PORT).
    Always one process: the job queue and the cache live in memory.
    """
    import uvicorn

    uvicorn.run("agent_tester.api:app", host=server_host(), port=int(os.getenv("PORT", "8000")),
                proxy_headers=True, forwarded_allow_ips=os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1"))
