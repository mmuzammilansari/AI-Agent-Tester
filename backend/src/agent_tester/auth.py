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

        if not settings.firebase_project_id or not settings.firebase_credentials_path:
            raise AuthNotConfigured(
                "Set FIREBASE_PROJECT_ID and FIREBASE_CREDENTIALS_PATH in backend/.env")
        cred_path = settings.resolve(settings.firebase_credentials_path)
        if not cred_path.is_file():
            raise AuthNotConfigured(f"Service-account file not found: {cred_path}")

        # catch a wrong file early: the key must belong to the configured project
        key_project = json.loads(cred_path.read_text(encoding="utf-8")).get("project_id")
        if key_project != settings.firebase_project_id:
            raise AuthNotConfigured(
                f"Service account is for project '{key_project}', "
                f"but FIREBASE_PROJECT_ID is '{settings.firebase_project_id}'")

        try:
            self.app = firebase_admin.get_app()
        except ValueError:  # not initialized yet
            self.app = firebase_admin.initialize_app(
                credentials.Certificate(str(cred_path)),
                {"projectId": settings.firebase_project_id},
            )

    def verify(self, token: str) -> dict[str, Any]:
        from firebase_admin import auth
        # check_revoked=False: no extra network call per request (keeps the server light).
        # Tokens expire after 1 hour anyway.
        return auth.verify_id_token(token, app=self.app, clock_skew_seconds=10)


@lru_cache
def get_verifier() -> TokenVerifier:
    """FastAPI dependency. Built once, on the first request that needs it."""
    return FirebaseVerifier(get_settings())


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
    return claims_to_user(claims, settings)


def require_owner(resource_uid: str, user: AuthUser) -> None:
    """Use before returning any row that has an owner.
    404 (not 403) so nobody can learn that another user's run or key exists."""
    if resource_uid != user.uid:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
