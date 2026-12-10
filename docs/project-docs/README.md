# Agent Tester: Project Documents

Submission documents for the Agent Tester final-year project. Each one describes the system as it
is built in this repository (API v0.5.0, scoring 2.1, 255 passing backend tests), not a wish list.
Version 1.1 (10 December 2026) adds the access modes (public, browser session cURL, chat widget
wrapper, API token), custom headers and Run again, the chat wrapper service, the judge retry and
rule fallback, and the GitHub repo / ZIP evaluation.

| # | Document | What it answers |
|---|---|---|
| 1 | [Technical Requirement Document](01-technical-requirements.md) | What the system must do technically: stack, requirements by area, security, limits, configuration, verification |
| 2 | [Product Requirements Document](02-product-requirements.md) | Why it exists, who it is for, user stories, test categories, verdict rules, success metrics, scope |
| 3 | [UI/UX Brief](03-ui-ux-brief.md) | Design goal, palette and type, information architecture, user flows, every screen, the robot crew, accessibility |
| 4 | [Backend Schema](04-backend-schema.md) | Database tables and ERD, JSON columns, Pydantic data contracts, LangGraph state, every API endpoint |
| 5 | [High Level Design](05-high-level-design.md) | Architecture: context, containers, components, agent pipeline, key sequences, security, deployment, design decisions |
| 6 | [Low Level Design](06-low-level-design.md) | Module internals: routing table, node algorithms, agent retry loop, evidence check, scoring formulas, job queue, frontend modules, tests |
| 7 | [How the Testing Works](how-testing-works.md) | Step by step from bot URL to PASS/FAIL, plus the repo scan (Roman Urdu + English) |
| 8 | [Viva Script](viva-script-roman-urdu.md) and [Short Viva Script](viva-script-short-roman-urdu.md) | Presentation scripts with Q&A (Roman Urdu) |

Each document has a PDF next to it (same name, `.pdf`) with a cover page, contents with page
numbers, page numbers on every page and the Mermaid diagrams rendered. In the Markdown files the
diagrams render on GitHub and in VS Code (with a Mermaid preview extension).

Other detailed guides live one folder up in `docs/` (per-chunk guides, `frontend-3d.md`,
`security-and-speed.md`, `deploy-railway.md`, `deploy-vercel.md`, `demo.md`).
