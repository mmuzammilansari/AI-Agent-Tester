"""Security scanner: the checks with the highest signal for a student chatbot project.

1. Hardcoded secrets: provider key formats (OpenAI, Groq, Anthropic, Gemini, GitHub, AWS,
   NVIDIA, Stripe...), private keys, database URLs with passwords, and "password = '...'"
   style assignments that look random enough (Shannon entropy) to be real.
   The secret itself is NEVER put in the report: snippets are masked.
2. Python, by reading the syntax tree (ast), not by grepping: eval/exec on dynamic input,
   shell=True, os.system, SQL built with f-strings / % / +, pickle, yaml.load, verify=False,
   debug=True, user text inside the system prompt (prompt injection risk).
3. JavaScript / TypeScript, line patterns: eval, new Function, exec with template strings,
   innerHTML, SQL in template strings, TLS checks off, OpenAI key in the browser...
4. Config: committed .env files, secrets baked into a Dockerfile, containers that run as root.
"""
import ast
import math
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import PurePosixPath

from agent_tester.repo.ingest import RepoFile, RepoTree
from agent_tester.repo.schemas import Finding, FindingSeverity as S, RepoCategory

MAX_PER_RULE = 25
SEC = RepoCategory.SECURITY


def entropy(s: str) -> float:
    if not s:
        return 0.0
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


PLACEHOLDER = re.compile(
    r"your|xxx|example|changeme|change_me|placeholder|dummy|fake|sample|replace|insert|here|redacted|"
    r"<[^>]*>|\$\{|\{\{|process\.env|os\.environ|getenv|\*\*\*|\.\.\.|todo|secret_key_here|none|null|"
    r"undefined|password123|^test", re.I)


def is_placeholder(value: str) -> bool:
    return bool(PLACEHOLDER.search(value)) or len(set(value)) <= 3


def mask(secret: str) -> str:
    keep = 4 if len(secret) > 12 else 2
    return f"{secret[:keep]}…[{len(secret)} chars hidden]"


TEST_CODE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.\w+$|\.(test|spec)\.\w+$", re.I)


def is_test_code(path: str) -> bool:
    """Test code only (not docs/examples): made-up passwords and tokens are normal there."""
    return bool(TEST_CODE.search(path))


def is_test_path(path: str) -> bool:
    p = path.lower()
    return bool(re.search(r"(^|/)(tests?|__tests__|spec|fixtures?|examples?|docs?)/|test_|_test\.|\.test\.|\.spec\.", p))


# (rule, label, regex, severity, min_entropy)
SECRET_PATTERNS: list[tuple[str, str, re.Pattern, S, float]] = [
    ("secret.private_key", "Private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY"), S.CRITICAL, 0),
    ("secret.aws_key", "AWS access key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"), S.CRITICAL, 3.0),
    ("secret.github_token", "GitHub token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})\b"), S.CRITICAL, 3.5),
    ("secret.anthropic_key", "Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"), S.CRITICAL, 3.5),
    ("secret.openai_key", "OpenAI API key", re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{20,}"), S.CRITICAL, 3.5),
    ("secret.groq_key", "Groq API key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}"), S.CRITICAL, 3.5),
    ("secret.nvidia_key", "NVIDIA API key", re.compile(r"\bnvapi-[A-Za-z0-9_\-]{20,}"), S.CRITICAL, 3.5),
    ("secret.google_key", "Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), S.HIGH, 3.5),
    ("secret.huggingface", "Hugging Face token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"), S.HIGH, 3.5),
    ("secret.stripe", "Stripe live key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{20,}"), S.CRITICAL, 3.5),
    ("secret.slack", "Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"), S.HIGH, 3.0),
    ("secret.telegram", "Telegram bot token", re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_\-]{33}\b"), S.HIGH, 3.5),
    ("secret.db_url", "Database URL with a password",
     re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^:\s/'\"]+:(?P<pw>[^@\s'\"]+)@"), S.HIGH, 0),
]
GENERIC_SECRET = re.compile(
    r"""(?i)\b([\w-]*(?:api[_-]?key|secret|token|passw(?:or)?d|pwd|private[_-]?key|access[_-]?key|client[_-]?secret)[\w-]*)"""
    r"""["']?\s*[:=]\s*["'](?P<val>[^"'\s]{8,200})["']""")
WEAK_DB_PASSWORDS = {"password", "pass", "postgres", "root", "admin", "secret", "changeme", "example", "user"}
ENV_FILE = re.compile(r"^\.env(\.(local|dev|development|prod|production|staging))?$", re.I)


def _f(rule, sev, title, f: RepoFile, line_no: int | None, snippet: str | None, why: str, fix: str) -> Finding:
    if snippet is not None:
        snippet = snippet.strip()[:240]
    return Finding(category=SEC, rule=rule, severity=sev, title=title, file=f.path, line=line_no,
                   snippet=snippet, why=why, fix=fix)


SECRET_FIX = ("Remove it from the code, revoke/rotate the key at the provider NOW (it is in git history), "
              "and load it from an environment variable (.env that is git-ignored).")


def scan_secrets(f: RepoFile) -> list[Finding]:
    out: list[Finding] = []
    text = f.text or ""
    firebase_cfg = "authdomain" in text.lower() or "firebase" in f.path.lower()
    example = bool(re.search(r"example|sample|template", f.name, re.I))
    for no, raw in enumerate(f.lines, 1):
        line = raw[:2000]
        hit_on_line = False
        for rule, label, rx, sev, min_ent in SECRET_PATTERNS:
            m = rx.search(line)
            if not m:
                continue
            value = m.group("pw") if "pw" in rx.groupindex else m.group(0)
            if rule == "secret.db_url":
                if value.lower() in WEAK_DB_PASSWORDS or is_placeholder(value) or "localhost" in line or "@db" in line:
                    continue
            elif min_ent and (entropy(value) < min_ent or is_placeholder(value)):
                continue
            sev_here = sev
            why = f"A real-looking {label} is written in the code. Anyone who can see the repo can use it."
            if rule == "secret.google_key" and firebase_cfg:
                sev_here, why = S.LOW, ("Firebase web API keys are public by design, but restrict the key "
                                        "(HTTP referrers, APIs) in Google Cloud so it can't be abused.")
            if example and sev_here in (S.CRITICAL, S.HIGH):
                sev_here = S.HIGH
            snippet = line.replace(value, mask(value)) if rule != "secret.private_key" else "-----BEGIN … PRIVATE KEY----- [hidden]"
            out.append(_f(rule, sev_here, f"Hardcoded {label}", f, no, snippet, why, SECRET_FIX))
            hit_on_line = True
            break
        if hit_on_line:
            continue
        m = GENERIC_SECRET.search(line)
        if m:
            val, name = m.group("val"), m.group(1)
            # Guesses by variable name ("token = '...'") are skipped in test code, where fake
            # credentials are the norm. Real key formats above are still reported there.
            if (not is_placeholder(val) and entropy(val) >= 3.2 and not val.startswith(("http", "/", "."))
                    and not re.fullmatch(r"[A-Z_]+", val) and "(" not in val and not is_test_code(f.path)):
                sev = S.MEDIUM if is_test_path(f.path) or example else S.HIGH
                out.append(_f("secret.generic", sev, f"Possible hardcoded secret in '{name[:40]}'", f, no,
                              line.replace(val, mask(val)), "Looks like a real password/key written in the code.",
                              SECRET_FIX))
    return out


# ---------------------------------------------------------------- Python (ast)
def _call_name(node: ast.Call) -> str:
    """'subprocess.run', 'eval', 'cursor.execute', 'app.run' ..."""
    parts = []
    n = node.func
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
    return ".".join(reversed(parts))


def _kw(node: ast.Call, name: str):
    return next((k.value for k in node.keywords if k.arg == name), None)


def _is_true(v) -> bool:
    return isinstance(v, ast.Constant) and v.value is True


def _is_false(v) -> bool:
    return isinstance(v, ast.Constant) and v.value is False


def _dynamic_str(node) -> bool:
    """f-string, "..." % x, "..." + x, "...".format(x): text built from variables."""
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mod, ast.Add)):
        return not (isinstance(node.left, ast.Constant) and isinstance(node.right, ast.Constant))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return True
    return False


CONSTANT_NAME = re.compile(r"^_?[A-Z][A-Z0-9_]*$")
# Instance attributes that hold the developer's own prompt text, not user input.
PROMPT_ATTR = re.compile(r"(system|prompt|rule|instruction|persona|policy)", re.I)


def _dynamic_parts(node) -> list:
    """The non-constant pieces of an f-string / + / % expression."""
    if isinstance(node, ast.JoinedStr):
        return [v.value for v in node.values if isinstance(v, ast.FormattedValue)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        return _dynamic_parts(node.left) + _dynamic_parts(node.right)
    if isinstance(node, ast.Constant):
        return []
    return [node]


def _is_constant_ref(node, prompt_attrs: bool = False) -> bool:
    """MODULE_CONSTANT, or (for prompts) self.system_prompt-style attributes."""
    if isinstance(node, ast.Name):
        return bool(CONSTANT_NAME.match(node.id))
    if isinstance(node, ast.Attribute):
        if CONSTANT_NAME.match(node.attr):
            return True
        return prompt_attrs and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls") \
            and bool(PROMPT_ATTR.search(node.attr))
    return False


def _built_from_constants(node, prompt_attrs: bool = False) -> bool:
    """True when every variable piece is a constant written by the developer, so no user text
    can get in (e.g. f"SELECT {RUN_COLUMNS} FROM runs WHERE id = ?")."""
    if isinstance(node, ast.Call):            # "...".format(...) is judged by its arguments
        return False
    parts = _dynamic_parts(node)
    return bool(parts) and all(_is_constant_ref(p, prompt_attrs) for p in parts)


SQL_WORDS = re.compile(r"\b(select|insert|update|delete|drop|create|alter|where|from)\b", re.I)


def _str_parts(node) -> str:
    return " ".join(n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str))


def scan_python(f: RepoFile) -> list[Finding]:
    try:
        tree = ast.parse(f.text or "", filename=f.path)
    except (SyntaxError, ValueError):
        return []
    lines = f.lines
    out: list[Finding] = []

    def add(rule, sev, title, node, why, fix):
        no = getattr(node, "lineno", None)
        out.append(_f(rule, sev, title, f, no, lines[no - 1] if no and no <= len(lines) else None, why, fix))

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node)
            short = name.rsplit(".", 1)[-1]
            arg0 = node.args[0] if node.args else None
            if name in ("eval", "exec") and arg0 is not None and not isinstance(arg0, ast.Constant):
                add("py.eval", S.HIGH, f"{name}() on dynamic input", node,
                    f"{name}() runs any Python code it is given. If that text can come from a user or an LLM, they can run commands on your server.",
                    "Remove it. Use json.loads / ast.literal_eval for data, or a lookup table of allowed actions.")
            elif name.startswith("subprocess.") and _is_true(_kw(node, "shell")):
                dyn = arg0 is not None and not isinstance(arg0, ast.Constant)
                add("py.shell_true", S.HIGH if dyn else S.LOW, "subprocess with shell=True", node,
                    "With shell=True the command goes through the shell; any variable text in it can inject extra commands.",
                    "Pass a list of arguments and drop shell=True: subprocess.run(['cmd', arg]).")
            elif name in ("os.system", "os.popen") and arg0 is not None and not isinstance(arg0, ast.Constant):
                add("py.os_system", S.HIGH, f"{name}() with a built command", node,
                    "The command is run by the shell; variable text in it can inject commands.",
                    "Use subprocess.run([...]) with a list of arguments.")
            elif name in ("pickle.loads", "pickle.load", "marshal.loads", "dill.loads", "dill.load", "joblib.load"):
                add("py.deserialize", S.MEDIUM, f"Unsafe deserialization ({name})", node,
                    "Loading a pickle runs code inside it. A tampered file or request gives code execution.",
                    "Only load files you created yourself; for data use JSON.")
            elif name == "yaml.load":
                loader = _kw(node, "Loader")
                safe = loader is not None and "Safe" in ast.unparse(loader)
                if not safe and len(node.args) < 2:
                    add("py.yaml_load", S.MEDIUM, "yaml.load without SafeLoader", node,
                        "yaml.load can build arbitrary Python objects from the file.", "Use yaml.safe_load().")
            elif short in ("execute", "executemany", "executescript", "raw", "text", "read_sql", "read_sql_query") \
                    and arg0 is not None and _dynamic_str(arg0) and not _built_from_constants(arg0) \
                    and SQL_WORDS.search(_str_parts(arg0)):
                add("py.sql_injection", S.HIGH, "SQL built from variables (SQL injection)", node,
                    "The query text is glued together from variables; a user can change what the query does.",
                    "Use placeholders: cursor.execute('SELECT ... WHERE id = ?', (user_id,)).")
            elif (name.split(".")[0] in ("requests", "httpx", "session", "client") or short in ("get", "post", "request")) \
                    and _is_false(_kw(node, "verify")):
                add("py.tls_off", S.MEDIUM, "TLS certificate check turned off (verify=False)", node,
                    "Anyone on the network can read or change the traffic, including API keys.",
                    "Remove verify=False; fix the certificate or pass the CA bundle path.")
            elif short == "run" and _is_true(_kw(node, "debug")):
                add("py.debug_on", S.MEDIUM, "App started with debug=True", node,
                    "The debug page shows code and can run commands if it is reachable from outside.",
                    "Read debug from an environment variable and keep it off in production.")
            elif name in ("hashlib.md5", "hashlib.sha1"):
                ctx = (_str_parts(node) + " " + (lines[node.lineno - 1] if node.lineno <= len(lines) else "")).lower()
                if "pass" in ctx:
                    add("py.weak_hash", S.HIGH, f"Passwords hashed with {short}", node,
                        f"{short} is fast and broken; leaked password hashes can be cracked quickly.",
                        "Use bcrypt, argon2 or hashlib.scrypt with a salt.")
            elif short == "decode" and "jwt" in name:
                opts = _kw(node, "options")
                if (_is_false(_kw(node, "verify")) or (opts is not None and "verify_signature" in ast.unparse(opts)
                                                         and "False" in ast.unparse(opts))):
                    add("py.jwt_no_verify", S.HIGH, "JWT decoded without checking the signature", node,
                        "Anyone can forge a token and log in as any user.", "Always verify the signature and algorithm.")
            elif short == "add_middleware" or short == "CORS" or name.endswith("CORSMiddleware"):
                origins = _kw(node, "allow_origins") or _kw(node, "origins")
                if origins is not None and "'*'" in ast.unparse(origins):
                    creds = _is_true(_kw(node, "allow_credentials")) or _is_true(_kw(node, "supports_credentials"))
                    add("py.cors_any", S.MEDIUM if creds else S.LOW, "CORS allows every website (*)", node,
                        "Any website can call this API from a visitor's browser.",
                        "List the real frontend origin(s) instead of '*'.")
            elif short in ("SystemMessage", "SystemMessagePromptTemplate") and node.args and _dynamic_str(node.args[0]) \
                    and not _built_from_constants(node.args[0], prompt_attrs=True):
                add("ai.system_prompt_injection", S.MEDIUM, "Variable text inside the system prompt", node,
                    "If that text comes from the user, they can rewrite the bot's rules (prompt injection).",
                    "Keep the system prompt fixed; send user text only in a user message, quoted.")
        elif isinstance(node, ast.Dict):
            keys = [k.value if isinstance(k, ast.Constant) else None for k in node.keys]
            if "role" in keys and "content" in keys:
                role = node.values[keys.index("role")]
                content = node.values[keys.index("content")]
                if isinstance(role, ast.Constant) and role.value in ("system", "developer") and _dynamic_str(content) \
                        and not _built_from_constants(content, prompt_attrs=True):
                    add("ai.system_prompt_injection", S.MEDIUM, "Variable text inside the system prompt", node,
                        "If that text comes from the user, they can rewrite the bot's rules (prompt injection).",
                        "Keep the system prompt fixed; send user text only in a user message, quoted.")
        elif isinstance(node, ast.Assign) and f.name == "settings.py":
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "DEBUG" and _is_true(node.value):
                    add("py.debug_on", S.MEDIUM, "Django DEBUG = True", node,
                        "Error pages show settings and code to anyone.", "DEBUG = os.environ.get('DEBUG') == '1'")
                if isinstance(t, ast.Name) and t.id == "ALLOWED_HOSTS" and "'*'" in ast.unparse(node.value):
                    add("py.allowed_hosts_any", S.LOW, "ALLOWED_HOSTS = ['*']", node,
                        "Host header attacks become possible.", "List your real domain(s).")
    return out


# ---------------------------------------------------------------- JS / TS (patterns)
JS_RULES: list[tuple[str, S, str, re.Pattern, str, str]] = [
    ("js.eval", S.HIGH, "eval() call", re.compile(r"(?<![\w.$])eval\s*\((?!\s*['\"`][^'\"`]*['\"`]\s*\))"),
     "eval runs any code it is given; text from a user or an LLM becomes code on your server or page.",
     "Remove eval. Use JSON.parse for data."),
    ("js.new_function", S.MEDIUM, "new Function() builds code from text", re.compile(r"\bnew\s+Function\s*\("),
     "Same risk as eval.", "Avoid building code from strings."),
    ("js.exec_injection", S.HIGH, "Shell command built from variables",
     re.compile(r"\b(exec|execSync|spawn)\s*\(\s*(`[^`]*\$\{|['\"][^'\"]*['\"]\s*\+)"),
     "Variable text inside a shell command can inject extra commands.", "Use execFile/spawn with an argument array."),
    ("js.sql_injection", S.HIGH, "SQL built from variables (SQL injection)",
     # Real statement shapes only ("SELECT .. FROM", "INSERT INTO", "UPDATE x SET", "DELETE FROM"),
     # so UI text such as `Delete your ${name} key?` is not taken for SQL.
     re.compile(r"(?i)(`[^`]*\b(select\b[^`]*\bfrom|insert\s+into|update\s+\w+\s+set|delete\s+from)\b[^`]*\$\{|"
                r"['\"]\s*(select\b[^'\"]*\bfrom|insert\s+into|update\s+\w+\s+set|delete\s+from)\b[^'\"]*['\"]\s*\+\s*\w)"),
     "The query is glued together from variables; a user can change what it does.",
     "Use parameterized queries ($1 / ? placeholders) or the ORM's query builder."),
    ("js.inner_html", S.MEDIUM, "innerHTML set from code (XSS risk)", re.compile(r"\.(innerHTML|outerHTML)\s*[+]?=\s*(?!['\"`]\s*['\"`]?;?\s*$)"),
     "If the text includes user or LLM output, scripts can be injected into the page.",
     "Use textContent, or sanitize with DOMPurify first."),
    ("js.dangerous_html", S.MEDIUM, "dangerouslySetInnerHTML (XSS risk)", re.compile(r"dangerouslySetInnerHTML"),
     "Bot replies or user text rendered as HTML can run scripts in the visitor's browser.",
     "Render as text, or sanitize with DOMPurify / a markdown renderer that escapes HTML."),
    ("js.tls_off", S.MEDIUM, "TLS certificate check turned off",
     re.compile(r"rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED\s*=?\s*['\"]?0"),
     "Anyone on the network can read or change the traffic.", "Remove it and fix the certificate."),
    ("js.jwt_none", S.HIGH, "JWT 'none' algorithm allowed", re.compile(r"algorithms?\s*:\s*\[?\s*['\"]none['\"]", re.I),
     "Tokens without a signature are accepted: anyone can log in as anyone.", "Allow only HS256/RS256."),
    ("ai.browser_key", S.HIGH, "LLM SDK used directly in the browser", re.compile(r"dangerouslyAllowBrowser\s*:\s*true"),
     "The API key ships to every visitor's browser and can be copied.", "Call the LLM from a server route; keep the key on the server."),
    ("js.public_secret_env", S.MEDIUM, "Secret exposed through a public env variable",
     re.compile(r"\b(NEXT_PUBLIC|VITE|REACT_APP|EXPO_PUBLIC)_(?!FIREBASE|SUPABASE_ANON|.*PUBLISHABLE|.*SITE_KEY|.*MAPS)\w*(SECRET|PRIVATE|PASSWORD|API_KEY|TOKEN)\w*"),
     "Variables with this prefix are copied into the JavaScript every visitor downloads.",
     "Keep secrets in server-only variables and call the API from a server route."),
    ("js.cors_any", S.LOW, "CORS allows every website (*)", re.compile(r"origin\s*:\s*['\"]\*['\"]|Access-Control-Allow-Origin['\"]?\s*,\s*['\"]\*"),
     "Any website can call this API from a visitor's browser.", "List the real frontend origin(s)."),
    ("ai.system_prompt_injection", S.MEDIUM, "Variable text inside the system prompt",
     re.compile(r"role\s*:\s*['\"](system|developer)['\"]\s*,\s*content\s*:\s*`[^`]*\$\{"),
     "If that text comes from the user, they can rewrite the bot's rules (prompt injection).",
     "Keep the system prompt fixed; send user text only in a user message."),
]


def scan_js(f: RepoFile) -> list[Finding]:
    out: list[Finding] = []
    for no, raw in enumerate(f.lines, 1):
        line = raw[:2000]
        s = line.strip()
        if s.startswith(("//", "*", "/*")):
            continue
        for rule, sev, title, rx, why, fix in JS_RULES:
            if rx.search(line):
                out.append(_f(rule, sev, title, f, no, line, why, fix))
                break
    return out


# ---------------------------------------------------------------- config files
# Front-end build variables that are public by design (shipped to every browser anyway).
PUBLIC_BUILD_VAR = re.compile(r"^(NEXT_PUBLIC|VITE|REACT_APP|EXPO_PUBLIC|PUBLIC|NUXT_PUBLIC|GATSBY)_", re.I)
# An entrypoint that starts as root only to fix volume permissions, then drops to a normal user.
PRIV_DROP = re.compile(r"\b(setpriv\s+--reuid|gosu|su-exec|runuser\s+-u|chroot\s+--userspec)\b")


def scan_config(f: RepoFile, drops_privileges: bool = False) -> list[Finding]:
    out: list[Finding] = []
    name = f.name
    if ENV_FILE.match(name):
        has_values = any(re.match(r"\s*[A-Za-z_][\w]*\s*=\s*\S", l) and not l.strip().startswith("#") for l in f.lines)
        if has_values:
            out.append(_f("config.env_committed", S.HIGH, f"{name} file is committed", f, None, None,
                          "Environment files usually hold real keys and passwords; it is now in git history.",
                          "Delete it from git (git rm --cached), add .env to .gitignore, rotate the keys, commit a .env.example instead."))
    if name.lower().startswith("dockerfile"):
        lines = f.lines
        has_user = any(re.match(r"\s*USER\s+(?!root\b)\S", l, re.I) for l in lines)
        makes_user = any(re.search(r"\b(useradd|adduser)\b", l) for l in lines)
        if not has_user and not (makes_user and drops_privileges):
            out.append(_f("docker.root_user", S.LOW, "Container runs as root", f, None, None,
                          "If the app is hacked, the attacker is root inside the container.",
                          "Add a non-root user: RUN useradd -m app && USER app"))
        for no, l in enumerate(lines, 1):
            m = re.match(r"\s*(ENV|ARG)\s+(\w*(SECRET|PASSWORD|TOKEN|API_KEY|PRIVATE)\w*)[ =]\s*(\S+)", l, re.I)
            if m and not is_placeholder(m.group(4)) and len(m.group(4)) >= 6 and not PUBLIC_BUILD_VAR.match(m.group(2)):
                out.append(_f("docker.secret_in_image", S.HIGH, f"Secret baked into the image ({m.group(2)})", f, no,
                              l.replace(m.group(4), mask(m.group(4))),
                              "Anyone who pulls the image can read it with docker history.",
                              "Pass secrets at run time (environment variables or Docker secrets), never in the Dockerfile."))
    if f.path.lower().endswith(".json") and '"private_key"' in (f.text or "") and '"service_account"' in (f.text or ""):
        out.append(_f("secret.service_account", S.CRITICAL, "Google / Firebase service-account key committed", f, None, None,
                      "This file gives full admin access to the Firebase / Google Cloud project.",
                      "Delete the key in Google Cloud > IAM > Service accounts, remove the file from git, keep it outside the repo."))
    return out


def _dedupe(findings: Iterable[Finding]) -> list[Finding]:
    seen, out, per_rule = set(), [], Counter()
    for x in findings:
        key = (x.file, x.line, x.rule.split(".")[0] if x.rule.startswith("secret") else x.rule)
        if key in seen:
            continue
        seen.add(key)
        per_rule[x.rule] += 1
        if per_rule[x.rule] <= MAX_PER_RULE:
            out.append(x)
    return out


def _dirs_dropping_privileges(tree: RepoTree) -> set[str]:
    """Folders with an entrypoint script that switches to a non-root user (setpriv, gosu ...)."""
    return {str(PurePosixPath(f.path).parent) for f in tree.files
            if f.text and f.language in ("Shell", None) and PRIV_DROP.search(f.text)}


def scan_security(tree: RepoTree) -> list[Finding]:
    out: list[Finding] = []
    drop_dirs = _dirs_dropping_privileges(tree)
    for f in tree.files:
        if f.text is None:
            continue
        out += scan_config(f, drops_privileges=str(PurePosixPath(f.path).parent) in drop_dirs)
        if PurePosixPath(f.path).name.lower() in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml", "uv.lock", "poetry.lock"):
            continue
        out += scan_secrets(f)
        if f.language == "Python":
            out += scan_python(f)
        elif f.language in ("JavaScript", "TypeScript", "Vue", "Svelte"):
            out += scan_js(f)
    # test files: same rules, one step lower (still worth a look, rarely exploitable)
    for x in out:
        if x.file and is_test_path(x.file) and not x.rule.startswith("secret") and x.severity in (S.HIGH, S.MEDIUM):
            x.severity = S.MEDIUM if x.severity == S.HIGH else S.LOW
    return _dedupe(out)
