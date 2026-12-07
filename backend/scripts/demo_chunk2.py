"""Chunk 2 demo: real Firebase login check, end to end, without the frontend.

1. Uses the service account to make a custom token for a demo uid.
2. Swaps it for a real Firebase ID token (same kind the Next.js app will send).
3. Calls POST /auth/session and GET /me with it, plus one call with a fake token.

Needs in backend/.env: FIREBASE_PROJECT_ID, FIREBASE_CREDENTIALS_PATH, FIREBASE_WEB_API_KEY.
Note: this creates a user "chunk2-demo" in your Firebase project (Authentication > Users).

    uv run python scripts/demo_chunk2.py
    uv run python scripts/demo_chunk2.py --print-token   # paste into /docs > Authorize
"""
import sys

import httpx
from fastapi.testclient import TestClient
from firebase_admin import auth as fb

from agent_tester.api import create_app
from agent_tester.auth import get_verifier
from agent_tester.config import get_settings

SIGN_IN_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken"


def get_id_token(uid: str) -> str:
    settings = get_settings()
    if not settings.firebase_web_api_key:
        sys.exit("Set FIREBASE_WEB_API_KEY in backend/.env (the apiKey from the web config)")
    verifier = get_verifier()                       # initializes firebase-admin
    custom = fb.create_custom_token(uid, app=verifier.app).decode()
    r = httpx.post(SIGN_IN_URL, params={"key": settings.firebase_web_api_key},
                   json={"token": custom, "returnSecureToken": True}, timeout=15)
    r.raise_for_status()
    return r.json()["idToken"]


def main() -> None:
    token = get_id_token("chunk2-demo")
    if "--print-token" in sys.argv:
        print(token)
        return
    with TestClient(create_app()) as client:
        h = {"Authorization": f"Bearer {token}"}
        r = client.post("/auth/session", headers=h)
        if r.status_code != 200:
            sys.exit(f"POST /auth/session failed: {r.status_code} {r.json()}")
        print("1) POST /auth/session with real token ->", r.status_code, r.json()["uid"])
        r = client.get("/me", headers=h)
        print("2) GET /me                           ->", r.status_code, r.json()["provider"])
        r = client.get("/me", headers={"Authorization": "Bearer not-a-real-token"})
        print("3) GET /me with fake token           ->", r.status_code, r.json()["detail"])
        r = client.get("/me")
        print("4) GET /me with no token             ->", r.status_code, r.json()["detail"])


if __name__ == "__main__":
    main()
