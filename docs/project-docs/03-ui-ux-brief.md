# Agent Tester: UI/UX Brief

| | |
|---|---|
| Product | Agent Tester (Ashrei Tech) |
| Document | UI/UX Brief |
| Version | 1.1 (the "Autonomous Robotics Laboratory" design, as built, with access modes and repo evaluation) |
| Date | 10 December 2026 |
| Related | [PRD](02-product-requirements.md), `docs/frontend-3d.md`, screenshots in `docs/screenshots/` |

---

## 1. Design goal

Make an invisible process visible. A test run is a chain of AI agents talking to a chatbot for a
few minutes. The interface shows that chain as a **laboratory of robots**, one robot per real
backend step, so a user (or a viva panel) can watch the work happen and then read a report that
feels like a lab certificate.

Three principles drive every screen:

1. **Truthful.** Nothing on screen invents a result. The live arena moves only when the backend's
   real `stage` changes. The landing-page demo is labelled *"Demonstration: not a real evaluation"*.
2. **Evidence first.** Every FAIL shows the bot's own words next to the question, the judge's
   reasoning and the reviewer's decision.
3. **Calm, precise, machined.** A dark teal lab with one warm accent colour for action. No neon,
   no blue or purple "AI" gradients.

## 2. Audience

| User | What they need from the UI |
|---|---|
| Bot builder (student) | A fast path from "here's my URL" to "here's what to fix" |
| Evaluator / teacher | A clear verdict and evidence they can trust and show |
| Admin | One control room for users, runs and the cache |
| Viva panel | A live, understandable picture of the multi-agent system |

## 3. Brand and visual language

### 3.1 Palette (Happy Hues palette 10 only)

| Token | Hex | Use |
|---|---|---|
| `lab` | #004643 | Primary background for sections and the sign-in form |
| `lab-deep` | #001E1D | Page background, 3D clear colour |
| `lab-panel` / `lab-raised` | #00302E / #0A3A38 | Panels (derived tones) |
| `ink` | #FFFFFE | Main text |
| `mist` | #ABD1C6 | Secondary text, idle robot lights |
| `faint` | #7FA89C | Tertiary text |
| `amber` | #F9BC60 | **Only** for primary actions and active processes |
| `paper` | #E8E4E6 | Report surface, categories section |
| `paper-ink` | #0F3433 | Text on paper |
| `danger` | #E16162 | Failure fills (text uses derived tints for contrast) |

Rule: amber means "do this" or "working now". If it is not an action or an active process, it is
not amber.

### 3.2 Typography

| Role | Font |
|---|---|
| Headings | Space Grotesk |
| Body | Manrope |
| Technical labels, IDs, counters (`eyebrow` class) | IBM Plex Mono |

Loaded with `next/font`, so there is no layout shift.

### 3.3 Shape and texture

Small radii (6 px tiles, 10 px panels), hairline borders, a subtle inset highlight ("plate") and a
faint lab grid behind hero sections. The look is machined equipment, not soft bubbly cards.

### 3.4 Iconography and status

`lucide-react` icons. **Status never relies on colour alone**: a badge always has an icon and a
word (PASS, FAIL, RUNNING...), severity shows a 4-bar meter plus the word, charts add ✓ / ✗ glyphs.

## 4. Information architecture

```mermaid
flowchart LR
    L["/ Landing"] --> LG["/login"]
    LG --> D["/dashboard (Overview)"]
    D --> N["/runs/new (New evaluation)"]
    D --> H["/runs (History)"]
    D --> K["/keys (API keys)"]
    D --> A["/account"]
    N --> NB["Evaluate bot tab"]
    N --> NR["Evaluate repo tab<br/>?mode=repo"]
    NB --> R["/runs/[id] (Live arena then report)"]
    NR --> RR["/runs/[id] (scan stages then repo report)"]
    H --> R
    D -. admins only .-> AD["/admin (Control room)"]
    AD --> AR["/admin/runs/[id] (any report)"]
```

Signed-in navigation (sidebar on desktop, drawer on mobile): **Overview, New evaluation, History,
API keys, Account**, plus **Admin** for admins.

## 5. Key user flows

### 5.1 First run

```mermaid
flowchart TD
    A[Landing page] -->|Start testing| B[Sign in with Google or GitHub]
    B --> C{Has an API key?}
    C -->|No| D[API keys page: follow the tutorial, paste key, Save]
    D --> E
    C -->|Yes| E[New evaluation wizard]
    E --> F0{How does the tester get in?}
    F0 -->|Public| F
    F0 -->|Browser session| FC[Paste cURL, Import fills the form]
    F0 -->|Chat widget| FW[Fill in the wrapper settings]
    F0 -->|API token| FT[Bearer or X-API-Key]
    FC & FW & FT --> F
    F[1 Target: name, URL, description. Check connection]
    F --> G[2 Request format: fields, session mode, extra fields, custom headers]
    G --> H[3 Agents: generator and judge providers, budgets]
    H --> I[4 Reference facts: optional]
    I --> J[5 Review and launch: confirm authorization]
    J --> K[Live Agent Arena]
    K --> L[Report: verdict, score, categories, cases]
    L --> M[Download Markdown or start another run]
```

`/runs/new?demo=1` fills every field with the demo bot, so a first-time user can launch in one click.

### 5.2 Repo evaluation

```mermaid
flowchart TD
    A[Dashboard: Scan a repo] --> B[New evaluation, Evaluate repo tab]
    B --> C{Source}
    C -->|Public GitHub link| D[Paste link, optional branch]
    C -->|Private repo| E[Read-only token or ZIP upload]
    D & E --> F[Depth: quick or deep. AI review: off or a saved key]
    F --> G[Tick: I own this code or may scan it. Start]
    G --> H[Run page: Download the code, Read the project structure, Security scan, Quality, Known vulnerabilities, AI review, Score]
    H --> I[Repo report: verdict, 4 area scores, findings with file:line]
    I --> J[Open the line on GitHub, download Markdown, or Scan again]
```

Repo runs appear in the same History with a folder icon.

### 5.3 Error and edge states

| Situation | What the user sees |
|---|---|
| No key saved for the chosen provider | Inline message linking to API keys |
| Connection test fails | Friendly reason (timeout, not JSON, missing reply field, blocked URL) with a fix; 401/403 suggests My browser session or the wrapper, 404/405 suggests a wrong URL |
| Pasted text is not a cURL command | "That doesn't look like a cURL command" with the DevTools steps again |
| Repo link private or missing | A clear message to add a read-only token or upload a ZIP instead; a wrong branch says "Branch '...' was not found in this repo" |
| Repo too big | Size limit message (200 MB, 5,000 files) |
| A judge call failed | The case shows "unsure" with the real error, never a made-up FAIL |
| Already running a test | "You already have a run in progress. Wait for it or cancel it." |
| Daily limit reached | "Daily limit reached (5 runs per 24 hours)" |
| Server busy | "The server is busy. Try again in a few minutes." |
| Bot unreachable at preflight | Run ends ABORTED, report says nothing was tested, no verdict |
| Blocked account | 403 message on every page |
| WebGL missing | 2D blueprint shows the same state |
| Unknown page / crash | Themed 404 and error pages |

## 6. Screen-by-screen brief

### 6.1 Landing page `/`

Long-scroll story in six sections:

| # | Section | Content |
|---|---|---|
| 01 | Arena (hero) | "Black-box agent tester." headline, one-paragraph pitch, spec strip, live 3D arena demo badged as a demonstration |
| 02 | Pipeline | Scroll-driven story of the 9 steps (preflight to reporter), the arena follows the active step |
| 03 | Agents | Interactive robot crew: click a robot to read what it does and which backend node it is |
| 04 | Attack | Editorial "paper" section listing the 10 attack categories |
| 05 | Evidence | Four trust promises: evidence or it didn't happen, two models not one, numbers by code, your keys encrypted |
| 06 | Launch | Final call to action |

### 6.2 Sign-in `/login`

Split screen: an idle Supervisor robot on one side, Google and GitHub buttons on the other.

### 6.3 Overview `/dashboard`

Four stat tiles (Evaluations, Pass rate, Average score, Running now), a miniature lab mirroring any running evaluation,
agent activity, score history chart, recent runs and quick actions.

### 6.4 New evaluation `/runs/new`

A five-step wizard with a progress rail and a live configuration summary:

| Step | Fields |
|---|---|
| Target | **How does the tester get in?** (four cards: Public, My browser session, Chat widget (wrapper), API token), then name, URL, description, declared provider, **Check connection** (the target robot reacts to the real result) |
| Request format | Request field, response field, session mode, extra body fields (JSON), custom headers (name and value rows, max 20) |
| Agents | Generator provider, judge provider (warns when they are the same), initial turns, follow-up budget |
| Reference facts | Optional trusted facts (switches to reference mode) |
| Review & launch | Summary, "I am allowed to test this bot" checkbox, Launch |

Inline validation on step 1 (name, URL format). `aria-live` announces the connection result.

Access mode cards:

| Card | Panel content |
|---|---|
| Public, no login | Note that no login header is sent |
| My browser session | "Use the bot the way your browser does": numbered DevTools steps (Network, Fetch/XHR, Copy as cURL (bash)), a paste box and **Import**. Import fills URL, request and session fields, headers and extra fields, and lists what it found |
| Chat widget (wrapper) | "Test a chat box that has no API": the `WRAPPER_MODE=widget` settings to set, a reminder to put `WRAPPER_API_KEY` in a custom header, and **Fill in the wrapper settings** |
| API token | Bearer token (Authorization header) or API key (X-API-Key header) and the token field |

The tabs **Evaluate bot | Evaluate repo** sit above the wizard.

### 6.4a Evaluate repo tab (`RepoRunForm`)

One panel: repo link or ZIP drop zone, optional branch, optional read-only token (with how to make a
fine-grained token), scan depth (quick or deep), AI review (off or a saved key), the "I own this code
or may scan it" box and **Start scan**.

### 6.5 Run page `/runs/[id]`

While running:

- **Live Agent Arena** (3D): the target on a central dais, eight stations on a ring in pipeline
  order, the supervisor on a tower. The active robot moves and glows amber; packets fly between robots.
- **Agent inspector**: click a robot to see its role and backend node.
- **Backend counters**: cases, asked, judged, reviewed, adaptive round, LLM calls, target requests, errors.
- **Pipeline timeline** and **activity log**.
- **Cancel** button.

The page says plainly that individual questions and replies appear only in the report, because
the backend does not stream them.

When finished, the report replaces the arena; the final arena state stays one click away.
**Run again** starts the same test with the saved (encrypted) token and headers.

For a repo run (`RepoRunView`) the page shows the scan stages as a checklist instead of the arena,
then the repo report.

### 6.6 Report (component `ReportView`)

A printed-style lab report on the light paper surface:

1. Verdict block (PASS / FAIL / no verdict) with the reason and confidence (and its reasons).
2. Score ring with the pass mark.
3. Category bars with weights.
4. Severity meter.
5. Findings and recommended fixes.
6. Test cases, filterable by result, category and severity. Each case shows question and reply
   side by side, each judge's reasoning, evidence quotes and the reviewer's finding.
7. Models used and limitations.
8. **Download .md** button.

Bot replies are rendered as plain text, never HTML. A case the judge could not decide shows "?"
(unsure) with the reason, such as the judge provider's error.

### 6.6a Repo report (`RepoReportView`)

1. Verdict, overall score and reason.
2. Four area cards: Security, Code quality, Dependencies, Project setup (score or "not checked").
3. Summary, strengths and next steps.
4. Profile: languages, frameworks, entrypoints, tests, CI, chat endpoints found (with a link to Evaluate bot).
5. Findings filterable by area and severity. Each shows `file:line`, a masked snippet, why it
   matters, how to fix it, and a link to that exact line on GitHub at the scanned commit. AI
   review comments are marked as AI.
6. **Download .md** and **Scan again**.

### 6.7 History `/runs`

Searchable list with status and verdict filters. Repo runs carry a folder icon.

### 6.8 API keys `/keys`

One expandable section per provider: cost line, numbered tutorial (from `GET /providers`, so the
guide always matches the backend), key field, model choice, **Save**, **Test**, **Delete**. Saved
keys show only `••••last4`.

### 6.9 Account `/account`

Profile, sign-in provider, role, sign out.

### 6.10 Admin `/admin`

"Control room" with an animated tab indicator: **Overview** (stats, runs per day), **Users**
(block / unblock), **Runs** (stop, open report), plus cache statistics.

## 7. The robot crew

All robots are procedural three.js geometry (no downloaded models), sharing about 12 geometries and
10 materials. Ivory ceramic shells, deep teal mechanics, mint details, one status light each.

| Robot | Look | Backend node |
|---|---|---|
| Supervisor | Tall hovering column, visor disc, orbiting halo | `route()` |
| Profiler | Single wheel, big scanner lens, scan cone | `profiler` |
| Planner | Boxy draughtsman with a drafting board | `planner` |
| Question Generator | Squat fabricator with hopper and chute | `generator` |
| Executor | Tracked courier carrying an amber packet | `executor` |
| Judge | Three eyes and a balance beam | `judges` |
| Adaptive Attacker | Angular, forward-leaning, probe lance | `adaptive` |
| Reviewer | Rounded inspector with monocle and clipboard | `reviewer` |
| Report Generator | Printer cube stacking sheets | `reporter` |
| Target bot | Screen-faced sphere on a column (different design language) | the user's endpoint |

Robot states: idle, walking, thinking, scanning, communicating, executing, reviewing, warning,
completed, failed, absent. Status light: amber working, mint idle or done, red warning or failed.

## 8. Motion

- **Motion** (`motion/react`) for page transitions, the sliding nav indicator, staggered entrances,
  accordions, dialogs, counters that animate only when the value changes, and report bars.
- React Three Fiber `useFrame` for 3D.
- GSAP deliberately not used (one library per job).
- Reduced motion: Motion animations off, 3D renders one still frame, landing demo stops, CSS loops cut.

## 9. Accessibility

| Area | Rule |
|---|---|
| Contrast | Every text pair measured, WCAG AA 4.5:1 or better (e.g. mist on deep 10.5:1) |
| Keyboard | Skip links, visible amber focus ring, blueprint stations are buttons, Esc closes the drawer |
| Structure | Semantic header, nav, main, footer; `aria-current` on navigation |
| Live regions | Connection result, pipeline and activity log |
| 3D | Every canvas has `role="img"`, a description and a text twin |
| Dialogs | Native `<dialog>` replaces `window.confirm` |

## 10. Responsive and performance

| Concern | Approach |
|---|---|
| Breakpoints | Tested at 1440 × 900 desktop and 390 × 844 mobile |
| Phones | Drag-to-orbit only with mouse/trackpad so touch scrolling works; only the active label shows; wider field of view instead of cropping |
| Loading | three.js loaded only in the browser on pages that need it |
| GPU | Renders only while on screen and the tab is visible; pixel ratio capped (1.75, or 1.25 on low-power devices); shared geometry; instanced packets; no post-processing or textures |
| Fallback | No WebGL, a crash or a lost context shows the 2D SVG blueprint |

## 11. Content and tone

- Plain, short sentences: "Asking the bot", "Double-checking failures", "Writing the report".
- Errors say what happened and what to do next.
- No hype numbers on real data. The landing spec strip's playful figure is footnoted as part of
  the demo, not a real spec.

## 12. Screenshots

| Screen | File |
|---|---|
| Landing hero | `docs/screenshots/01-landing-hero.png` |
| Pipeline story | `docs/screenshots/02-landing-scroll-story.png` |
| Crew | `docs/screenshots/03-landing-crew.png` |
| Categories | `docs/screenshots/04-landing-categories.png` |
| Sign in | `docs/screenshots/05-sign-in.png` |
| Dashboard | `docs/screenshots/06-dashboard.png`, `07-dashboard-live.png` |
| New evaluation | `docs/screenshots/08-new-evaluation.png` (taken before the access-mode cards and the repo tab were added) |
| Live arena | `docs/screenshots/09-live-arena.png` |
| Report | `docs/screenshots/10-report.png` |
| History, keys, account, admin, 404 | `11` to `15` |
| Mobile | `20` to `24` |
