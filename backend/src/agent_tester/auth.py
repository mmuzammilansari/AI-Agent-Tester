"""Firebase login check for FastAPI.

Flow: the Next.js app signs the user in with Firebase (Google/GitHub) and gets an
ID token. It sends that token on every request as `Authorization: Bearer <token>`.
Here we verify the token's signature, expiry and project with firebase-admin, and
take the user's uid from it. The uid is the only identity the backend trusts:
nothing in the request body or URL can choose which user you are.

Firebase answers "who is this?". Our code answers "what may they touch?" by
scoping every query to that uid (see db.py and require_owner below).
"""
import json
import threading
from functools import lru_cache
from typing import Any, Protocol

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from agent_tester.config import Settings, get_settings


class AuthUser(BaseModel):
    """The signed-in user, built only from a verified token."""
    uid: str
    email: str | None = None
    email_verified: bool = False
    name: str | None = None
    provider: str | None = None        # google.com, github.com, password, custom
    is_admin: bool = False             # from ADMIN_EMAILS / ADMIN_UIDS in backend/.env


ADMIN_TRUSTED_PROVIDERS = {"google.com", "github.com"}


class TokenVerifier(Protocol):
    """Anything that turns a raw ID token into its claims, or raises.
    Real one: FirebaseVerifier. Tests plug in a fake, so they need no network."""
    def verify(self, token: str) -> dict[str, Any]: ...


class AuthNotConfigured(RuntimeError):
    pass


class FirebaseVerifier:
    """Verifies ID tokens with the Firebase Admin SDK (one shared app per process)."""

    def __init__(self, settings: Settings):
        # imported here so the rest of the app (and tests) start without loading it
        import firebase_admin
        from firebase_admin import credentials

        try:
            info = settings.firebase_service_account()
        except ValueError as e:     # bad JSON or bad base64
            raise AuthNotConfigured(f"FIREBASE_CREDENTIALS_JSON is not valid JSON: {e}") from None
        if not settings.firebase_project_id or not (info or settings.firebase_credentials_path):
            raise AuthNotConfigured(
                "Set FIREBASE_PROJECT_ID and FIREBASE_CREDENTIALS_PATH (or FIREBASE_CREDENTIALS_JSON)")
        if info is None:
            cred_path = settings.resolve(settings.firebase_credentials_path)
            if not cred_path.is_file():
                raise AuthNotConfigured(f"Service-account file not found: {cred_path}")
            info = json.loads(cred_path.read_text(encoding="utf-8"))

        # catch a wrong file early: the key must belong to the configured project
        key_project = info.get("project_id")
        if key_project != settings.firebase_project_id:
            raise AuthNotConfigured(
                f"Service account is for project '{key_project}', "
                f"but FIREBASE_PROJECT_ID is '{settings.firebase_project_id}'")

        with _init_lock:        # the website sends several requests at once on first load
            try:
                self.app = firebase_admin.get_app()
            except ValueError:  # not initialized yet
                self.app = firebase_admin.initialize_app(
                    credentials.Certificate(info),
                    {"projectId": settings.firebase_project_id},
                )

    def verify(self, token: str) -> dict[str, Any]:
        from firebase_admin import auth
        # check_revoked=False: no extra network call per request (keeps the server light).
        # Tokens expire after 1 hour anyway.
        return auth.verify_id_token(token, app=self.app, clock_skew_seconds=10)


_init_lock = threading.Lock()


@lru_cache
def _build_verifier() -> TokenVerifier:
    return FirebaseVerifier(get_settings())


def get_verifier() -> TokenVerifier:
    """FastAPI dependency. Built once, on the first request that needs it.
    The lock matters: FastAPI runs this in worker threads, and lru_cache alone lets
    two first requests build it at the same time (firebase_admin then fails with
    "The default Firebase app already exists")."""
    with _verifier_lock:
        return _build_verifier()


get_verifier.cache_clear = _build_verifier.cache_clear       # type: ignore[attr-defined]
_verifier_lock = threading.Lock()


_bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail,
                         headers={"WWW-Authenticate": "Bearer"})


def claims_to_user(claims: dict[str, Any], settings: Settings) -> AuthUser:
    """Turn verified token claims into an AuthUser and apply our own sign-in rules."""
    uid = claims.get("uid") or claims.get("sub")
    if not uid:
        raise _unauthorized("Token has no user id")
    provider = (claims.get("firebase") or {}).get("sign_in_provider")
    user = AuthUser(
        uid=uid,
        email=claims.get("email"),
        email_verified=bool(claims.get("email_verified", False)),
        name=claims.get("name"),
        provider=provider,
    )
    # Email/password accounts must verify their email. Google/GitHub are vouched for
    # by the provider (GitHub accounts often show email_verified=false in Firebase).
    if provider in settings.require_verified_email_for and not user.email_verified:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Please verify your email first")
    # Admin by uid, or by an email that Google/GitHub (or Firebase verification) vouches for.
    # An unverified email/password account can't claim an admin's email.
    email_trusted = user.email_verified or provider in ADMIN_TRUSTED_PROVIDERS
    user.is_admin = uid in settings.admin_uids or bool(
        user.email and email_trusted and user.email.lower() in settings.admin_emails)
    return user


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    verifier: TokenVerifier = Depends(get_verifier),
    settings: Settings = Depends(get_settings),
) -> AuthUser:
    """FastAPI dependency: add `user: AuthUser = Depends(get_current_user)` to any
    endpoint and it becomes login-only. Error messages never echo the token."""
    if creds is None or creds.scheme.lower() != "bearer" or not creds.credentials:
        raise _unauthorized("Missing bearer token")

    from firebase_admin import auth as fb  # exception types only

    try:
        claims = verifier.verify(creds.credentials)
    except fb.ExpiredIdTokenError:
        raise _unauthorized("Token expired, sign in again") from None
    except (fb.RevokedIdTokenError, fb.UserDisabledError):
        raise _unauthorized("Account disabled or signed out") from None
    except fb.CertificateFetchError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Could not reach Firebase to check the token") from None
    except (fb.InvalidIdTokenError, ValueError) as exc:
        # In dev, say why (e.g. "Token used too early" = PC clock is wrong).
        # Some Firebase messages quote the token, so those are never shown.
        detail = "Invalid token"
        msg = str(exc)
        if settings.app_env == "dev" and creds.credentials[:20] not in msg:
            detail += f": {msg[:200]}"
        raise _unauthorized(detail) from None
    user = claims_to_user(claims, settings)
    if not user.is_admin and _is_blocked(settings, user.uid):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account has been blocked by an admin")
    return user


def _is_blocked(settings: Settings, uid: str) -> bool:
    """One tiny indexed lookup per request. No database yet (first start, tests) = not blocked."""
    import sqlite3
    try:
        with sqlite3.connect(settings.db_path) as conn:
            row = conn.execute("SELECT disabled FROM users WHERE uid = ?", (uid,)).fetchone()
        return bool(row and row[0])
    except sqlite3.Error:
        return False


def require_admin(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    """Admin-only endpoints. Admins are listed in ADMIN_EMAILS / ADMIN_UIDS in backend/.env."""
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    return user


def require_owner(resource_uid: str, user: AuthUser) -> None:
    """Use before returning any row that has an owner.
    404 (not 403) so nobody can learn that another user's run or key exists."""
    if resource_uid != user.uid:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
