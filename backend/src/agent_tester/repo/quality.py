"""Code quality checks: things a reviewer would comment on, found without an LLM.

* Python complexity with radon (cyclomatic complexity per function; >10 is hard to test,
  >20 is hard to understand), long functions, bare `except:`, swallowed errors.
* Possibly dead code: top-level Python functions/classes that are never mentioned anywhere
  else in the repo (a hint, not proof: frameworks can call things by name).
* Very long files, leftover TODO/FIXME/HACK markers, debug prints, TypeScript `any`.
"""
import ast
import logging
import re
from collections import Counter

from agent_tester.repo.ingest import RepoFile, RepoTree
from agent_tester.repo.schemas import Finding, FindingSeverity as S, RepoCategory
from agent_tester.repo.security import is_test_path

log = logging.getLogger("agent_tester.repo.quality")

Q = RepoCategory.QUALITY
LONG_FILE = 800
LONG_FUNCTION = 80
TODO = re.compile(r"(#|//|/\*|\*|<!--)\s*(TODO|FIXME|HACK|XXX)\b", re.I)
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _snippet(f: RepoFile, line: int | None) -> str | None:
    lines = f.lines
    return lines[line - 1].strip()[:240] if line and 0 < line <= len(lines) else None


def _complexity(f: RepoFile) -> list[Finding]:
    try:
        from radon.complexity import cc_visit
        blocks = cc_visit(f.text or "")
    except Exception:                      # radon can't parse it (syntax error, py2): skip
        return []
    out = []
    for b in blocks:
        cc = b.complexity
        if cc <= 10:
            continue
        kind = "method" if getattr(b, "classname", None) else "function"
        name = f"{b.classname}.{b.name}" if getattr(b, "classname", None) else b.name
        out.append(Finding(
            category=Q, rule="quality.complexity", severity=S.MEDIUM if cc > 20 else S.LOW,
            title=f"Complex {kind} {name} (complexity {cc})", file=f.path, line=b.lineno,
            snippet=_snippet(f, b.lineno),
            why="Many branches make the code hard to test and easy to break.",
            fix="Split it into smaller functions; use early returns or a lookup table instead of long if/elif chains."))
    return out


def _python_checks(f: RepoFile) -> list[Finding]:
    try:
        tree = ast.parse(f.text or "")
    except (SyntaxError, ValueError):
        return [Finding(category=Q, rule="quality.syntax_error", severity=S.MEDIUM,
                        title="Python file does not parse", file=f.path,
                        why="This file can't even be imported.", fix="Fix the syntax error (or delete the file).")]
    out: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno:
            n = node.end_lineno - node.lineno + 1
            if n > LONG_FUNCTION:
                out.append(Finding(category=Q, rule="quality.long_function", severity=S.LOW,
                                   title=f"Long function {node.name} ({n} lines)", file=f.path, line=node.lineno,
                                   snippet=_snippet(f, node.lineno),
                                   why="Long functions do many things at once and are hard to review.",
                                   fix="Split it into smaller, named steps."))
        elif isinstance(node, ast.ExceptHandler):
            body_is_pass = len(node.body) == 1 and isinstance(node.body[0], (ast.Pass, ast.Continue))
            if node.type is None:
                out.append(Finding(category=Q, rule="quality.bare_except", severity=S.MEDIUM if body_is_pass else S.LOW,
                                   title="Bare except:" + (" pass" if body_is_pass else ""), file=f.path,
                                   line=node.lineno, snippet=_snippet(f, node.lineno),
                                   why="Catches everything (even Ctrl+C and typos) and hides real bugs.",
                                   fix="Catch the specific exception, and log it."))
            elif body_is_pass:
                out.append(Finding(category=Q, rule="quality.swallowed_error", severity=S.LOW,
                                   title="Error silently ignored (except ...: pass)", file=f.path, line=node.lineno,
                                   snippet=_snippet(f, node.lineno),
                                   why="When this fails nobody will know why.", fix="At least log the exception."))
    return out


def _dead_code(tree: RepoTree) -> list[Finding]:
    py = [f for f in tree.text_files() if f.language == "Python"]
    if not py:
        return []
    words = Counter()
    for f in tree.text_files():
        if f.is_code or f.language in ("YAML", "TOML", "JSON", "HTML"):
            words.update(WORD.findall(f.text or ""))
    out = []
    for f in py:
        if is_test_path(f.path) or f.name in ("__init__.py", "conftest.py", "setup.py", "manage.py"):
            continue
        try:
            mod = ast.parse(f.text or "")
        except (SyntaxError, ValueError):
            log.debug("_dead_code: (SyntaxError, ValueError) ignored", exc_info=True)
            continue
        for node in mod.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if node.decorator_list or node.name.startswith("__") or node.name in ("main", "handler", "app", "lambda_handler"):
                continue
            if words[node.name] <= 1:                     # only its own definition
                out.append(Finding(category=Q, rule="quality.dead_code", severity=S.INFO,
                                   title=f"'{node.name}' is never used", file=f.path, line=node.lineno,
                                   snippet=_snippet(f, node.lineno),
                                   why="Unused code still has to be read and maintained.",
                                   fix="Delete it if it is really unused (a framework may call it by name: check first)."))
    return out[:15]


def scan_quality(tree: RepoTree) -> list[Finding]:
    out: list[Finding] = []
    todos: list[tuple[str, int]] = []
    prints: list[tuple[str, int]] = []
    any_count = 0
    for f in tree.text_files():
        if not f.is_code:
            continue
        lines = f.lines
        test = is_test_path(f.path)
        if len(lines) > LONG_FILE and not test:
            out.append(Finding(category=Q, rule="quality.long_file", severity=S.LOW,
                               title=f"Very long file ({len(lines)} lines)", file=f.path,
                               why="Big files mix many responsibilities and are hard to navigate.",
                               fix="Split it into modules by feature."))
        for no, line in enumerate(lines, 1):
            if TODO.search(line):
                todos.append((f.path, no))
            if not test:
                s = line.strip()
                if (f.language == "Python" and re.match(r"print\(", s)) or \
                        (f.language in ("JavaScript", "TypeScript") and re.match(r"console\.(log|debug)\(", s)):
                    prints.append((f.path, no))
                if f.language == "TypeScript" and re.search(r":\s*any\b|as\s+any\b|<any>", line):
                    any_count += 1
        if f.language == "Python":
            out += _complexity(f)
            out += _python_checks(f)
    if todos:
        p, n = todos[0]
        out.append(Finding(category=Q, rule="quality.todo", severity=S.LOW if len(todos) < 20 else S.MEDIUM,
                           title=f"{len(todos)} TODO/FIXME/HACK markers left in the code", file=p, line=n,
                           why="Unfinished work that someone meant to come back to.",
                           fix="Finish them or turn them into issues. Other places: "
                               + ", ".join(f"{a}:{b}" for a, b in todos[1:6]) + (" …" if len(todos) > 6 else "")))
    if len(prints) >= 10:
        p, n = prints[0]
        out.append(Finding(category=Q, rule="quality.debug_prints", severity=S.LOW,
                           title=f"{len(prints)} debug print / console.log calls", file=p, line=n,
                           why="Prints clutter logs and can leak user messages or keys into them.",
                           fix="Use a logger with levels (logging / pino) and remove leftover prints."))
    if any_count >= 15:
        out.append(Finding(category=Q, rule="quality.ts_any", severity=S.LOW,
                           title=f"TypeScript 'any' used {any_count} times",
                           why="'any' turns off type checking, so the compiler can't catch mistakes.",
                           fix="Replace 'any' with real types or 'unknown'."))
    out += _dead_code(tree)
    # keep the report readable: at most 15 complexity findings, worst first
    cx = sorted((x for x in out if x.rule == "quality.complexity"), key=lambda x: x.severity != S.MEDIUM)[:15]
    return [x for x in out if x.rule != "quality.complexity"] + cx
