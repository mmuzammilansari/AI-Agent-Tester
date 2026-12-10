"""Get the code onto disk safely, then list the files worth scanning.

Two ways in:
* clone_repo(): `git clone --depth 1` of an https link on an allowed host. A token for a
  private repo goes to git through environment variables (never the command line or the
  URL), and is scrubbed from any error text.
* extract_zip(): a ZIP the user uploaded (no token needed at all). Paths that escape the
  folder, symlinks and zip bombs are refused.

Then walk_repo() reads the text files: vendor folders, binaries, huge files and anything
past the caps are skipped (and counted, so the report can say so). Symlinks are never
followed, so a repo can't make us read files outside its own folder.
"""
import asyncio
import base64
import io
import logging
import os
import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import httpx

from agent_tester.config import Settings
from agent_tester.repo.schemas import RepoRunConfig, ScanStats, parse_repo_url

log = logging.getLogger("agent_tester.repo.ingest")


class IngestError(RuntimeError):
    """A problem the user can fix (bad link, private repo, too big). Message is shown as is."""


# Folders that hold other people's code or build output: never scanned.
VENDOR_DIRS = {
    ".git", "node_modules", "vendor", "dist", "build", ".next", ".nuxt", "out", "target",
    ".venv", "venv", "env", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", "coverage", ".coverage", "htmlcov", "site-packages", "bower_components",
    ".gradle", ".idea", ".vscode", "Pods", ".terraform", ".cache", ".turbo", ".parcel-cache",
}

LANGUAGES = {
    ".py": "Python", ".ipynb": "Jupyter", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go", ".java": "Java",
    ".kt": "Kotlin", ".rb": "Ruby", ".php": "PHP", ".cs": "C#", ".c": "C", ".h": "C", ".cpp": "C++",
    ".cc": "C++", ".hpp": "C++", ".rs": "Rust", ".swift": "Swift", ".dart": "Dart", ".scala": "Scala",
    ".sh": "Shell", ".ps1": "PowerShell", ".sql": "SQL", ".html": "HTML", ".css": "CSS", ".scss": "CSS",
    ".vue": "Vue", ".svelte": "Svelte", ".yml": "YAML", ".yaml": "YAML", ".json": "JSON", ".toml": "TOML",
    ".md": "Markdown", ".tf": "Terraform",
}
# Counted as "code" for stats and quality checks (config and docs are scanned for secrets only)
CODE_LANGUAGES = {"Python", "JavaScript", "TypeScript", "Go", "Java", "Kotlin", "Ruby", "PHP", "C#", "C",
                  "C++", "Rust", "Swift", "Dart", "Scala", "Shell", "PowerShell", "Vue", "Svelte"}
BINARY_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".tiff", ".svgz", ".pdf", ".zip", ".gz",
    ".tgz", ".bz2", ".xz", ".7z", ".rar", ".jar", ".war", ".class", ".so", ".dll", ".dylib", ".exe",
    ".bin", ".o", ".a", ".pyc", ".pyo", ".whl", ".mp3", ".mp4", ".mov", ".avi", ".wav", ".ogg", ".webm",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".psd", ".sqlite", ".db", ".parquet", ".pkl", ".pt",
    ".onnx", ".h5", ".npy", ".npz", ".glb", ".gltf", ".fbx", ".blend",
}
# Minified bundles: one huge line, not written by the user
MINIFIED_SUFFIXES = (".min.js", ".min.css", ".bundle.js", ".map")


@dataclass
class RepoFile:
    path: str                     # "src/app.py", always "/" separated, relative to the repo root
    language: str | None
    size: int
    text: str | None = None       # None = not read (binary, too big, past the cap)

    @property
    def lines(self) -> list[str]:
        return self.text.splitlines() if self.text is not None else []

    @property
    def is_code(self) -> bool:
        return self.language in CODE_LANGUAGES

    @property
    def name(self) -> str:
        return PurePosixPath(self.path).name


@dataclass
class RepoTree:
    root: Path
    files: list[RepoFile] = field(default_factory=list)
    stats: ScanStats = field(default_factory=ScanStats)
    notes: list[str] = field(default_factory=list)

    def text_files(self) -> list[RepoFile]:
        return [f for f in self.files if f.text is not None]

    def by_name(self, *names: str) -> list[RepoFile]:
        low = {n.lower() for n in names}
        return [f for f in self.files if f.name.lower() in low]

    def get(self, path: str) -> RepoFile | None:
        return next((f for f in self.files if f.path == path), None)


@dataclass
class CloneResult:
    commit: str | None
    branch: str | None


# ---------------------------------------------------------------- clone
def _scrub(text: str, secret: str | None) -> str:
    if secret:
        text = text.replace(secret, "****")
        text = text.replace(base64.b64encode(f"x-access-token:{secret}".encode()).decode(), "****")
    return text


def git_env(token: str | None) -> dict[str, str]:
    """Environment for git: never prompt, ignore the machine's git config, token as a header."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({
        "GIT_TERMINAL_PROMPT": "0",          # fail instead of asking for a password
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,      # the server's own git settings don't apply
        "GIT_ALLOW_PROTOCOL": "https",        # no file://, ssh://, git:// (also for submodules)
        "GIT_LFS_SKIP_SMUDGE": "1",           # don't download large LFS files
    })
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
                    "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"})
    return env


def friendly_git_error(stderr: str, cfg: RepoRunConfig) -> str:
    low = stderr.lower()
    if "remote branch" in low and "not found" in low:
        return f"Branch '{cfg.branch}' was not found in this repo."
    if any(s in low for s in ("repository not found", "authentication failed", "could not read username",
                              "terminal prompts disabled", "403", "access denied")):
        if cfg.github_token:
            return ("The repo was not found, or the token can't read it. Check the link and that the token "
                    "has read access to this repo (Contents: read).")
        return ("The repo was not found or it is private. For a private repo add a read-only token, "
                "or upload the code as a ZIP instead.")
    if "could not resolve host" in low or "unable to access" in low:
        return "Couldn't reach the git server. Try again in a minute."
    return "git clone failed: " + stderr.strip().splitlines()[-1][:200] if stderr.strip() else "git clone failed"


async def github_precheck(cfg: RepoRunConfig, token: str | None, settings: Settings,
                          transport: httpx.AsyncBaseTransport | None = None) -> str | None:
    """For github.com only: ask the API about the repo first, so a private/missing/huge repo
    gets a clear message before cloning. Returns the default branch. Network trouble is
    ignored (the clone will report it)."""
    host, owner, repo = parse_repo_url(cfg.repo_url)
    if host != "github.com":
        return None
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "agent-tester"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(timeout=10, transport=transport) as client:
            r = await client.get(f"https://api.github.com/repos/{owner}/{repo}", headers=headers)
    except httpx.HTTPError:
        return None
    if r.status_code in (401, 403) and token:
        if r.status_code == 403 and "rate limit" in r.text.lower():
            return None
        raise IngestError("GitHub rejected the token. Make a new read-only token and try again.")
    if r.status_code == 404:
        raise IngestError(friendly_git_error("repository not found", cfg))
    if r.status_code != 200:
        return None
    data = r.json()
    size_mb = (data.get("size") or 0) / 1024
    if size_mb > settings.repo_max_mb * 2:        # API size includes git history: allow some slack
        raise IngestError(f"This repo is about {size_mb:.0f} MB; the limit is {settings.repo_max_mb} MB.")
    return data.get("default_branch")


async def _run_git(args: list[str], cwd: Path | None, env: dict, timeout: float) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        "git", *args, cwd=cwd, env=env, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


async def clone_repo(cfg: RepoRunConfig, dest: Path, token: str | None, settings: Settings) -> CloneResult:
    host, _, _ = parse_repo_url(cfg.repo_url)
    if host not in settings.repo_allowed_hosts:
        raise IngestError(f"Only repos on {', '.join(settings.repo_allowed_hosts)} can be scanned.")
    if shutil.which("git") is None:
        raise IngestError("git is not installed on the server. Install git (the Docker image has it).")
    dest.parent.mkdir(parents=True, exist_ok=True)
    args = ["-c", "core.symlinks=false",             # symlinks become small text files
            "-c", f"core.hooksPath={os.devnull}",
            "-c", "credential.helper=",
            "-c", "protocol.file.allow=never",
            "clone", "--depth", "1", "--single-branch", "--no-tags", "--quiet"]
    if cfg.branch:
        args += ["--branch", cfg.branch]
    args += ["--", cfg.repo_url + ".git", str(dest)]
    env = git_env(token)
    try:
        code, _, err = await _run_git(args, None, env, settings.repo_clone_timeout_s)
    except asyncio.TimeoutError:
        raise IngestError(f"Cloning took longer than {settings.repo_clone_timeout_s} s. "
                          "The repo may be too big; try uploading a ZIP of the source instead.") from None
    if code != 0:
        raise IngestError(friendly_git_error(_scrub(err, token), cfg))
    commit = branch = None
    try:
        c, out, _ = await _run_git(["rev-parse", "HEAD"], dest, env, 15)
        commit = out.strip() if c == 0 else None
        c, out, _ = await _run_git(["rev-parse", "--abbrev-ref", "HEAD"], dest, env, 15)
        branch = out.strip() if c == 0 else None
    except asyncio.TimeoutError:
        log.debug("clone_repo: asyncio.TimeoutError ignored", exc_info=True)
    remove_tree(dest / ".git")
    size = folder_size(dest)
    if size > settings.repo_max_mb * 1024 * 1024:
        raise IngestError(f"This repo is {size / 1048576:.0f} MB after cloning; the limit is {settings.repo_max_mb} MB.")
    return CloneResult(commit=commit, branch=branch or cfg.branch)


# ---------------------------------------------------------------- zip upload
def _safe_member(name: str) -> PurePosixPath | None:
    name = name.replace("\\", "/")
    p = PurePosixPath(name)
    if not name or name.startswith("/") or (len(name) > 1 and name[1] == ":") or ".." in p.parts:
        return None
    return p


def extract_zip(data: bytes, dest: Path, settings: Settings) -> None:
    """Unpack an uploaded ZIP into dest. Refuses path tricks, symlinks and zip bombs.
    A single top folder (GitHub's "repo-main/") is removed so paths look like the repo's."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise IngestError("That file is not a valid ZIP.") from None
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if not infos:
            raise IngestError("The ZIP is empty.")
        if len(infos) > settings.repo_max_files * 4:
            raise IngestError(f"The ZIP has {len(infos)} files; the limit is {settings.repo_max_files * 4}.")
        total = sum(i.file_size for i in infos)
        if total > settings.repo_max_mb * 1024 * 1024:
            raise IngestError(f"The ZIP unpacks to {total / 1048576:.0f} MB; the limit is {settings.repo_max_mb} MB.")
        members: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
        for i in infos:
            mode = i.external_attr >> 16
            if stat.S_ISLNK(mode):
                continue                                    # never create symlinks
            p = _safe_member(i.filename)
            if p is None:
                raise IngestError(f"The ZIP has an unsafe path: {i.filename[:100]}")
            members.append((i, p))
        tops = {p.parts[0] for _, p in members}
        strip = len(tops) == 1 and all(len(p.parts) > 1 for _, p in members)
        dest.mkdir(parents=True, exist_ok=True)
        root = dest.resolve()
        written = 0
        for info, p in members:
            rel = PurePosixPath(*p.parts[1:]) if strip else p
            out = (dest / Path(*rel.parts)).resolve()
            if root not in out.parents:
                raise IngestError(f"The ZIP has an unsafe path: {info.filename[:100]}")
            out.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(out, "wb") as dst:
                while chunk := src.read(65536):
                    written += len(chunk)
                    if written > settings.repo_max_mb * 1024 * 1024:   # sizes in the header can lie
                        raise IngestError(f"The ZIP unpacks to more than {settings.repo_max_mb} MB.")
                    dst.write(chunk)


# ---------------------------------------------------------------- walk
def folder_size(root: Path) -> int:
    total = 0
    for dirpath, _, files in os.walk(root, followlinks=False):
        for f in files:
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                log.debug("folder_size: OSError ignored", exc_info=True)
    return total


def remove_tree(path: Path) -> None:
    """Delete a folder, including read-only files (git marks its objects read-only on Windows)."""
    def onerror(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            log.debug("onerror: OSError ignored", exc_info=True)
    if path.exists():
        shutil.rmtree(path, onerror=onerror)


IGNORE_FILE = ".probelabignore"


def _ignore_lines(f: Path) -> list[str] | None:
    if not f.is_file() or f.is_symlink():
        return None
    return f.read_text(encoding="utf-8", errors="replace").splitlines()


def _gitignore(root: Path, name: str = ".gitignore"):
    """A gitignore-style spec from root/<name>, or None (missing file or unreadable pattern)."""
    try:
        lines = _ignore_lines(root / name)
        if lines is None:
            return None
        import pathspec
        return pathspec.GitIgnoreSpec.from_lines(lines)
    except Exception as e:                    # a broken pattern must not stop the scan
        log.info("ignoring %s: %s", name, type(e).__name__)
        return None


def _probelab_patterns(root: Path) -> list[str]:
    lines = _ignore_lines(root / IGNORE_FILE) or []
    return [l.strip() for l in lines if l.strip() and not l.strip().startswith("#")]


def _looks_binary(sample: bytes) -> bool:
    return b"\x00" in sample


def language_of(path: str) -> str | None:
    name = PurePosixPath(path).name.lower()
    if name == "dockerfile" or name.startswith("dockerfile."):
        return "Dockerfile"
    return LANGUAGES.get(PurePosixPath(name).suffix)


def walk_repo(root: Path, settings: Settings, max_files: int | None = None) -> RepoTree:
    tree = RepoTree(root=root)
    st = tree.stats
    ignore = _gitignore(root)
    # .probelabignore: the repo owner's own list of paths to leave out, e.g. deliberately
    # vulnerable test fixtures. Like .semgrepignore; the report says what was left out.
    own = _gitignore(root, IGNORE_FILE)
    own_skipped = 0
    max_files = max_files or settings.repo_max_files
    max_file = settings.repo_max_file_kb * 1024
    budget = settings.repo_max_scan_mb * 1024 * 1024
    capped = False
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir + "/"
        keep = []
        for d in sorted(dirnames):
            full = os.path.join(dirpath, d)
            if d in VENDOR_DIRS or os.path.islink(full) or (ignore and ignore.match_file(rel_dir + d + "/")):
                st.skipped_vendor += 1
                continue
            if own and own.match_file(rel_dir + d + "/"):
                own_skipped += sum(len(fs) for _, _, fs in os.walk(full, followlinks=False))
                continue
            keep.append(d)
        dirnames[:] = keep
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = rel_dir + name
            try:
                info = os.lstat(full)
            except OSError:
                log.debug("walk_repo: OSError ignored", exc_info=True)
                continue
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                continue
            if ignore and ignore.match_file(rel):
                continue
            if own and own.match_file(rel):
                own_skipped += 1
                continue
            st.files_total += 1
            st.size_bytes += info.st_size
            if len(tree.files) >= max_files:
                capped = True
                continue
            lang = language_of(rel)
            f = RepoFile(path=rel, language=lang, size=info.st_size)
            tree.files.append(f)
            low = name.lower()
            if PurePosixPath(low).suffix in BINARY_EXT or low.endswith(MINIFIED_SUFFIXES):
                st.skipped_binary += 1
                continue
            if info.st_size > max_file:
                st.skipped_large += 1
                continue
            if info.st_size > budget:
                capped = True
                continue
            with open(full, "rb") as fh:
                raw = fh.read(max_file + 1)
            if _looks_binary(raw[:8192]):
                st.skipped_binary += 1
                continue
            f.text = raw.decode("utf-8", errors="replace")
            budget -= len(raw)
            st.files_scanned += 1
            st.lines_scanned += f.text.count("\n") + (1 if f.text and not f.text.endswith("\n") else 0)
    if capped:
        tree.notes.append(f"Large repo: only the first {len(tree.files)} files (or "
                          f"{settings.repo_max_scan_mb} MB of text) were scanned.")
    if own_skipped:
        tree.notes.append(f"{own_skipped} file(s) were left out by the repo's {IGNORE_FILE} "
                          f"({', '.join(_probelab_patterns(root))[:200]}).")
    if st.skipped_large:
        tree.notes.append(f"{st.skipped_large} file(s) over {settings.repo_max_file_kb} KB were skipped.")
    return tree
