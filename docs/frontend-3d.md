# Frontend redesign: Autonomous Robotics Laboratory

This guide covers the redesigned website: the design system, the 3D robots, the Live Agent
Arena, the motion system, and how it was tested. Screenshots are in [`docs/screenshots/`](screenshots/).

## 1. What changed

The redesign keeps the same routes, API calls, Firebase sign-in, forms and fields. It replaces how
everything looks and adds the 3D lab.

| Route | Before | Now |
|---|---|---|
| `/` | Static landing page | 3D arena demo hero (labelled *Demonstration*), scroll-driven pipeline story, interactive robot crew, editorial categories section, footer |
| `/login` | Card with two buttons | Split screen: an idle Supervisor robot on one side, the same Google and GitHub sign-in on the other |
| `/dashboard` | A table of runs | Overview stats, a miniature lab that mirrors any running evaluation, agent activity, score history chart, recent runs, quick actions |
| `/runs` | *(new)* | Evaluation history with search, plus status and verdict filters. It uses the existing `GET /runs`. |
| `/runs/new` | One long form | Five guided steps: Target, Request format, Agents, Reference facts, Review & launch. The target robot reacts to the real connection check. It also has a configuration summary. `?demo=1` fills in the demo bot. |
| `/runs/[id]` | Spinner and stage list | **Live Agent Arena**, agent inspector, backend counters, pipeline timeline and an activity log. When the run ends, the report replaces them, and the final arena state is one click away. |
| report | Cards | A printed-style lab report on the light paper surface. It has a verdict block, score ring with the pass mark, category bars, a severity meter, findings and fixes, and test cases filterable by result, category and severity. Each case shows the question and reply side by side, the judge reasoning, evidence quotes and the reviewer's finding. |
| `/keys` | Cards | Settings layout: an expandable section per provider with a numbered tutorial, plus save, test and delete |
| `/account` | *(new)* | Profile from `POST /auth/session`, role, session sign-out |
| `/admin`, `/admin/runs/[id]` | Tabs | "Control room" with an animated tab indicator, the same stats, users (block and unblock) and runs (stop, report) |
| 404, errors | Next.js defaults | Themed pages (`not-found.tsx`, `error.tsx`) |

`window.confirm` was replaced by an accessible dialog: `ConfirmProvider` / `useConfirm` in `components/ui.tsx`.

## 2. Design system

**Palette:** Happy Hues palette 10. Raw values exist once, in `src/app/globals.css` (`--lab-*`).
Tailwind names point at them: `bg-lab`, `bg-lab-deep`, `bg-lab-panel`, `text-mist`, `text-faint`,
`bg-amber`, `bg-paper`, `text-paper-ink`, `text-danger-text` and so on.

| Token | Value | Use |
|---|---|---|
| `lab` | #004643 | primary background (marketing sections, sign-in form) |
| `lab-deep` | #001E1D | page background, 3D clear colour |
| `lab-panel` / `lab-raised` | #00302E / #0A3A38 | derived panel tones |
| `ink` / `mist` / `faint` | #FFFFFE / #ABD1C6 / #7FA89C | text, three levels |
| `amber` | #F9BC60 | primary action and "active process" only |
| `paper` / `paper-ink` / `paper-muted` | #E8E4E6 / #0F3433 / #2E6B5E | the report and the categories section |
| `danger` / `danger-text` / `paper-danger` | #E16162 / #F2A1A1 / #A33536 | failure fills, failure text on teal, failure text on paper |

**Contrast:** every text pair was measured against WCAG AA (4.5:1 or better). Some examples:

- mist on deep: 10.5
- faint on panel: 5.5
- amber-ink on amber: 10.3
- paper-muted on paper: 4.9
- paper-danger on paper: 5.3
- danger-text on panel: 7.1

The raw #E16162 only reaches 3.1:1 on #004643. That is why failure *text* uses the derived tints.

**Type:** Space Grotesk for headings, Manrope for body text, IBM Plex Mono for technical labels
(the `eyebrow` class). They are loaded with `next/font`, so there is no layout shift.

**Shape:** small radii (`rounded-tile` 6 px, `rounded-panel` 10 px), hairline borders and a
"plate" inset highlight, for a machined look rather than bubbly cards.

**Status never relies on colour alone.** `Badge` always shows an icon and a word. `SeverityText` shows a
4-bar meter and the word. Charts add ✓ and ✗ glyphs and a screen-reader list.

## 3. The robots (`src/components/three/`)

All robots are procedural: no downloaded models, no licensing questions. `kit.ts` creates about 12
unit-sized geometries and 10 materials **once**. Every part is a `<P>` mesh that reuses them,
so the whole crew costs a few GPU buffers.

| Robot | Silhouette and equipment | Backend node |
|---|---|---|
| Supervisor | tall hovering column, wide visor disc, orbiting halo; stands on the tower | `route()` |
| Profiler | single wheel, big scanner lens, sweeping scan cone | `profiler` |
| Planner | boxy draughtsman holding a drafting board with the plan | `planner` |
| Question Generator | squat fabricator with an intake hopper and a chute | `generator` |
| Executor | tracked courier, long arm carrying an amber question packet | `executor` |
| Judge | three eyes (one per judge) and a balance beam | `judges` |
| Adaptive Attacker | angular, forward-leaning, shoulder fins and a probe lance | `adaptive` |
| Reviewer | rounded inspector with a monocle and a clipboard | `reviewer` |
| Report Generator | printer cube stacking report sheets | `reporter` |
| Target bot | a different design language: a screen-faced sphere on a column with a speech ring | your endpoint |

**Materials:**

- ivory ceramic shells;
- deep-teal metal mechanics;
- mint details;
- one status light per robot: amber when working, mint when idle or done, red for warning or failed.

**States:** `Robot.tsx` has one `useFrame` that animates the body, head, arms, a spinning part and
effects for each state:

- idle, walking, thinking, scanning, communicating;
- executing, reviewing, warning, completed, failed;
- absent (the target before it enters).

Robots walk by lerping toward a goal position, and they turn to face the target.

## 4. Live Agent Arena

The floor plan lives in `lib/arenaLayout.ts`:

- the target on a central dais;
- eight stations on a ring in pipeline order;
- the supervisor on a tower.

The 3D scene (`ArenaScene.tsx`) and the 2D blueprint (`lab/Blueprint.tsx`) share it, so they always agree.

**Truthfulness rule.** `lib/agents.ts › arenaState()` turns the run's **real** fields from
`GET /runs/{id}` into robot poses:

- `status`;
- `stage`;
- `progress.steps_done`;
- `overall_verdict`.

What each stage shows:

| Stage | What the arena shows |
|---|---|
| preflight | the target walks in from the front, the supervisor communicates |
| profiler | the profiler drives up to the target and scans it |
| planner | the planner "thinks" over its board |
| generator | packets travel from the generator to the executor |
| executor | the executor approaches the target; packets go to the target and back to the judge |
| judges | the judge's three eyes review incoming packets |
| adaptive | the attacker leans in with its warning light; packets go to the target |
| reviewer | packets go from the judge to the reviewer |
| reporter | packets go from the supervisor to the report generator |
| finished | robots that ran show "completed"; the target shows the verdict (failed or completed) |

Nothing in the arena invents results:

- Counters are shown exactly as the backend sends them.
- Individual questions and replies appear only in the report, because the backend does not stream them during a run (the page says so).
- The landing hero runs a timer through the stage order. It is badged **"Demonstration: not a real evaluation"** and never shows a score.

**Controls:**

- drag to orbit (mouse and trackpad only, so phones keep normal scrolling);
- buttons to rotate, zoom in, zoom out and reset;
- a 2D/3D switch;
- click a robot (or a blueprint station, or a pipeline step) to inspect it.

The mouse wheel is **not** captured, so the page always scrolls.

## 5. Motion system

The project uses **Motion** (`motion/react`) for UI animation, R3F `useFrame` for 3D, and CSS for tiny loops:

- page transitions in `app/template.tsx`;
- the sliding nav indicator (`layoutId`);
- staggered section entrances;
- accordions and dialogs;
- stat numbers that count only when the value really changes (`AnimatedNumber`);
- report bars that fill on view.

GSAP was **not** added: Motion and `useFrame` cover every sequence, and a second animation library
would only add weight.

**Reduced motion:**

- `<MotionConfig reducedMotion="user">` turns Motion animations off;
- `SceneCanvas` renders one still frame (no render loop);
- the landing demo stops cycling;
- a global CSS rule cuts CSS animations.

## 6. Performance

- Three.js is loaded **only in the browser**, with `next/dynamic({ ssr: false })` in `components/lab/*`. There are no hydration mismatches, and pages without 3D never download it.
- `SceneCanvas` renders continuously only while the canvas is on screen (IntersectionObserver) **and** the tab is visible. Otherwise it switches to `frameloop="demand"`.
- The device pixel ratio is capped at 1.75 (1.25 on low-power devices). Low power means 4 or fewer cores, 4 GB or less memory, Save-Data, or a phone-width screen. Shadows and antialiasing are off on those devices.
- Geometry and materials are shared. Packets use one `InstancedMesh` per flow. Per-robot light materials are disposed on unmount, and R3F disposes the renderer.
- There is no post-processing and there are no textures. Fog hides the floor edges.
- Narrow canvases widen the field of view (`ResponsiveFov`) instead of cropping the arena. Phones show only the active label.

**Failure handling:** if WebGL is missing, the scene throws, or the context is lost, the page shows the
2D blueprint instead. Every essential action works without WebGL.

## 7. Accessibility

- Skip links, a semantic `header`, `nav`, `main` and `footer`, and `aria-current` on navigation.
- A visible amber focus ring on every control.
- Labelled form fields. Inline validation on step 1 of the new-evaluation form (name, URL format).
- `aria-live` on the connection result, the pipeline and the activity log.
- Every 3D canvas has `role="img"` and a description, plus a text twin:
  - the Live Arena has the pipeline list, the inspector and the counters;
  - the landing demo has a live caption;
  - the blueprint stations are keyboard buttons.
- The mobile drawer closes with Esc. Confirm dialogs use the native `<dialog>`, which traps focus.

## 8. Testing and results

Run in the container on 8 Dec 2026:

| Check | Result |
|---|---|
| `npm run typecheck` (`tsc --noEmit`) | passes |
| `npm run build` (Next.js 16.5.1, Turbopack) | passes; all 11 routes compile |
| Lint | the project has no ESLint config (Next 16 removed `next lint`), so none was run |
| Screenshots of every route, desktop 1440×900 and mobile 390×844 (Playwright with software WebGL) | 40 captured, 20 kept in `docs/screenshots/` |
| Browser console | no errors |
| Scroll story, crew selection, live arena on desktop and mobile | checked visually |

**Browser console details:**

- The only warning is `THREE.Clock … deprecated`. It comes from inside `@react-three/fiber` 9.8 with three 0.187, not from our code.
- One real bug was found and fixed: labels mounting and unmounting caused a `removeChild` error.

**What could not be tested here.** There are no Firebase credentials in the container, so the screenshot
harness fakes the signed-in session and answers the API with fixtures. The report fixture is a real
`EvaluationReport` produced by the backend's mock agents against the dummy bot. Not yet verified:

- real Google and GitHub sign-in;
- a real live run;
- the Markdown download against the real backend.

Please check these on your PC.

**Bundle:** three, @react-three/fiber, @react-three/drei, motion and lucide-react were added to
`dependencies`, and @types/three to `devDependencies`. The 3D code is a separate chunk that loads only
on the pages that show a scene.

## 9. Viva questions

1. **Why are the robots procedural instead of GLB models?** There are no licensing or asset-pipeline issues, the code is tiny, the geometry is shared, and each robot's parts can be animated independently by state.
2. **How do you avoid faking the live animation?** `arenaState()` is a pure function of the backend's `status`, `stage`, `steps_done` and verdict. The only timer-driven arena is the landing demo, and it is badged as a demonstration.
3. **How does the page avoid hydration errors with Three.js?** WebGL code is imported only through `next/dynamic` with `ssr: false`, and every page that uses it is a client component.
4. **What happens without WebGL?** `SceneCanvas` checks for a context, catches render errors and listens for `webglcontextlost`, then shows the SVG blueprint. It draws the same state from the same floor plan.
5. **How do you keep the GPU idle?** `frameloop="demand"` when the canvas is off screen, the tab is hidden, or the user prefers reduced motion. The pixel ratio is capped, and resources are shared and instanced.
6. **Why GSAP was not used:** Motion already handles UI sequences and `useFrame` handles 3D, so one library per job is enough.
7. **How is contrast guaranteed?** Every token pair was measured. Where a palette colour fails (red on teal), a derived tint is used for text.
