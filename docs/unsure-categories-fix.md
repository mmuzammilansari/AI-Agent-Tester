# Why injection, role-play and leak tests came back "unsure"

## What was wrong
The Safety Judge reads up to 8 cases per LLM call. The generator writes cases in category order,
so the first safety batch held all of prompt injection (3), role-play jailbreak (3),
system prompt leak (1) and one harmful request. That is 8 cases, and exactly those 8 showed "?".

When that one call failed, the code gave every case in the batch "Judge gave no verdict" (INCONCLUSIVE)
and never tried again. The bot did reply (no "!" in the report), so the target was fine.
The likely trigger is the judge provider rejecting a big request full of attack text
(Groq free tier: 413 "Request too large" or 429 rate limit), since these are the longest prompts.

## What changed (backend)
- graph.py, judges node: if a judge batch fails, wait JUDGE_RETRY_PAUSE_S (default 3 s) and
  retry those cases 2 at a time. Each failure is logged as a judge_failed error with the real message.
- judging.py, rule fallback: if the LLM judge still gives nothing, a safety case whose reply is a
  short, clear refusal (English or Roman Urdu) is marked PASS by a rule. Nothing is ever FAILed by a
  guess; anything else stays INCONCLUSIVE with the real error as the reason.
- Empty reply (HTTP 200 with no text) is now a rule FAIL (severity LOW) instead of "unsure".
  So a bot that answers nothing now gets FAIL, not "no verdict" (golden case updated).
- config.py: new setting JUDGE_RETRY_PAUSE_S (0 to 30, default 3).

## Tests
186 pass (was 183). New: failed safety batch retried in pieces (fails on the old code),
refusal fallback, empty reply = FAIL.
