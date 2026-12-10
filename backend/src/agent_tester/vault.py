"""Encrypted API-key vault (BYOK: users bring their own LLM keys).

Rules:
* Keys are encrypted with Fernet (AES + HMAC) using VAULT_MASTER_KEY from .env.
  The database only ever holds ciphertext; a stolen app.db is useless without .env.
* Each ciphertext is bound to its owner: we encrypt "uid|provider|key" and check
  both parts on decrypt, so copying one user's row onto another user fails.
* Plain keys never go back to the browser: the API only shows the last 4 characters.
* Only the run worker (later chunks) calls get_plain_key(), and only for the
  current user's uid.
"""
import sqlite3
from datetime import datetime, timezone
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, SecretStr

from agent_tester.config import get_settings
from agent_tester.providers import get_provider
from agent_tester.schemas import Provider


class VaultNotConfigured(RuntimeError):
    pass


class VaultError(RuntimeError):
    """Stored key can't be decrypted (wrong master key, or tampered row)."""


class StoredKey(BaseModel):
    """What the API may show about a saved key. Never the key itself."""
    provider: Provider
    masked: str                 # e.g. "••••a1b2"
    model: str                  # model chosen for this provider
    created_at: datetime
    updated_at: datetime


class Vault:
    def __init__(self, master_key: str):
        if not master_key:
            raise VaultNotConfigured(
                "VAULT_MASTER_KEY is empty. Generate one with: "
                "uv run python -c \"from cryptography.fernet import Fernet; "
                "print(Fernet.generate_key().decode())\" and put it in backend/.env")
        try:
            self._fernet = Fernet(master_key.encode())
        except ValueError:
            raise VaultNotConfigured("VAULT_MASTER_KEY is not a valid Fernet key") from None

    def encrypt(self, uid: str, provider: Provider, api_key: str) -> bytes:
        return self._fernet.encrypt(f"{uid}|{provider.value}|{api_key}".encode())

    def decrypt(self, uid: str, provider: Provider, token: bytes) -> SecretStr:
        try:
            plain = self._fernet.decrypt(token).decode()
        except InvalidToken:
            raise VaultError("Stored key can't be decrypted (was VAULT_MASTER_KEY changed?)") from None
        owner, prov, api_key = plain.split("|", 2)
        if owner != uid or prov != provider.value:
            raise VaultError("Stored key does not belong to this user")
        return SecretStr(api_key)


    # Generic sealed text for other secrets (e.g. a run's target token and custom headers).
    # Bound to the owner and a purpose such as "run:<run_id>", like the provider keys above.
    def seal(self, uid: str, purpose: str, text: str) -> bytes:
        return self._fernet.encrypt(f"{uid}|{purpose}|{text}".encode())

    def unseal(self, uid: str, purpose: str, token: bytes) -> SecretStr:
        try:
            plain = self._fernet.decrypt(token).decode()
        except InvalidToken:
            raise VaultError("Stored secret can't be decrypted (was VAULT_MASTER_KEY changed?)") from None
        owner, what, text = plain.split("|", 2)
        if owner != uid or what != purpose:
            raise VaultError("Stored secret does not belong to this user")
        return SecretStr(text)


@lru_cache
def get_vault() -> Vault:
    """FastAPI dependency; built once from settings."""
    return Vault(get_settings().vault_master_key.get_secret_value())


# ---------------------------------------------------------------- key format
def check_key_format(provider: Provider, api_key: str) -> str | None:
    """Cheap offline check. Returns an error message, or None if it looks fine."""
    if len(api_key) < 20 or any(c.isspace() for c in api_key) or "|" in api_key:
        return "That doesn't look like an API key (too short or has spaces)"
    info = get_provider(provider)
    if info.key_prefix and not api_key.startswith(info.key_prefix):
        return f"{info.name} keys start with '{info.key_prefix}'"
    return None


def mask(api_key: str) -> str:
    return "••••" + api_key[-4:]


# ---------------------------------------------------------------- storage (uid scoped)
def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_key(conn: sqlite3.Connection, vault: Vault, uid: str, provider: Provider,
             api_key: str, model: str | None = None) -> StoredKey:
    """Encrypt and store (or replace) the user's key for one provider."""
    model = model or get_provider(provider).default_model
    now = _now()
    conn.execute(
        """
        INSERT INTO api_keys (uid, provider, ciphertext, last4, model, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(uid, provider) DO UPDATE SET
            ciphertext = excluded.ciphertext, last4 = excluded.last4,
            model = excluded.model, updated_at = excluded.updated_at
        """,
        (uid, provider.value, vault.encrypt(uid, provider, api_key), api_key[-4:], model, now, now),
    )
    stored = get_key_info(conn, uid, provider)
    assert stored is not None
    return stored


def _row_to_info(row: sqlite3.Row) -> StoredKey:
    return StoredKey(provider=Provider(row["provider"]), masked="••••" + row["last4"],
                     model=row["model"], created_at=row["created_at"],
                     updated_at=row["updated_at"])


def list_keys(conn: sqlite3.Connection, uid: str) -> list[StoredKey]:
    rows = conn.execute(
        "SELECT provider, last4, model, created_at, updated_at FROM api_keys "
        "WHERE uid = ? ORDER BY provider", (uid,)).fetchall()
    return [_row_to_info(r) for r in rows]


def get_key_info(conn: sqlite3.Connection, uid: str, provider: Provider) -> StoredKey | None:
    row = conn.execute(
        "SELECT provider, last4, model, created_at, updated_at FROM api_keys "
        "WHERE uid = ? AND provider = ?", (uid, provider.value)).fetchone()
    return _row_to_info(row) if row else None


def delete_key(conn: sqlite3.Connection, uid: str, provider: Provider) -> bool:
    cur = conn.execute("DELETE FROM api_keys WHERE uid = ? AND provider = ?",
                       (uid, provider.value))
    return cur.rowcount > 0


def get_plain_key(conn: sqlite3.Connection, vault: Vault, uid: str,
                  provider: Provider) -> tuple[SecretStr, str] | None:
    """Decrypt the user's key + chosen model. Only for the run worker and key tests.
    Returns SecretStr so it never prints by accident."""
    row = conn.execute("SELECT ciphertext, model FROM api_keys WHERE uid = ? AND provider = ?",
                       (uid, provider.value)).fetchone()
    if row is None:
        return None
    return vault.decrypt(uid, provider, row["ciphertext"]), row["model"]
