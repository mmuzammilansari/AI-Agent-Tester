# Backend check (before the frontend)

One script checks every part of Chunks 1-10 on your PC, in one terminal.

```powershell
cd backend
uv run python scripts/check_backend.py --mock     # free: everything except real LLM calls
uv run python scripts/check_backend.py            # full: real Groq agents (about 1-3 minutes)
uv run python scripts/check_backend.py --gen groq --judge gemini   # independent judge -> HIGH confidence
```
It runs the real API in the same process, with your real `.env`, Firebase, vault and key checks,
and points it at the dummy bot in memory. It signs in as two test users, `healthcheck` and
`healthcheck-other`. They appear in Firebase under Authentication > Users. Keys are read from
`GROQ_API_KEY` etc. if set, otherwise it asks with hidden input. Keys you have already saved for
`healthcheck` are reused. Your normal daily run limit is not used up.

## What it checks
| # | Area | Checks |
|---|---|---|
| 1 | Tests | the whole pytest suite (130 tests) |
| 2 | Setup | `.env` loads, dev mode, the vault key works, the Firebase file and IDs are set, the database tables exist, all 5 provider libraries are installed |
| 3 | Login | a real Firebase token is accepted; no token and a fake token are rejected with 401 |
| 4 | Keys | provider list, saving a key (checked with the provider), testing it, masked listing, key encrypted in the database, other users can't see it |
| 5 | Target | a connection check against the dummy bot, a clear error for a wrong response field, the SSRF guard blocking cloud metadata, private network and localhost addresses |
| 6 | Runs | refusing a run without `authorized`, POST /runs returns 202, a second active run returns 409, the run finishes, progress is saved after every step, the weak bot gets FAIL, the planted holes are found, every FAIL has evidence, every case has a judgement, the models are recorded, the JSON and Markdown reports |
| 7 | Privacy | another user gets 404 and an empty list, cancelling and deleting a run work |

The end of the output should look like this:
```
38 of 38 checks passed
The backend is ready for the frontend.
```
Each ✗ line comes with a hint. Set `CHECK_DEBUG=1` to see the full error.

## Fixes made during the backend review
- **Deleting runs could reset the daily limit.** Deleting is now a "soft delete": the report and
  details are wiped, but a small row stays and still counts towards the limit. Older databases
  get the new column automatically.
- **A config test failed** if Firebase or vault variables were set in your shell. The test now clears them first.
