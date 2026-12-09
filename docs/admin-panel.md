# Admin panel and landing page

## What was added
- **Landing page** (`/`): what the tester does, the 10 test categories, the 8-agent pipeline, why
  the verdict can be trusted, and a "Get started" button. Sign-in moved to `/login`. After
  signing in you go to `/dashboard`. Pages that need sign-in send you to `/login?next=...`.
- **Admin panel** (`/admin`, only for admins):
  - **Overview:**
    - user counts (total, new this week, active today, blocked);
    - tests run, tests in the last 24 hours, and tests running now;
    - tests per day for the last 14 days, and PASS/FAIL counts;
    - runs by status, keys by provider, and which providers are used to write and to judge.
  - **Users:** everyone who signed in, how they signed in, which providers they saved keys for
    (never the keys), their run counts, last seen, and a **Block / Unblock** button.
  - **Runs:** every test from every user, filtered by status. **Stop** a running test, or open
    any report.

## Make yourself an admin
Add this line to `backend/.env`, then restart the API (`uv run agent-tester`):
```
ADMIN_EMAILS=your.email@gmail.com
```
Several admins go comma-separated: `ADMIN_EMAILS=a@gmail.com,b@gmail.com`. You can also use
`ADMIN_UIDS=` with Firebase user ids. Sign out and in again; an **Admin** link appears in the top bar.

## Backend
| Endpoint | What it does |
|---|---|
| `GET /me`, `POST /auth/session` | now also return `is_admin` |
| `GET /admin/stats` | the overview numbers |
| `GET /admin/users` | all users with run counts and key providers |
| `POST /admin/users/{uid}/block` `{"blocked": true}` | block or unblock a user. Blocking also cancels their running tests. You can't block yourself |
| `GET /admin/runs?status_filter=RUNNING` | all runs, newest 200 |
| `GET /admin/runs/{id}/report` | any user's report |
| `POST /admin/runs/{id}/cancel` | stop any user's run |

## Security rules
- **Who is an admin is decided only by the backend**, from `ADMIN_EMAILS` / `ADMIN_UIDS` in `.env`.
  The website only hides or shows the link; the API returns **403** to everyone else, and 401
  without a token.
- **An admin email only counts if it is verified**, or comes from Google or GitHub sign-in. Someone
  who creates an email/password account with your address can't become admin.
- **A blocked user gets 403** on every endpoint, and the website signs them out with a clear
  message. Admins can't be blocked, so you can't lock yourself out.
- **API keys are never sent to the admin panel.** It only shows which providers a user has keys for.
- **Cross-user queries are kept in one place:** the `admin_*` functions in `db.py`, used only by
  `/admin` endpoints. Every other query is still scoped to the signed-in uid.
- **Old databases upgrade themselves:** they get the new `users.disabled` column on start.

## Tests
`tests/test_admin.py` has 6 tests (137 in total). They cover:
- comma-separated admin lists;
- who counts as an admin, including the fake email/password account;
- 403 and 401 for non-admins;
- the stats, users and runs data, checking that no key appears;
- block and unblock;
- not being able to block yourself.

## Viva questions
1. *Why decide admins in the backend and not the frontend?* Anyone can edit the JavaScript in their
   browser. Only the server's check counts; the hidden link is just for tidiness.
2. *Why not trust any email in the token?* Firebase email/password accounts can use any address until
   it is verified. Requiring a verified or Google/GitHub email stops someone from impersonating the admin.
3. *What happens to a blocked user's running test?* It is cancelled immediately, and all their later
   requests get 403.
4. *Can the admin see users' API keys?* No. Keys are encrypted and no endpoint returns them, not even to admins.
