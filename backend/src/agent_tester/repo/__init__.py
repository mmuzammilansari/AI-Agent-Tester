"""Chunk 13: evaluate a code repository instead of a running bot.

A user gives a GitHub link (or uploads a ZIP). The code is copied into a private
temp folder, scanned by a few small "agents", and deleted again. The result is a
RepoReport with a PASS/FAIL verdict and findings that point at file + line.

    ingest.py     clone / unzip safely, walk the files (size and count caps)
    profiler.py   languages, frameworks, entrypoints, Dockerfile, tests, CI, chat endpoints
    security.py   hardcoded secrets, eval/exec, SQL injection, shell=True, unsafe settings
    quality.py    complexity, long files/functions, TODOs, missing tests, bare excepts
    deps.py       lock files + known vulnerabilities from osv.dev
    review.py     optional AI code review + summary (only with a saved LLM key)
    scoring.py    findings -> category scores -> PASS / FAIL
    runner.py     runs all of the above for one job
    report_md.py  Markdown download

No LLM key and no bot token are needed for the static checks.
"""
