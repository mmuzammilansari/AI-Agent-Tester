"""A tiny, forgiving HTML tree built on the standard library (no lxml / bs4 needed).

Enough for the static checks: find elements by tag, read attributes, get visible text,
walk up to parents (a <label> around an <input>), and print a short selector for a finding.
Broken HTML is fine: unclosed tags are closed when a parent closes.
"""
import logging
import re
from collections.abc import Iterator
from html.parser import HTMLParser

log = logging.getLogger("agent_tester.website.htmlparse")

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
        "source", "track", "wbr"}
RAW_TEXT = {"script", "style", "noscript", "template"}
HIDDEN_TEXT = RAW_TEXT | {"head", "title", "svg"}


class Node:
    __slots__ = ("tag", "attrs", "children", "parent", "text_parts", "line")

    def __init__(self, tag: str, attrs: dict[str, str], parent: "Node | None", line: int = 0):
        self.tag = tag
        self.attrs = attrs
        self.children: list[Node] = []
        self.parent = parent
        self.text_parts: list[str | Node] = []      # text and child nodes, in order
        self.line = line

    def get(self, name: str, default: str | None = None) -> str | None:
        return self.attrs.get(name, default)

    def iter(self) -> Iterator["Node"]:
        stack = [self]
        while stack:
            n = stack.pop()
            yield n
            stack.extend(reversed(n.children))

    def find_all(self, *tags: str) -> list["Node"]:
        want = set(tags)
        return [n for n in self.iter() if n.tag in want]

    def ancestors(self) -> Iterator["Node"]:
        p = self.parent
        while p is not None:
            yield p
            p = p.parent

    def text(self, visible_only: bool = True) -> str:
        out: list[str] = []

        def walk(n: Node) -> None:
            if visible_only and n.tag in HIDDEN_TEXT and n is not self:
                return
            if visible_only and n is not self and (n.get("hidden") is not None or n.get("aria-hidden") == "true"):
                return
            for part in n.text_parts:
                if isinstance(part, Node):
                    walk(part)
                else:
                    out.append(part)
        walk(self)
        return re.sub(r"\s+", " ", " ".join(out)).strip()

    def selector(self) -> str:
        s = self.tag
        if self.get("id"):
            return f"{s}#{self.get('id')}"[:80]
        cls = (self.get("class") or "").split()
        if cls:
            s += "." + ".".join(cls[:2])
        for a in ("name", "type", "href", "src", "aria-label"):
            if self.get(a):
                val = self.get(a) or ""
                s += f'[{a}="{val[:40]}"]'
                break
        return s[:100]

    def outer(self, limit: int = 160) -> str:
        attrs = " ".join(f'{k}="{v[:60]}"' if v else k for k, v in list(self.attrs.items())[:5])
        inner = self.text()[:50]
        html = f"<{self.tag}{' ' + attrs if attrs else ''}>{inner}"
        return html[:limit] + ("…" if len(html) > limit else "")


class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#document", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        # <p> can't hold block elements: close an open <p> like browsers do (rough but useful)
        if tag in ("p", "div", "ul", "ol", "table", "section", "h1", "h2", "h3", "h4", "h5", "h6") and self.cur.tag == "p":
            self._close("p")
        node = Node(tag, {k.lower(): (v if v is not None else "") for k, v in attrs}, self.cur, self.getpos()[0])
        self.cur.children.append(node)
        self.cur.text_parts.append(node)
        if tag not in VOID:
            self.cur = node

    def handle_startendtag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        node = Node(tag, {k.lower(): (v if v is not None else "") for k, v in attrs}, self.cur, self.getpos()[0])
        self.cur.children.append(node)
        self.cur.text_parts.append(node)

    def _close(self, tag: str) -> None:
        n: Node | None = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in VOID:
            return
        self._close(tag)

    def handle_data(self, data: str) -> None:
        if data:
            self.cur.text_parts.append(data)


def parse_html(html: str) -> Node:
    b = _Builder()
    try:
        b.feed(html)
        b.close()
    except Exception:                       # never let a weird page stop the scan
        log.debug("parse_html: Exception ignored", exc_info=True)
    return b.root


def flesch_reading_ease(text: str) -> float | None:
    """English Flesch Reading Ease (0-100, higher = easier). None for too little text."""
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
    if len(words) < 80:
        return None
    sentences = max(1, len(re.findall(r"[.!?]+(?:\s|$)", text)))

    def syllables(w: str) -> int:
        w = w.lower().strip("'")
        groups = re.findall(r"[aeiouy]+", w)
        n = len(groups)
        if w.endswith("e") and n > 1 and not w.endswith(("le", "ee")):
            n -= 1
        return max(1, n)
    syl = sum(syllables(w) for w in words)
    # Long text with almost no punctuation (menus, lists) would score far too low: cap words/sentence
    wps = min(len(words) / sentences, 40)
    return round(206.835 - 1.015 * wps - 84.6 * (syl / len(words)), 1)
