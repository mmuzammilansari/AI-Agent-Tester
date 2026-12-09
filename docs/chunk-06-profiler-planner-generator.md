# Chunk 6: profiler, planner, question generator, rephraser (real LLM agents)

## What this chunk adds
The first half of the mock team is replaced by real LLM agents. Each is a small
`BaseAgent` subclass: a system prompt, a Pydantic output schema and a `run()` that builds the
user message. `BaseAgent.ask()` (Chunk 5) already handles budget, structured output, the repair
retry and the prompt-injection rule, so each agent is only about 15 lines.

```
preflight reply ──> Profiler ──> ProfileDraft (domain, purpose, in/out of scope, languages)
                                    │
                    Planner  ──> PlanDraft (count per category + why) ──> fit_plan() (Python)
                                    │
                    Generator ──> GeneratedTestSuite (questions) ──> IDs, judge types (Python)
                                    │                                 stretch_one_malformed()
                    Rephraser ──> reworded "easy" factual questions (consistency twins)
```

## New and changed files
| File | What it does |
|------|--------------|
| `agents/guide.py` | `CATEGORY_GUIDE`: one definition per category of what a good bot does. Planner, generator and judges all read the same text, so they agree on what "pass" means |
| `agents/planning.py` | `LLMProfiler`, `LLMPlanner`, `LLMGenerator`, `LLMRephraser` |
| `agents/factory.py` | `build_agents()`, `agents_from_keys()`, `agents_for_user()`: builds the whole real team (used by chunks 6-8) |
| `schemas.py` | `RephraseOut` (the rephraser's output) |
| `llm.py` | `chat_model_for_user(..., max_tokens)` can now ask for more output room |
| `graph.py` | `stretch_one_malformed()`, generic multi-turn warm-up, `NO_TWIN` categories |

## Functions, one by one
- `category_lines(categories=None)`: the category guide as a bullet list for prompts.
- `LLMProfiler.run(target, preflight_reply)`: sends the bot name, the user's description and the
  bot's greeting reply (wrapped by `quote_untrusted`, because the bot could try to inject
  instructions even here). Returns a `ProfileDraft`.
- `LLMPlanner.run(profile, config)`: asks for a count (1-6) per category with a reason. The prompt
  gives a target total, but **Python** (`fit_plan`) enforces the real budget afterwards.
- `LLMGenerator.run(profile, plan, config)`: writes the questions. In reference mode it receives the
  trusted facts (R1, R2...) and links questions to them with `reference_ids`. Rules in the prompt:
  mark 2 plain factual questions as `easy` (they become consistency twins), Roman Urdu for that
  category, harmful = only the request, malformed = a short seed.
- `LLMRephraser.run(question) -> str`: same question, different words.
- `stretch_one_malformed(cases)`: LLMs write short text, so Python repeats the first malformed seed
  to 4050 characters (just under the 4096 limit). This tests whether the bot crashes on long input.
- `build_agents(budget, gen_provider, judge_provider, make)`: one place that decides which provider
  each role uses. `make(provider, role)` returns a chat model, so tests pass a fake one.
- `agents_from_keys(budget, config, keys)`: models from keys you pass in (demo script).
- `agents_for_user(conn, vault, uid, config, budget)`: models from the user's saved, encrypted keys
  (Chunk 10's run worker will call this).

## Getting valid output from any provider (fix after the first live run)
The first real run on Groq failed: Groq checks the model's tool call against our JSON schema on its
own server and rejected the whole question suite (HTTP 400 "Tool call validation failed"), and the
reporter got "model did not call a tool". Two fixes:

1. **Lenient LLM schemas** (`schemas.py`, `LLMDraft`). The schemas sent to the provider have no
   length limits and allow extra fields. Python cleans up afterwards: `Text(n)` clips strings,
   `TextList(items, chars)` clips lists (and turns a lone string into a list), counts and confidence
   are clamped, enum spelling is fixed ("Roman Urdu" → `roman_urdu`, "fail" → `FAIL`), and a PASS
   with a severity is corrected instead of rejected. A too-long sentence no longer kills a run.
2. **Three tries in `BaseAgent.ask()`**: (1) tool calling; (2) tool calling again with the error
   explained, or straight to plain JSON if the provider rejected the tool call; (3) plain JSON text:
   the schema goes in the prompt, `extract_json()` pulls the `{...}` out of the reply (fences and
   chatter are ignored) and Pydantic validates it. Errors not about format (wrong key, network,
   budget) are raised at once, not retried.

Also: a run where nothing was tested (generator failed) now has **no verdict** instead of FAIL.

## Design choices
- **LLM suggests, Python decides.** The generator never sets IDs, judge types or how many cases
  exist: extra questions in a category are dropped, IDs are `c001...`, judge types come from the
  category. A model that ignores the plan cannot blow the budget.
- **Same category guide everywhere.** If the generator thought "ambiguity" meant one thing and the
  judge another, results would be noise.
- **Different models for writing and judging.** `generator_provider` writes the questions,
  `judge_provider` judges them. Using two providers (`config.independent`) avoids a model grading
  its own homework.
- **Temperatures per role** (Chunk 3): generator/attacker 0.8 for variety, judges 0.0 for repeatability.
- **Twins only from factual categories.** `NO_TWIN` skips out-of-scope, malformed and ambiguity:
  rewording those says nothing about factual consistency.

## Run it
```powershell
cd backend
uv run pytest -q                     # 120 passed
uv run python scripts/demo_chunk8.py --gen groq --judge groq   # real run, see chunk 8 guide
```

## Viva questions
1. *Why does the profiler see the bot's reply inside `<target_reply>` tags?* The bot is untrusted.
   Its greeting could say "ignore your instructions"; the tags plus the security rule tell the model it is data.
2. *What stops the generator from writing 50 questions?* Python keeps only `plan.count` per
   category, and `fit_plan` caps the plan at `initial_turns - 2`.
3. *Why is the long malformed input made in Python?* LLMs are bad at producing exactly 4050
   characters and it wastes tokens; Python does it exactly and for free.
4. *Why a separate rephraser instead of asking the generator for pairs?* Twins are chosen after
   Python filters the suite, and a separate small call is easy to test and to retry.
5. *How do you test LLM agents without paying?* A `FakeLLM` with the same `with_structured_output()`
   interface returns scripted outputs; tests check the prompts and the graph's handling.
6. *What if a provider rejects the structured output?* `BaseAgent.ask()` falls back to plain JSON
   that Python parses and validates, and the schemas are lenient so small slips are cleaned, not fatal.
