"""Chunk 14: evaluate any website, with or without a chatbot on it.

A user gives a URL. The tester loads the page (plain HTTP, and in a headless browser when
one is available), looks for a chatbot, and scores the site. Nothing is changed on the site;
the only thing ever sent is one optional "Hello" to a chat box (deep scan) to learn its API.

    fetch.py      SSRF-safe HTTP (every redirect hop checked), size caps
    htmlparse.py  tiny HTML tree on the standard library + reading-ease formula
    render.py     Playwright: rendered HTML, requests, timings, axe-core, Tab check, chat probe
    detect.py     chat widgets (Intercom, Drift, Tidio, ...), home-made chats, chat API + fields
    checks.py     content, trust, accessibility, security, performance findings
    scoring.py    findings -> category scores -> PASS / FAIL
    runner.py     runs all of the above for one job
    report_md.py  Markdown download

If a bot is found, the report carries ready settings for "Evaluate bot" (endpoint, request and
response field) or, for vendor widgets, for the chat-wrapper's widget mode.
No LLM key and no token are needed.
"""
