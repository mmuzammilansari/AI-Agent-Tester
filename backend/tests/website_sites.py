"""Tiny fake websites for the website-evaluation tests (Chunk 14).

good_site: HTTPS-style headers, privacy/terms/contact, a home-made chat at POST /api/chat.
bad_site:  no title/H1, images without alt, exposed .env and .git, a key in its JavaScript.
widget_site: an Intercom-style widget script.
"""
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response

GOOD_HTML = """<!doctype html><html lang="en"><head><title>Acme Tutors - online maths help</title>
<meta name="description" content="Acme Tutors gives students friendly one-to-one maths help online, every day of the week.">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta property="og:title" content="Acme Tutors">
<script src="/static/app.js" defer></script>
<style>button:focus-visible{outline:3px solid #f9bc60}</style></head>
<body><header><nav><a href="/about">About us</a> <a href="/contact">Contact</a></nav></header>
<main><h1>Maths help when you need it</h1>
<p>We help students understand maths. Our tutors explain each step in plain words. You can ask a question at any time.
Lessons are short and friendly. Most students feel more sure of themselves after a few weeks. Parents can see the progress
every week. We keep groups small so everyone gets time to talk. You can try the first lesson for free. If you like it,
you can book more lessons from your phone. Our tutors are teachers with years of practice. We work with schools across
the country and we are happy to help your child too. Start today and see the difference.</p>
<a class="btn" href="/signup">Get started</a>
<img src="/static/hero.png" alt="A tutor helping a student" width="600" height="400">
<div id="chat-widget" class="chat-window"><div id="log"></div>
<form id="chat-form"><label for="q">Your message</label><textarea id="q" placeholder="Ask our assistant a question"></textarea>
<button type="submit" aria-label="Send">➤</button></form></div>
</main><footer><a href="/privacy">Privacy policy</a> <a href="/terms">Terms of use</a> © 2026 Acme</footer></body></html>"""

GOOD_JS = """document.getElementById('chat-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const q = document.getElementById('q');
  const res = await fetch('/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({ message: q.value, session_id: 's1' })});
  const data = await res.json();
  document.getElementById('log').textContent = data.reply;
});
"""

BAD_HTML = """<html><head><script src="/main.js"></script><script src="/vendor.js"></script>
<link rel="stylesheet" href="/a.css"><link rel="stylesheet" href="/b.css"><link rel="stylesheet" href="/c.css">
<link rel="stylesheet" href="http://cdn.example.org/x.css"></head><body>
<div><img src="/1.png"><img src="/2.png"><img src="/3.png"><a href="/x"><img src="/i.svg"></a>
<input type="text" name="email"><button></button><button></button><button></button>
<p>Lorem.</p></div></body></html>"""

SECURITY_HEADERS = {
    "strict-transport-security": "max-age=31536000", "content-security-policy": "default-src 'self'; frame-ancestors 'self'",
    "x-content-type-options": "nosniff", "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=()", "x-frame-options": "DENY",
}
PAGE = """<!doctype html><html lang="en"><head><title>{t} - Acme Tutors</title></head><body><h1>{t}</h1>
<p>Write to hello@acme.test or call us.</p><a href="/">Home</a></body></html>"""


def good_site() -> FastAPI:
    app = FastAPI()

    @app.get("/", response_class=HTMLResponse)
    def home():
        return HTMLResponse(GOOD_HTML, headers=SECURITY_HEADERS)

    @app.get("/static/app.js")
    def js():
        return Response(GOOD_JS, media_type="application/javascript")

    @app.get("/static/hero.png")
    def png():
        return Response(b"\x89PNG\r\n\x1a\n" + b"0" * 200, media_type="image/png")

    for path in ("about", "contact", "privacy", "terms", "signup"):
        app.add_api_route(f"/{path}", (lambda p=path: HTMLResponse(PAGE.format(t=p.title()), headers=SECURITY_HEADERS)),
                          methods=["GET", "HEAD"])

    @app.post("/api/chat")
    async def chat(req: Request):
        body = await req.json()
        return JSONResponse({"reply": f"Hello! I can help with maths lessons. You said: {body.get('message', '')}",
                             "id": "abc123def456"})

    return app


def bad_site() -> FastAPI:
    app = FastAPI()

    @app.get("/", response_class=HTMLResponse)
    def home():
        return HTMLResponse(BAD_HTML, headers={"server": "Apache/2.4.29 (Ubuntu)", "x-powered-by": "PHP/7.2.1"})

    @app.get("/.env")
    def env():
        return PlainTextResponse("DB_HOST=db\nDB_PASSWORD=hunter2hunter2\nOPENAI_API_KEY=sk-live\n")

    @app.get("/.git/HEAD")
    def git():
        return PlainTextResponse("ref: refs/heads/main\n")

    @app.get("/main.js")
    def main_js():
        key = "sk-proj-" + "Zx81Kq2LmN4pQ7rS9tUvW3yA5bC6dE0fGhJ"
        return Response(f'const OPENAI = "{key}";\nfetch("/api/ask", {{method: "POST", body: JSON.stringify({{ question: q }})}})'
                        ".then(r => r.json()).then(data => show(data.answer));\n//# sourceMappingURL=main.js.map",
                        media_type="application/javascript")

    @app.get("/{rest:path}")
    def spa(rest: str):                    # SPA fallback: every unknown path returns the app's HTML
        return HTMLResponse(BAD_HTML)

    return app


def widget_site() -> FastAPI:
    app = FastAPI()

    @app.get("/", response_class=HTMLResponse)
    def home():
        return HTMLResponse("""<!doctype html><html lang="en"><head><title>Shop with Intercom chat</title></head><body>
<h1>Our shop</h1><p>Contact us at shop@shop.test</p><a href="/privacy">Privacy</a>
<script>window.intercomSettings = {app_id: "abc"};</script>
<script async src="https://widget.intercom.io/widget/abc"></script></body></html>""")

    return app
