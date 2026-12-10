"""Repo profiler: what is this project? No LLM, just the files.

Finds languages, frameworks, entrypoints, tests, CI, Dockerfile, lock files and, most
useful for this app, HTTP routes that look like a chat endpoint (so the user can test the
running bot afterwards). Also adds "setup" findings: no README, no tests, no CI...
"""
import json
import logging
import re
import tomllib
from collections import defaultdict
from pathlib import PurePosixPath

from agent_tester.repo.ingest import CODE_LANGUAGES, RepoTree
from agent_tester.repo.schemas import Finding, FindingSeverity, LanguageStat, RepoCategory, RepoProfile

log = logging.getLogger("agent_tester.repo.profiler")

PY_FRAMEWORKS = {
    "fastapi": "FastAPI", "flask": "Flask", "django": "Django", "streamlit": "Streamlit", "gradio": "Gradio",
    "langchain": "LangChain", "langgraph": "LangGraph", "llama-index": "LlamaIndex", "llama_index": "LlamaIndex",
    "openai": "OpenAI SDK", "anthropic": "Anthropic SDK", "groq": "Groq SDK", "google-generativeai": "Gemini SDK",
    "google-genai": "Gemini SDK", "transformers": "Hugging Face Transformers", "crewai": "CrewAI",
    "autogen": "AutoGen", "chainlit": "Chainlit", "rasa": "Rasa", "aiohttp": "aiohttp", "sanic": "Sanic",
}
JS_FRAMEWORKS = {
    "next": "Next.js", "react": "React", "vue": "Vue", "nuxt": "Nuxt", "svelte": "Svelte", "@sveltejs/kit": "SvelteKit",
    "express": "Express", "fastify": "Fastify", "koa": "Koa", "@nestjs/core": "NestJS", "hono": "Hono",
    "openai": "OpenAI SDK", "@anthropic-ai/sdk": "Anthropic SDK", "langchain": "LangChain.js",
    "@langchain/core": "LangChain.js", "ai": "Vercel AI SDK", "groq-sdk": "Groq SDK",
    "@google/generative-ai": "Gemini SDK", "@google/genai": "Gemini SDK", "botpress": "Botpress",
}
AI_MARKERS = {"OpenAI SDK", "Anthropic SDK", "Groq SDK", "Gemini SDK", "LangChain", "LangGraph", "LlamaIndex",
              "LangChain.js", "Vercel AI SDK", "Hugging Face Transformers", "CrewAI", "AutoGen", "Chainlit", "Rasa"}

ENTRYPOINT_NAMES = {"main.py", "app.py", "server.py", "manage.py", "wsgi.py", "asgi.py", "bot.py", "run.py",
                    "index.js", "server.js", "app.js", "main.js", "index.ts", "server.ts", "main.ts", "main.go"}
LOCK_FILES = {"requirements.txt", "poetry.lock", "uv.lock", "pipfile.lock", "package-lock.json", "yarn.lock",
              "pnpm-lock.yaml", "go.sum", "cargo.lock", "gemfile.lock", "composer.lock"}

# @app.post("/chat")  router.post('/api/chat'  app.route("/ask", methods=["POST"])  export async function POST (Next route)
ROUTE_RES = [
    re.compile(r"""@\w+\.(post|get|put|api_route|route|websocket)\(\s*["'](?P<path>/[^"']*)["']""", re.I),
    re.compile(r"""\b\w+\.(post|get|put|all|ws)\(\s*["'`](?P<path>/[^"'`]*)["'`]""", re.I),
    re.compile(r"""path\(\s*["'](?P<path>[^"']*)["']"""),                       # Django urls.py
]
CHATTY = re.compile(r"chat|message|ask|query|prompt|complet|convers|bot|answer|generate|reply|invoke|webhook", re.I)
NEXT_ROUTE = re.compile(r"export\s+(async\s+)?function\s+POST\b")


def _deps_python(tree: RepoTree) -> set[str]:
    names: set[str] = set()
    for f in tree.by_name("requirements.txt", "requirements-dev.txt", "pyproject.toml", "pipfile"):
        if f.text is None:
            continue
        if f.name.lower() == "pyproject.toml":
            try:
                data = tomllib.loads(f.text)
            except tomllib.TOMLDecodeError:
                log.debug("_deps_python: tomllib.TOMLDecodeError ignored", exc_info=True)
                continue
            reqs = list(data.get("project", {}).get("dependencies", []))
            reqs += list((data.get("tool", {}).get("poetry", {}).get("dependencies") or {}).keys())
        else:
            reqs = f.text.splitlines()
        for r in reqs:
            m = re.match(r"\s*([A-Za-z0-9_.\-]+)", r)
            if m and not r.strip().startswith(("#", "-")):
                names.add(m.group(1).lower().replace("_", "-"))
    # imports catch what isn't declared
    for f in tree.text_files():
        if f.language == "Python":
            for m in re.finditer(r"^\s*(?:from|import)\s+([A-Za-z_][\w]*)", f.text or "", re.M):
                names.add(m.group(1).lower().replace("_", "-"))
    return names


def _deps_js(tree: RepoTree) -> set[str]:
    names: set[str] = set()
    for f in tree.by_name("package.json"):
        if f.text is None or "node_modules" in f.path:
            continue
        try:
            data = json.loads(f.text)
        except json.JSONDecodeError:
            log.debug("_deps_js: json.JSONDecodeError ignored", exc_info=True)
            continue
        for k in ("dependencies", "devDependencies"):
            names.update((data.get(k) or {}).keys())
    return names


def find_routes(tree: RepoTree) -> list[str]:
    out: list[str] = []
    for f in tree.text_files():
        if not f.is_code or "test" in f.path.lower():
            continue
        if NEXT_ROUTE.search(f.text or "") and PurePosixPath(f.path).name.startswith("route."):
            parts = PurePosixPath(f.path).parts
            if "app" in parts:
                api = "/" + "/".join(p for p in parts[parts.index("app") + 1:-1] if not p.startswith("("))
                if CHATTY.search(api):
                    out.append(f"POST {api}  ({f.path})")
            continue
        for no, line in enumerate(f.lines, 1):
            for rx in ROUTE_RES:
                m = rx.search(line)
                if m and CHATTY.search(m.group("path")):
                    method = (m.group(1) if m.lastindex and m.group(1) else "route").upper()
                    if method in ("ROUTE", "API_ROUTE", "ALL"):
                        method = "POST?"
                    out.append(f"{method} {m.group('path') or '/'}  ({f.path}:{no})")
                    break
    return sorted(dict.fromkeys(out))[:15]


def profile_repo(tree: RepoTree) -> tuple[RepoProfile, list[Finding]]:
    langs: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for f in tree.files:
        if f.language in CODE_LANGUAGES:
            langs[f.language][0] += 1
            langs[f.language][1] += len(f.lines)
    lang_stats = sorted((LanguageStat(language=k, files=v[0], lines=v[1]) for k, v in langs.items()),
                        key=lambda x: -x.lines)

    py, js = _deps_python(tree), _deps_js(tree)
    frameworks = sorted({v for k, v in PY_FRAMEWORKS.items() if k in py} | {v for k, v in JS_FRAMEWORKS.items() if k in js})

    paths = [f.path for f in tree.files]
    low = [p.lower() for p in paths]
    test_files = [p for p in low if re.search(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+\.py$|_test\.(py|go)$|\.(test|spec)\.[jt]sx?$", p)]
    entry = [p for p in paths if PurePosixPath(p).name.lower() in ENTRYPOINT_NAMES and p.count("/") <= 3][:8]
    prof = RepoProfile(
        languages=lang_stats,
        frameworks=frameworks,
        entrypoints=entry,
        has_readme=any(re.match(r"(^|.*/)readme(\.\w+)?$", p) and p.count("/") <= 1 for p in low),
        has_license=any(re.match(r"^(license|licence|copying)(\.\w+)?$", p) for p in low),
        has_tests=bool(test_files),
        test_files=len(test_files),
        has_ci=any(p.startswith((".github/workflows/", ".gitlab-ci", ".circleci/")) or p == "azure-pipelines.yml" for p in low),
        has_dockerfile=any(PurePosixPath(p).name.startswith("dockerfile") or PurePosixPath(p).name in
                           ("docker-compose.yml", "compose.yml", "docker-compose.yaml") for p in low),
        lock_files=sorted(p for p in paths if PurePosixPath(p).name.lower() in LOCK_FILES)[:12],
        bot_endpoints=find_routes(tree),
    )
    prof.is_ai_app = bool(AI_MARKERS & set(frameworks))

    code_files = sum(s.files for s in lang_stats)
    findings: list[Finding] = []

    def add(rule, sev, title, why, fix, file=None):
        findings.append(Finding(category=RepoCategory.SETUP, rule=rule, severity=sev, title=title,
                                why=why, fix=fix, file=file))
    if code_files == 0:
        return prof, findings
    if not prof.has_readme:
        add("setup.no_readme", FindingSeverity.MEDIUM, "No README",
            "Nobody can tell what the project does or how to run it.",
            "Add README.md: what it does, how to install, how to run, environment variables.")
    if not prof.has_tests:
        add("setup.no_tests", FindingSeverity.HIGH if code_files >= 5 else FindingSeverity.MEDIUM, "No automated tests",
            "Without tests every change can silently break the bot.",
            "Add a tests/ folder (pytest / vitest / jest) and test the main reply path at least.")
    elif code_files >= 10 and prof.test_files * 10 < code_files:
        add("setup.few_tests", FindingSeverity.LOW, f"Few tests ({prof.test_files} test files for {code_files} code files)",
            "Most of the code is not covered by any test.", "Add tests for the most important modules.")
    if not prof.has_ci:
        add("setup.no_ci", FindingSeverity.LOW, "No CI pipeline",
            "Tests and checks only run if someone remembers to run them.",
            "Add a GitHub Actions workflow that installs the project and runs the tests on every push.")
    if not prof.has_license:
        add("setup.no_license", FindingSeverity.INFO, "No LICENSE file",
            "Others don't know if they may use the code.", "Add a LICENSE (MIT is common for student projects).")
    manifests = {f.name.lower() for f in tree.files}
    if py and not ({"requirements.txt", "pyproject.toml", "pipfile", "setup.py"} & manifests) and langs.get("Python"):
        add("setup.no_python_manifest", FindingSeverity.MEDIUM, "Python dependencies are not declared",
            "The project can't be installed reliably on another machine.",
            "Add requirements.txt or pyproject.toml with pinned versions.")
    if "package.json" in manifests and not ({"package-lock.json", "yarn.lock", "pnpm-lock.yaml"} & manifests):
        add("setup.no_js_lock", FindingSeverity.LOW, "No JavaScript lock file",
            "Each install may get different (possibly vulnerable) package versions.",
            "Commit package-lock.json (or yarn.lock / pnpm-lock.yaml).")
    env_example = any(n in manifests for n in (".env.example", ".env.sample", "env.example", ".env.template"))
    if prof.is_ai_app and not env_example:
        add("setup.no_env_example", FindingSeverity.LOW, "No .env.example",
            "Users don't know which API keys and settings the bot needs.",
            "Add .env.example listing every variable with a placeholder value.")
    return prof, findings
