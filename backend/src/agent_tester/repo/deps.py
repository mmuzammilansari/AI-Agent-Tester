"""Dependency auditor: which exact package versions does the repo use, and do any of
them have known vulnerabilities?

Versions come from lock files (uv.lock, poetry.lock, Pipfile.lock, package-lock.json,
yarn.lock, go.sum) or pinned requirements.txt lines. They are checked in one batch
against osv.dev, Google's free open vulnerability database that pip-audit and
npm audit data also flow into. No package is installed and no code from the repo runs.
"""
import asyncio
import json
import re
import tomllib
from dataclasses import dataclass

import httpx

from agent_tester.config import Settings
from agent_tester.repo.ingest import RepoFile, RepoTree
from agent_tester.repo.schemas import Finding, FindingSeverity as S, RepoCategory

D = RepoCategory.DEPENDENCIES
MAX_PACKAGES = 1500
MAX_DETAILS = 40
SEVERITY_MAP = {"CRITICAL": S.CRITICAL, "HIGH": S.HIGH, "MODERATE": S.MEDIUM, "MEDIUM": S.MEDIUM, "LOW": S.LOW}
RANK = [S.INFO, S.LOW, S.MEDIUM, S.HIGH, S.CRITICAL]


@dataclass(frozen=True)
class Package:
    ecosystem: str          # PyPI, npm, Go
    name: str
    version: str
    file: str


def _requirements(f: RepoFile) -> tuple[list[Package], list[str]]:
    pkgs, loose = [], []
    for line in f.lines:
        s = line.split("#", 1)[0].strip()
        if not s or s.startswith(("-", "git+", "http")):
            continue
        m = re.match(r"([A-Za-z0-9_.\-]+)(\[[^\]]*\])?\s*==\s*([A-Za-z0-9_.\-+!]+)", s)
        if m:
            pkgs.append(Package("PyPI", m.group(1).lower(), m.group(3), f.path))
        elif re.match(r"[A-Za-z0-9_.\-]+", s):
            loose.append(re.match(r"[A-Za-z0-9_.\-]+", s).group(0))
    return pkgs, loose


def _toml_lock(f: RepoFile) -> list[Package]:
    try:
        data = tomllib.loads(f.text or "")
    except tomllib.TOMLDecodeError:
        return []
    out = []
    for p in data.get("package", []):
        src = p.get("source", {})
        if isinstance(src, dict) and (src.get("editable") or src.get("virtual")):
            continue                                       # the project itself
        if p.get("name") and p.get("version"):
            out.append(Package("PyPI", p["name"].lower(), str(p["version"]), f.path))
    return out


def _pipfile_lock(f: RepoFile) -> list[Package]:
    try:
        data = json.loads(f.text or "")
    except json.JSONDecodeError:
        return []
    out = []
    for section in ("default", "develop"):
        for name, info in (data.get(section) or {}).items():
            v = (info or {}).get("version", "")
            if v.startswith("=="):
                out.append(Package("PyPI", name.lower(), v[2:], f.path))
    return out


def _package_lock(f: RepoFile) -> list[Package]:
    try:
        data = json.loads(f.text or "")
    except json.JSONDecodeError:
        return []
    out = []
    for path, info in (data.get("packages") or {}).items():
        if not path or not isinstance(info, dict) or info.get("link"):
            continue
        name = info.get("name") or path.rsplit("node_modules/", 1)[-1]
        if info.get("version"):
            out.append(Package("npm", name, info["version"], f.path))
    if not out:                                            # lockfile v1
        def walk(deps: dict):
            for name, info in (deps or {}).items():
                if isinstance(info, dict) and info.get("version"):
                    out.append(Package("npm", name, info["version"], f.path))
                    walk(info.get("dependencies"))
        walk(data.get("dependencies"))
    return out


def _yarn_lock(f: RepoFile) -> list[Package]:
    out, names = [], []
    for line in f.lines:
        if line and not line.startswith((" ", "#")) and line.rstrip().endswith(":"):
            first = line.strip().rstrip(":").split(",")[0].strip().strip('"')
            names = [first.rsplit("@", 1)[0] if not first.startswith("@") else "@" + first[1:].rsplit("@", 1)[0]]
        m = re.match(r'\s+version:?\s+"?([^"\s]+)"?', line)
        if m and names:
            out.append(Package("npm", names[0], m.group(1), f.path))
            names = []
    return out


def _go_sum(f: RepoFile) -> list[Package]:
    out = []
    for line in f.lines:
        parts = line.split()
        if len(parts) >= 2 and not parts[1].endswith("/go.mod"):
            out.append(Package("Go", parts[0], parts[1].split("/")[0], f.path))
    return out


def collect_packages(tree: RepoTree) -> tuple[list[Package], list[Finding]]:
    pkgs: list[Package] = []
    findings: list[Finding] = []
    for f in tree.text_files():
        n = f.name.lower()
        if n in ("uv.lock", "poetry.lock"):
            pkgs += _toml_lock(f)
        elif n == "pipfile.lock":
            pkgs += _pipfile_lock(f)
        elif n == "package-lock.json":
            pkgs += _package_lock(f)
        elif n == "yarn.lock":
            pkgs += _yarn_lock(f)
        elif n == "go.sum":
            pkgs += _go_sum(f)
        elif re.fullmatch(r"requirements[\w.-]*\.txt", n):
            p, loose = _requirements(f)
            pkgs += p
            if loose and not any(x.name.lower() in ("uv.lock", "poetry.lock", "pipfile.lock") for x in tree.files):
                findings.append(Finding(
                    category=D, rule="deps.unpinned", severity=S.LOW if len(loose) < 5 else S.MEDIUM,
                    title=f"{len(loose)} unpinned Python package(s) in {f.name}", file=f.path,
                    snippet=", ".join(loose[:8]) + (" …" if len(loose) > 8 else ""),
                    why="Every install can pull a different version, including a broken or vulnerable one.",
                    fix="Pin exact versions (pip freeze > requirements.txt) or use a lock file (uv / poetry)."))
    seen, unique = set(), []
    for p in pkgs:
        k = (p.ecosystem, p.name, p.version)
        if k not in seen:
            seen.add(k)
            unique.append(p)
    return unique[:MAX_PACKAGES], findings


def _severity(vuln: dict) -> S:
    sev = str((vuln.get("database_specific") or {}).get("severity", "")).upper()
    if sev in SEVERITY_MAP:
        return SEVERITY_MAP[sev]
    for a in vuln.get("affected", []):
        sev = str((a.get("ecosystem_specific") or {}).get("severity", "")).upper()
        if sev in SEVERITY_MAP:
            return SEVERITY_MAP[sev]
    return S.MEDIUM


def _fixed_in(vuln: dict, name: str) -> str | None:
    for a in vuln.get("affected", []):
        if (a.get("package") or {}).get("name", "").lower() != name.lower():
            continue
        for r in a.get("ranges", []):
            for e in r.get("events", []):
                if e.get("fixed"):
                    return e["fixed"]
    return None


def _line_of(tree: RepoTree, p: Package) -> int | None:
    f = tree.get(p.file)
    if f is None:
        return None
    needles = (f'"{p.name}"', f"name = \"{p.name}\"", f"node_modules/{p.name}\"", f"{p.name}==", p.name)
    for needle in needles:
        for i, line in enumerate(f.lines, 1):
            if needle.lower() in line.lower():
                return i
    return None


async def audit_dependencies(tree: RepoTree, settings: Settings,
                             transport: httpx.AsyncBaseTransport | None = None) -> tuple[list[Finding], int, list[str]]:
    """(findings, packages checked, notes)."""
    pkgs, findings = collect_packages(tree)
    notes: list[str] = []
    if not pkgs:
        return findings, 0, notes
    if not settings.repo_osv_enabled:
        notes.append("Known-vulnerability check is turned off on this server (REPO_OSV_ENABLED=false).")
        return findings, 0, notes
    base = settings.repo_osv_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=20, transport=transport) as client:
            hits: dict[Package, list[str]] = {}
            for i in range(0, len(pkgs), 500):
                chunk = pkgs[i:i + 500]
                r = await client.post(f"{base}/v1/querybatch", json={"queries": [
                    {"package": {"name": p.name, "ecosystem": p.ecosystem}, "version": p.version} for p in chunk]})
                r.raise_for_status()
                for p, res in zip(chunk, r.json().get("results", [])):
                    ids = [v["id"] for v in (res or {}).get("vulns", []) if v.get("id")]
                    if ids:
                        hits[p] = ids
            ids = list(dict.fromkeys(i for v in hits.values() for i in v))[:MAX_DETAILS]
            sem = asyncio.Semaphore(8)

            async def detail(vid: str) -> tuple[str, dict]:
                async with sem:
                    try:
                        d = await client.get(f"{base}/v1/vulns/{vid}")
                        return vid, d.json() if d.status_code == 200 else {}
                    except httpx.HTTPError:
                        return vid, {}
            details = dict(await asyncio.gather(*(detail(i) for i in ids)))
    except (httpx.HTTPError, ValueError) as e:
        notes.append(f"Couldn't reach osv.dev for the vulnerability check ({type(e).__name__}); "
                     f"{len(pkgs)} package(s) were found but not checked.")
        return findings, 0, notes

    for p, vids in sorted(hits.items(), key=lambda kv: (kv[0].ecosystem, kv[0].name)):
        sev, fixed, summary = S.LOW, None, ""
        for vid in vids:
            d = details.get(vid) or {}
            s = _severity(d) if d else S.MEDIUM
            if RANK.index(s) > RANK.index(sev):
                sev = s
            fixed = fixed or (_fixed_in(d, p.name) if d else None)
            summary = summary or (d.get("summary") or "")
        shown = ", ".join(vids[:4]) + (" …" if len(vids) > 4 else "")
        findings.append(Finding(
            category=D, rule="deps.vulnerable", severity=sev,
            title=f"{p.name} {p.version} has {len(vids)} known vulnerabilit{'y' if len(vids) == 1 else 'ies'}",
            file=p.file, line=_line_of(tree, p), snippet=f"{p.ecosystem}: {p.name}=={p.version}  ({shown})",
            why=(summary[:300] or "A published security advisory affects this version."),
            fix=(f"Upgrade {p.name} to {fixed} or newer." if fixed else f"Upgrade {p.name} to the latest version.")
                + f" Details: https://osv.dev/vulnerability/{vids[0]}"))
    return findings, len(pkgs), notes
