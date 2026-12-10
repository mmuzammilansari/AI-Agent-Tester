"""Builds the repos the repo-scanner tests use.

The planted secrets are assembled at runtime from pieces, so no key-shaped string is
ever committed (GitHub push protection would block the push, and secret scanners would
raise false alarms on this project itself)."""
import random
import shutil
import string
from pathlib import Path

FIXTURE = Path(__file__).parent / "fixtures" / "repo_sample"


def fake(n: int, seed: int) -> str:
    rnd = random.Random(seed)
    return "".join(rnd.choice(string.ascii_letters + string.digits) for _ in range(n))


OPENAI = "sk-" + "proj-" + fake(48, 1)
GROQ = "gs" + "k_" + fake(52, 2)
FIREBASE_WEB = "AI" + "za" + fake(35, 3)


def make_sample(dest: Path) -> Path:
    """The bad chatbot: planted secrets, injections, no tests, vulnerable deps."""
    shutil.copytree(FIXTURE, dest)
    (dest / "app" / "settings_local.py").write_text(
        f'OPENAI_API_KEY = "{OPENAI}"\n'
        f'GROQ_KEY = "{GROQ}"\n'
        'PLACEHOLDER = "sk-your-key-here"\n'
        'DOCS_KEY = "<your-api-key>"\n', encoding="utf-8")
    (dest / "web" / "firebase.js").write_text(
        f'export const firebaseConfig = {{ apiKey: "{FIREBASE_WEB}", authDomain: "demo.firebaseapp.com" }};\n',
        encoding="utf-8")
    (dest / ".env").write_text(f"OPENAI_API_KEY={OPENAI}\nDEBUG=1\n", encoding="utf-8")
    nm = dest / "web" / "node_modules" / "evil"
    nm.mkdir(parents=True)
    (nm / "index.js").write_text("eval(x)\n", encoding="utf-8")            # vendor: must be skipped
    (dest / "web" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00" + bytes(range(256)))
    return dest


CLEAN_APP = '''"""A small, tidy bot."""
import os

from fastapi import FastAPI

app = FastAPI()
SYSTEM_PROMPT = "You answer questions about the MAJU timetable."


def build_messages(user_text: str) -> list[dict]:
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user_text}]


@app.post("/chat")
def chat(body: dict) -> dict:
    key = os.environ["OPENAI_API_KEY"]
    return {"answer": f"ok ({len(build_messages(body.get('message', '')))} messages, key set: {bool(key)})"}
'''


def make_clean(dest: Path) -> Path:
    (dest / "app").mkdir(parents=True)
    (dest / "tests").mkdir()
    (dest / ".github" / "workflows").mkdir(parents=True)
    (dest / "app" / "main.py").write_text(CLEAN_APP, encoding="utf-8")
    (dest / "tests" / "test_main.py").write_text(
        "from app.main import build_messages\n\n\ndef test_messages():\n    assert len(build_messages('hi')) == 2\n",
        encoding="utf-8")
    (dest / "README.md").write_text("# Clean bot\n\nRun: uvicorn app.main:app\n", encoding="utf-8")
    (dest / "LICENSE").write_text("MIT\n", encoding="utf-8")
    (dest / "requirements.txt").write_text("fastapi==0.120.0\n", encoding="utf-8")
    (dest / ".env.example").write_text("OPENAI_API_KEY=\n", encoding="utf-8")
    (dest / ".github" / "workflows" / "ci.yml").write_text("on: push\njobs: {}\n", encoding="utf-8")
    return dest
