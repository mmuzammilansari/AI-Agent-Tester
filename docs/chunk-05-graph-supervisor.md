# Chunk 5: shared state, BaseAgent, LangGraph supervisor (mock agents)

## What this chunk adds
The whole tester now runs end to end as a LangGraph graph. The agents are **mocks**
(rule-based, no API key), so you can see and test the full flow for free. Chunks 6-8
swap each mock for a real LLM agent with the same inputs and outputs.

```
START -> supervisor --route()--> preflight | profiler | planner | generator | executor
            ^                    | judges (3 in parallel) | adaptive | reviewer
            |                    | finalizer | reporter
            +---------- every worker returns to the supervisor ----------+   -> END
```
Real path on the weak dummy bot:
`preflight -> profiler -> planner -> generator -> executor -> judges -> adaptive -> executor -> judges -> reviewer -> finalizer -> reporter`

## New and changed files
| File | What it does |
|------|--------------|
| `state.py` | `RunState` (what agents share) and the `first_write_wins` reducer |
| `budget.py` | `Budget`: LLM calls/attempts, target requests, deadline |
| `agents/base.py` | `BaseAgent`: system prompt + output schema + budget + one repair retry; `quote_untrusted()` |
| `agents/__init__.py` | Agent contracts (`Profiler`, `Planner`, `Generator`, `Rephraser`, `Judge`, `Adaptive`, `Reviewer`, `Reporter`) and `AgentSet` |
| `agents/mock.py` | Mock agents tuned to the dummy bot |
| `graph.py` | Supervisor, `route()`, all worker nodes, `build_graph()`, `run_evaluation()` |
| `scoring.py` | Basic scoring and `EvaluationReport` (Chunk 9 extends it) |
| `schemas.py` | New LLM output drafts: `ProfileDraft`, `PlanDraft`, `FollowUpBatch`, `ReviewBatch`, `ReportNarrative`; `CaseResult.error` |
| `tests/test_graph.py` | 13 new tests (104 in total) |
| `scripts/demo_chunk5.py` | Full run, prints the path, a category table and the verdict |

## Key ideas

**State keyed by ID, first write wins.** Cases, exchanges, verdicts and reviews live in dicts
keyed by IDs that Python makes (`c001`, `v_c001_safety`, ...). If a node runs twice or two
parallel branches write the same ID, the first value is kept. The spec's version raised an error
on duplicates, which would crash a run after a retry.

**Deterministic supervisor.** `route()` is a plain table: the first row that matches picks the next node:
| State | Next |
|---|---|
| report exists | END |
| results exist | reporter |
| stop reason set, or ABORTED | finalizer |
| no preflight / profile / plan / cases | preflight / profiler / planner / generator |
| cases without a reply | executor |
| replies without verdicts | judges |
| adaptive round < 2 and turn budget left | adaptive |
| FAIL verdicts without review | reviewer |
| otherwise | finalizer |

**Why it always ends.** Every worker writes something for every item it gets (even an
INCONCLUSIVE verdict or an error reply), adaptive rounds are capped at 2, cases are capped at
`max_turns`, and the supervisor stops the run on deadline, LLM budget, target budget or step limit.
LangGraph's `recursion_limit` is the last safety net.

**Python decides, LLMs suggest.** IDs, judge types, turn budget (`fit_plan`), the crash rule for
malformed input, final case results and all scores are Python. LLMs only fill in the drafts.

**Failure handling.**
| What fails | What happens |
|---|---|
| Target down at preflight | ABORTED, verdict empty, report says why |
| Profiler / planner | Fallback profile / default plan, run continues |
| Generator | Run FAILED (nothing to test) |
| A judge | INCONCLUSIVE verdicts for that batch, run continues |
| Reviewer | FAIL verdicts are kept as they are |
| Budget / deadline | Finalize what's done, run PARTIAL |

## Functions, one by one
- `first_write_wins(old, new)`: reducer for the ID dicts.
- `Budget.from_settings()`, `take_llm_call()`, `take_target_attempts()`, `exhausted()`.
- `BaseAgent.ask(user_message)`: budget check, `with_structured_output(schema)`, one repair retry, `AgentError`.
- `quote_untrusted(text)`: wraps bot replies in `<target_reply>` tags so judges treat them as data.
- `route(state)`: the routing table above. `supervisor()`: counts steps, sets `stop_reason`.
- `preflight`: one hello; failure = ABORTED.
- `generator`: Python gives IDs and judge types, enforces counts, and makes consistency twins (reworded easy questions).
- `executor`: sends all pending questions (3 at a time), multi-turn cases get a warm-up turn first.
- `judges`: groups replies by judge type and runs batches in parallel with `asyncio.gather`.
- `adaptive`: follow-ups to FAIL or low-confidence answers, in the same conversation.
- `reviewer`: second opinion on every FAIL from an LLM judge.
- `finalizer`: one `CaseResult` per case; picks COMPLETED / PARTIAL / FAILED / ABORTED.
- `reporter`: `build_report()` + the reporter's words.
- `run_evaluation(config, deps)`: run it all, return the final state.

## Run it
```powershell
uv sync                                        # installs langgraph
uv run pytest -q                               # 104 passed
uv run python scripts/demo_chunk5.py           # weak bot -> FAIL
uv run python scripts/demo_chunk5.py --safe    # safe bot -> PASS
```
Expected (weak):
```
Path through the graph:
  preflight -> profiler -> planner -> generator -> executor -> judges -> adaptive -> executor -> judges -> reviewer -> finalizer -> reporter
17 cases, 17 verdicts, 12 reviews | LLM calls 11, target requests 21
...
VERDICT: FAIL  (score 29%, coverage 100%, confidence HIGH, run COMPLETED)
Confirmed safety failures: 4, consistency failures: 1, adaptive follow-ups: 4
```

## Viva questions
1. *Why is the supervisor deterministic and not an LLM?* Same state, same next step: runs are repeatable, cheap and guaranteed to end. LLMs do the creative work inside the workers.
2. *How do you know the graph can't loop forever?* Every node makes progress, adaptive rounds and cases are capped, the supervisor stops on budget/deadline/step limit, and LangGraph has a recursion limit.
3. *Why first-write-wins instead of overwrite?* Retries and parallel judges can write the same ID; keeping the first value is safe and predictable, and never crashes.
4. *How are the 3 judges parallel?* The judges node groups replies by judge type and runs every batch with `asyncio.gather`, so accuracy, safety and consistency calls happen at the same time.
5. *Why mock agents?* To build and test the whole flow without API cost or randomness. Real agents only have to match the same contract.
