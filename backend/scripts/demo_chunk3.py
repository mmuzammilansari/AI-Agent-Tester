"""Chunk 3 demo: encrypt a real API key, check it, and make one LLM call with it.

    uv run python scripts/demo_chunk3.py groq          # asks for the key (hidden input)
    uv run python scripts/demo_chunk3.py gemini --chat # also sends one short message

Needs VAULT_MASTER_KEY in backend/.env. Uses a throwaway database, so nothing is kept.
The key is read with hidden input and is never printed.
"""
import getpass
import sys
import tempfile
from pathlib import Path

from pydantic import SecretStr

from agent_tester import db, llm, vault
from agent_tester.providers import get_provider
from agent_tester.schemas import Provider


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in [p.value for p in Provider]:
        sys.exit("Usage: demo_chunk3.py <groq|gemini|openai|anthropic|nvidia> [--chat]")
    provider = Provider(sys.argv[1])
    info = get_provider(provider)
    print(f"Get a key at {info.key_url}")
    key = getpass.getpass(f"Paste your {info.name} key (hidden): ").strip()

    v = vault.get_vault()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "demo.db"
        db.init_db(path)
        with db.connect(path) as conn:
            db.ensure_user(conn, "chunk3-demo")
            check = llm.verify_key(provider, SecretStr(key))
            model = llm.pick_model(provider, check.models)
            stored = vault.save_key(conn, v, "chunk3-demo", provider, key, model)
            blob = conn.execute("SELECT ciphertext FROM api_keys").fetchone()[0]
            print(f"1) Stored in DB as ciphertext: {blob[:32].decode()}...  ({len(blob)} bytes)")
            print(f"2) What the UI sees:           {stored.masked}  model={stored.model}")
            print(f"3) Key check:                  {check.status} - {check.message}"
                  + (f" ({len(check.models)} chat models available)" if check.models else ""))

            if "--chat" in sys.argv:
                model = llm.chat_model_for_user(conn, v, "chunk3-demo", provider, "generator")
                try:
                    reply = model.invoke("Reply with one short friendly sentence in Roman Urdu.")
                    print(f"4) {stored.model} says:        {reply.text.strip()[:200]}")
                except Exception as exc:  # show the provider's message, not a long traceback
                    print(f"4) LLM call failed: {type(exc).__name__}: {str(exc)[:300]}")
                    if check.models:
                        print(f"   Models this key can use: {', '.join(check.models[:10])}")


if __name__ == "__main__":
    main()
