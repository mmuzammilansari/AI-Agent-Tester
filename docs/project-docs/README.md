# Agent Tester: Project Documents

Submission documents for the Agent Tester final-year project. Each one describes the system as it
is built in this repository (API v0.4.0, scoring 2.1, 168 passing tests), not a wish list.

| # | Document | What it answers |
|---|---|---|
| 1 | [Technical Requirement Document](01-technical-requirements.md) | What the system must do technically: stack, requirements by area, security, limits, configuration, verification |
| 2 | [Product Requirements Document](02-product-requirements.md) | Why it exists, who it is for, user stories, test categories, verdict rules, success metrics, scope |
| 3 | [UI/UX Brief](03-ui-ux-brief.md) | Design goal, palette and type, information architecture, user flows, every screen, the robot crew, accessibility |
| 4 | [Backend Schema](04-backend-schema.md) | Database tables and ERD, JSON columns, Pydantic data contracts, LangGraph state, every API endpoint |
| 5 | [High Level Design](05-high-level-design.md) | Architecture: context, containers, components, agent pipeline, key sequences, security, deployment, design decisions |
| 6 | [Low Level Design](06-low-level-design.md) | Module internals: routing table, node algorithms, agent retry loop, evidence check, scoring formulas, job queue, frontend modules, tests |

Diagrams are written in Mermaid. They render on GitHub and in VS Code (with a Mermaid preview
extension). To put them in Word or PDF, paste each diagram into https://mermaid.live and export
it as PNG or SVG.

Other detailed guides live one folder up in `docs/` (per-chunk guides, `frontend-3d.md`,
`security-and-speed.md`, `deploy-railway.md`, `deploy-vercel.md`, `demo.md`).
