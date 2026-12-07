"""Chunk 3 tests: encryption, uid scoping, key endpoints, LLM factory. No network."""
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr

from agent_tester import auth, config, db, llm, vault
from agent_tester.schemas import Provider

GROQ_KEY = "gsk_" + "a" * 40 + "WXYZ"


@pytest.fixture
def v():
    return vault.Vault(Fernet.generate_key().decode())


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "app.db"
    db.init_db(path)
    with db.connect(path) as c:
        db.ensure_user(c, "alice")
        db.ensure_user(c, "bob")
        yield c


# ---------------------------------------------------------------- vault
def test_db_holds_only_ciphertext(conn, v):
    vault.save_key(conn, v, "alice", Provider.GROQ, GROQ_KEY)
    row = conn.execute("SELECT * FROM api_keys").fetchone()
    assert GROQ_KEY.encode() not in row["ciphertext"] and row["last4"] == "WXYZ"
    assert vault.get_plain_key(conn, v, "alice", Provider.GROQ)[0].get_secret_value() == GROQ_KEY


def test_listing_is_masked_and_scoped(conn, v):
    vault.save_key(conn, v, "alice", Provider.GROQ, GROQ_KEY)
    [k] = vault.list_keys(conn, "alice")
    assert k.masked == "••••WXYZ" and k.model == "llama-3.3-70b-versatile"
    assert vault.list_keys(conn, "bob") == []
    assert vault.get_plain_key(conn, v, "bob", Provider.GROQ) is None


def test_copied_ciphertext_fails_for_another_user(conn, v):
    vault.save_key(conn, v, "alice", Provider.GROQ, GROQ_KEY)
    stolen = conn.execute("SELECT ciphertext FROM api_keys").fetchone()[0]
    with pytest.raises(vault.VaultError):
        v.decrypt("bob", Provider.GROQ, stolen)


def test_wrong_master_key_fails(conn, v):
    vault.save_key(conn, v, "alice", Provider.GROQ, GROQ_KEY)
    other = vault.Vault(Fernet.generate_key().decode())
    with pytest.raises(vault.VaultError):
        vault.get_plain_key(conn, other, "alice", Provider.GROQ)


def test_missing_or_bad_master_key():
    with pytest.raises(vault.VaultNotConfigured, match="generate_key"):
        vault.Vault("")
    with pytest.raises(vault.VaultNotConfigured):
        vault.Vault("not-a-fernet-key")


def test_replace_and_delete(conn, v):
    vault.save_key(conn, v, "alice", Provider.GROQ, GROQ_KEY)
    vault.save_key(conn, v, "alice", Provider.GROQ, "gsk_" + "b" * 40 + "NEW1", model="openai/gpt-oss-20b")
    [k] = vault.list_keys(conn, "alice")
    assert k.masked.endswith("NEW1") and k.model == "openai/gpt-oss-20b"
    assert not vault.delete_key(conn, "bob", Provider.GROQ)       # bob can't delete alice's
    assert vault.delete_key(conn, "alice", Provider.GROQ)


@pytest.mark.parametrize("provider,key,ok", [
    (Provider.GROQ, GROQ_KEY, True),
    (Provider.GROQ, "sk-" + "a" * 40, False),
    (Provider.ANTHROPIC, "sk-ant-" + "a" * 40, True),
    (Provider.NVIDIA, "nvapi-" + "a" * 40, True),
    (Provider.GEMINI, "AIza" + "a" * 35, True),
    (Provider.OPENAI, "short", False),
    (Provider.OPENAI, "sk-has space" + "a" * 20, False),
])
def test_key_format(provider, key, ok):
    assert (vault.check_key_format(provider, key) is None) == ok


# ---------------------------------------------------------------- LLM factory
@pytest.mark.parametrize("provider,cls", [
    (Provider.GROQ, "ChatGroq"), (Provider.GEMINI, "ChatGoogleGenerativeAI"),
    (Provider.OPENAI, "ChatOpenAI"), (Provider.ANTHROPIC, "ChatAnthropic"),
    (Provider.NVIDIA, "ChatNVIDIA"),
])
def test_factory_builds_each_provider(provider, cls):
    m = llm.make_chat_model(provider, SecretStr("x" * 30), role="judge")
    assert type(m).__name__ == cls


def test_judges_are_deterministic_and_claude_gets_no_temperature():
    assert llm.make_chat_model(Provider.GROQ, SecretStr("x" * 30), role="judge").temperature < 0.01  # Groq stores 0 as 1e-8
    assert llm.make_chat_model(Provider.ANTHROPIC, SecretStr("x" * 30), role="judge").temperature is None


def test_chat_model_for_user_uses_saved_model(conn, v):
    vault.save_key(conn, v, "alice", Provider.GROQ, GROQ_KEY, model="openai/gpt-oss-120b")
    m = llm.chat_model_for_user(conn, v, "alice", Provider.GROQ, "generator")
    assert m.model_name == "openai/gpt-oss-120b"
    with pytest.raises(LookupError):
        llm.chat_model_for_user(conn, v, "bob", Provider.GROQ, "generator")


def test_verify_key_rejects_bad_format_offline():
    assert llm.verify_key(Provider.GROQ, SecretStr("nope")).status == "invalid"
    assert llm.verify_key(Provider.NVIDIA, SecretStr("nvapi-" + "a" * 40)).status == "format_only"


# ---------------------------------------------------------------- API
class FakeVerifier:
    def verify(self, token):
        return {"uid": token, "firebase": {"sign_in_provider": "google.com"}}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAULT_MASTER_KEY", Fernet.generate_key().decode())
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()
    from agent_tester.api import create_app, get_key_checker

    def fake_checker(provider, key):
        bad = key.get_secret_value().endswith("BAD1")
        return llm.KeyCheck(status="invalid" if bad else "valid", message="fake")

    app = create_app()
    app.dependency_overrides[auth.get_verifier] = FakeVerifier
    app.dependency_overrides[get_key_checker] = lambda: fake_checker
    with TestClient(app) as c:
        yield c
    config.get_settings.cache_clear()
    vault.get_vault.cache_clear()


def as_user(uid):
    return {"Authorization": f"Bearer {uid}"}


def test_providers_guide_is_public(client):
    data = client.get("/providers").json()
    assert {p["id"] for p in data} == {"groq", "gemini", "openai", "anthropic", "nvidia"}
    assert all(p["steps"] and p["key_url"].startswith("https://") for p in data)


def test_save_list_test_delete(client):
    r = client.put("/keys/groq", json={"api_key": GROQ_KEY}, headers=as_user("alice"))
    assert r.status_code == 200 and r.json()["key"]["masked"] == "••••WXYZ"
    assert GROQ_KEY not in r.text
    listed = client.get("/keys", headers=as_user("alice"))
    assert [k["provider"] for k in listed.json()] == ["groq"] and GROQ_KEY not in listed.text
    assert client.post("/keys/groq/test", headers=as_user("alice")).json()["status"] == "valid"
    assert client.delete("/keys/groq", headers=as_user("alice")).status_code == 204
    assert client.get("/keys", headers=as_user("alice")).json() == []


def test_other_users_cannot_see_or_touch_keys(client):
    client.put("/keys/groq", json={"api_key": GROQ_KEY}, headers=as_user("alice"))
    assert client.get("/keys", headers=as_user("bob")).json() == []
    assert client.post("/keys/groq/test", headers=as_user("bob")).status_code == 404
    assert client.delete("/keys/groq", headers=as_user("bob")).status_code == 404
    assert len(client.get("/keys", headers=as_user("alice")).json()) == 1


def test_rejected_key_is_not_saved(client):
    r = client.put("/keys/groq", json={"api_key": "gsk_" + "a" * 40 + "BAD1"},
                   headers=as_user("alice"))
    assert r.status_code == 422
    assert client.get("/keys", headers=as_user("alice")).json() == []


def test_wrong_format_and_errors_never_echo_key(client):
    secret = "sk-" + "z" * 40
    r = client.put("/keys/groq", json={"api_key": secret}, headers=as_user("alice"))
    assert r.status_code == 422 and secret not in r.text
    r = client.put("/keys/groq", json={"api_key": secret, "model": "m" * 500},
                   headers=as_user("alice"))
    assert r.status_code == 422 and secret not in r.text


def test_keys_need_login(client):
    assert client.get("/keys").status_code == 401
    assert client.put("/keys/groq", json={"api_key": GROQ_KEY}).status_code == 401


def test_unknown_provider_rejected(client):
    assert client.put("/keys/mistral", json={"api_key": GROQ_KEY},
                      headers=as_user("alice")).status_code == 422


# ---------------------------------------------------------------- model picking
def test_chat_models_filters_non_chat():
    groq = {"data": [{"id": "whisper-large-v3"}, {"id": "llama-9-chat"}, {"id": "old", "active": False},
                     {"id": "meta-llama/llama-guard-5"}]}
    assert llm._chat_models(Provider.GROQ, groq) == ["llama-9-chat"]
    gem = {"models": [{"name": "models/gemini-9-flash", "supportedGenerationMethods": ["generateContent"]},
                      {"name": "models/text-embedding-9", "supportedGenerationMethods": ["embedContent"]}]}
    assert llm._chat_models(Provider.GEMINI, gem) == ["gemini-9-flash"]


def test_pick_model_falls_back_when_default_is_gone():
    assert llm.pick_model(Provider.GROQ, []) == "llama-3.3-70b-versatile"          # unknown: keep default
    assert llm.pick_model(Provider.GROQ, ["a", "openai/gpt-oss-20b"]) == "openai/gpt-oss-20b"  # a suggestion
    assert llm.pick_model(Provider.GROQ, ["brand-new-model"]) == "brand-new-model"  # first available
    assert llm.pick_model(Provider.GROQ, ["x", "y"], wanted="y") == "y"


def test_save_picks_available_model_and_rejects_unavailable(client, monkeypatch):
    from agent_tester.api import get_key_checker
    app = client.app
    app.dependency_overrides[get_key_checker] = lambda: (
        lambda p, k: llm.KeyCheck(status="valid", message="ok", models=["llama-9-chat"]))
    r = client.put("/keys/groq", json={"api_key": GROQ_KEY}, headers=as_user("alice"))
    assert r.json()["key"]["model"] == "llama-9-chat"
    r = client.put("/keys/groq", json={"api_key": GROQ_KEY, "model": "gone-model"},
                   headers=as_user("alice"))
    assert r.status_code == 422 and "llama-9-chat" in r.json()["detail"]
