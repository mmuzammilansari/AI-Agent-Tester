# Chunk 3: encrypted API-key vault + LLM factory

## What this chunk adds
Users bring their own AI keys (BYOK). The backend now:
1. shows a step-by-step "get your API key" guide for 5 providers (`GET /providers`),
2. checks a key with the provider, then stores it **encrypted** (Fernet),
3. shows only the last 4 characters afterwards,
4. builds a LangChain chat model for any provider from a user's saved key (the LLM factory).

```
Browser --PUT /keys/groq {api_key}--> FastAPI
   format check -> ask Groq "list models" (free) -> encrypt "uid|groq|key" -> SQLite (ciphertext)
Run worker (later) --chat_model_for_user(uid, groq, "judge")--> decrypt -> ChatGroq(...)
```

## New and changed files
| File | What it does |
|------|--------------|
| `providers.py` | The 5 providers: key page, key prefix, default model, tutorial steps |
| `vault.py` | Fernet encryption, `api_keys` table functions (all scoped by uid) |
| `llm.py` | `make_chat_model()` factory, `chat_model_for_user()`, `verify_key()` |
| `db.py` | New `api_keys` table, `ensure_user()` |
| `api.py` | `GET /providers`, `GET /keys`, `PUT /keys/{provider}`, `POST /keys/{provider}/test`, `DELETE /keys/{provider}`; 422 errors never echo input |
| `tests/test_vault.py` | 31 new tests (57 in total) |
| `scripts/demo_chunk3.py` | Encrypt a real key, check it, optional real LLM call |
| `docs/api-key-guide.md` | The key tutorial as a page (same content as `GET /providers`) |

## Functions, one by one

**providers.py**
- `ProviderInfo`: name, cost line, key page URL, key prefix, default and other models, tutorial steps, tip, and whether the model accepts `temperature`.
- `PROVIDERS`: the 5 entries. Model names change often, so users can pick another model when saving a key.

**vault.py**
- `Vault(master_key)`: wraps Fernet. Refuses to start with an empty or invalid `VAULT_MASTER_KEY` and tells you how to generate one.
- `encrypt(uid, provider, key)`: encrypts `"uid|provider|key"`. Binding the owner inside the ciphertext means a row copied to another user fails to decrypt.
- `decrypt(...)`: decrypts and checks owner + provider; returns `SecretStr` so it can't print by accident.
- `check_key_format()`: offline check (length, no spaces, right prefix like `gsk_`).
- `save_key / list_keys / get_key_info / delete_key`: every query has `WHERE uid = ?`.
- `get_plain_key()`: the only way to get a usable key back. Only the run worker and the key test call it.

**llm.py**
- `ROLE_TEMPERATURE`: generators/attackers 0.8 (creative), judges/reviewer 0.0 (repeatable).
- `make_chat_model(provider, api_key, model, role)`: returns `ChatGroq`, `ChatGoogleGenerativeAI`, `ChatOpenAI`, `ChatAnthropic` or `ChatNVIDIA`. Imports happen inside, so only providers a run uses get loaded. Newest OpenAI and Claude models reject `temperature`, so it isn't sent to them.
- `chat_model_for_user(conn, vault, uid, provider, role)`: decrypt + build. This is what agents will use from Chunk 5.
- `verify_key(provider, key)`: asks the provider to list models (free, no tokens). Returns `valid`, `invalid`, `rate_limited`, `format_only` (NVIDIA: its model list is public) or `unreachable`, plus the chat models this key can use.
- `pick_model(provider, available, wanted)`: providers rename and retire models often. If the default is gone, it picks one of our suggestions that still exists, else the first chat model the provider lists. Saving a key with a model the key can't use gives a 422 listing the available ones.

**API**
| Endpoint | Login | What it does |
|---|---|---|
| `GET /providers` | no | Tutorial data for the frontend |
| `GET /keys` | yes | Your keys, masked |
| `PUT /keys/{provider}` | yes | Check, then save or replace. A rejected key is not saved |
| `POST /keys/{provider}/test` | yes | Check a saved key again |
| `DELETE /keys/{provider}` | yes | Remove it |

## Setup (once)
Generate a master key and put it in `backend/.env`:
```powershell
cd backend
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
```
VAULT_MASTER_KEY=<the value printed above>
```
Keep it safe: if it changes or is lost, saved keys can't be decrypted and users must save them again.
Never commit it. In production it must be set (the app won't start without it).

## Run it
```powershell
uv sync
uv run pytest -q                                   # 57 passed
uv run python scripts/demo_chunk3.py groq          # paste a Groq key (hidden)
uv run python scripts/demo_chunk3.py gemini --chat # also makes one real LLM call
uv run agent-tester                                # try /providers and /keys in /docs
```
Expected demo output (key check line depends on your key):
```
1) Stored in DB as ciphertext: gAAAAAB...  (184 bytes)
2) What the UI sees:           ••••Ab12  model=llama-3.3-70b-versatile
3) Key check:                  valid - Key works
4) llama-3.3-70b-versatile says: ...
```

## Design choices
- **Fernet**, not home-made crypto: AES-128-CBC + HMAC-SHA256, with a timestamp, from the `cryptography` library.
- **Check before save**: a typo'd key fails now, not halfway through a 10-minute run.
- **No temperature for OpenAI/Claude**: their newest models return an error if you send one.
- **Not done yet (later)**: key rotation with `MultiFernet`, rate limit on `/keys/*/test`.

## Viva questions
1. *Why encrypt keys if the database is on our own server?* Backups, logs and copies of `app.db` leak. Without `VAULT_MASTER_KEY` (kept in `.env`, not in the database) the ciphertext is useless.
2. *Why put the uid inside the encrypted text?* So an attacker who can edit the database can't copy their row onto another user's account to use that user's key, or the other way round.
3. *Why `SecretStr`?* Printing or logging it shows `**********`, so keys don't end up in logs or error pages.
4. *Why one factory function instead of calling each SDK in each agent?* Agents stay provider-neutral; adding a provider is one `if` branch, and the judge-independence rule can pick any provider.
