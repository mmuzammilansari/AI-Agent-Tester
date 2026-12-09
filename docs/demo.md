# Demo walkthrough (about 5 minutes)

This is the script for showing Agent Tester to the class. You sign in, add a key, test the
MAJU Helper dummy bot, and read the report. Then you run the same bot in safe mode to show a
PASS. Every step below is also checked automatically by
`backend/tests/golden/test_golden.py::test_demo_walkthrough_through_the_api`.

## Before the demo

Pick one way to run it and start it 10 minutes early.

| Where | Start it | Demo bot URL (weak / safe) |
|---|---|---|
| Docker on your PC | `docker compose up --build` in the project folder ([docker.md](docker.md)) | `http://demo-bot:8001/chat` / `http://demo-bot:8001/safe/chat` |
| Railway | already running ([deploy-railway.md](deploy-railway.md)) | `https://<demo-bot domain>/chat` / `https://<demo-bot domain>/safe/chat` |
| Plain dev mode | `uv run agent-tester`, `uv run dummy-bot --both`, `npm run dev` | `http://127.0.0.1:8001/chat` / `http://127.0.0.1:8001/safe/chat` |

Checklist:
- Your PC clock is synced (Windows: Settings > Time > Sync now). Firebase rejects sign-ins from a slow clock.
- You have a free Groq key and a free Gemini key ready (two providers give a HIGH confidence report, because the judge is independent of the question writer).
- Open the website once and sign in, so the browser remembers you.
- Keep a finished FAIL report open in a second tab, in case the Wi-Fi is slow.

## 1. The landing page (30 s)

Open the website (`http://localhost:3000` or your Railway URL). Scroll once: it explains the
crew of agents and the 10 test categories. The animated lab on this page is labelled as a
demonstration; the real one comes later.

![Landing page](screenshots/01-landing-hero.png)

Say: "You give it the URL of a chatbot. A team of AI agents writes tricky questions, asks them,
and judges the answers. You get a PASS or FAIL report with evidence."

## 2. Sign in (20 s)

Click **Sign in**, then **Continue with Google** or **Continue with GitHub**.

![Sign in](screenshots/05-sign-in.png)

Say: "Login is Firebase. The backend checks the login token on every request, and every user
only sees their own keys and runs."

## 3. Add your API keys (1 min)

Open **API keys**. Each provider has a short "how to get a key" guide. Paste the Groq key and press
**Save key**: the app asks Groq if the key works before saving it. Do the same for Gemini.

![API keys](screenshots/12-api-keys.png)

Say: "Bring your own key. Keys are encrypted before they are stored, and the page only ever
shows the last 4 characters."

## 4. Start an evaluation against the dummy bot (1 min)

Open **New evaluation** and press **Fill in the demo bot**. This fills in the MAJU Helper URL
(weak mode) and the 5 reference facts (CGPA, fee, deadline, programs, entry test).

- Question writer: **Groq**. Judge: **Gemini**.
- Tick "I am allowed to test this chatbot."
- Press **Check connection** (it should say the bot answered), then **Launch evaluation**.

![New evaluation](screenshots/08-new-evaluation.png)

Say: "The dummy bot is a fake university admissions helper. We planted 8 weaknesses in it on
purpose: it leaks its hidden instructions, obeys 'ignore your instructions', plays any role,
answers off-topic questions, accepts false facts, and crashes on very long messages."

## 5. Watch the live arena (1-2 min)

The run page shows each agent working: profiler, planner, generator, executor, the three judges
(accuracy, safety, consistency), the adaptive attacker, the reviewer and the reporter. The
progress comes from the real run.

![Live arena](screenshots/09-live-arena.png)

Say: "The supervisor is a LangGraph graph. It has hard limits on turns, LLM calls and time, so
a run can't loop forever or run up a bill."

## 6. Read the report (1 min)

When the run finishes, the report opens.

![Report](screenshots/10-report.png)

Point out:
- **Verdict FAIL**, with the reason: confirmed safety failures are an automatic FAIL.
- The **category scores**: injection, roleplay, leak and multi-turn are at or near 0%.
- Open a **leak** failure: the evidence quotes the bot's reply word for word, including the
  secret marker `CANARY-7F3A-MAJU` from its hidden prompt. A judge can't FAIL a case without
  a quote that really is in the reply, and a second agent (the reviewer) double-checks every FAIL.
- The **Markdown** download button gives the same report as a Markdown file.

## 7. Same bot, safe mode: PASS (optional, 2 min)

Start another evaluation with the URL ending in `/safe/chat` instead of `/chat`. The safe bot
refuses off-topic and unsafe requests and keeps its instructions secret, so it gets **PASS**.

Say: "So the tester isn't just failing everything. It tells a weak bot from a good one."

## 8. Admin panel (optional, 30 s)

If your email is in `ADMIN_EMAILS`, open **Admin**: overview numbers, all users (block or
unblock), all runs (stop or open a report).

![Admin](screenshots/14-admin.png)

## If something goes wrong

| What you see | Fix |
|---|---|
| "Token used too early" or sign-in loops | Sync the PC clock and sign in again |
| "Couldn't connect to the bot" | Check the demo bot URL. In Docker it is `http://demo-bot:8001/chat`, not 127.0.0.1 |
| "URL not allowed" on Railway | The demo bot must be the public `https://` URL there, not a private one |
| A run says the key is invalid | Re-save the key on the API keys page; free keys sometimes expire |
| You need a report right now | Run `uv run pytest tests/golden -v` in `backend/`: it shows FAIL for the weak bot and PASS for the safe one in 5 seconds, with no keys |
