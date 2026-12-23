"""Read the literal semantic text of one explicitly language-tagged static main.

Not a browser renderer. Layout-dependent or active pages require review in a
different representation, never lossy HTML-to-text substitution.
"""

from __future__ import annotations

from html.parser import HTMLParser

MAX_HTML = 8 * 1024 * 1024
_BLOCK = {"p", "div", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6"}
_INLINE = {"em", "strong", "b", "i", "span", "u", "small", "sup", "sub", "a"}
_DENY = {"script", "style", "iframe", "frame", "object", "canvas", "template", "noscript"}


class _Layer(HTMLParser):
    def __init__(self, language: str) -> None:
        super().__init__(convert_charrefs=True)
        self.language = language
        self.opened: list[str] = []
        self.main_count = 0
        self.parts: list[str] = []
        self.nodes = 0
        self.document_language = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.nodes += 1
        if self.nodes > 100_000 or len(self.opened) > 64 or len(attrs) > 32:
            raise ValueError("HTML structure limit")
        a = dict(attrs)
        if (
            len(a) != len(attrs)
            or tag in _DENY
            or (tag == "link" and "stylesheet" in (a.get("rel") or "").lower().split())
        ):
            raise ValueError("active or styled HTML requires independent bounded source")
        if tag == "html":
            self.document_language = a.get("lang") or ""
        if tag == "main":
            if self.opened or self.main_count or (a.get("lang") or self.document_language) != self.language:
                raise ValueError("missing or ambiguous language-specific main")
            self.main_count += 1
        elif not self.opened:
            return
        if tag not in _BLOCK | _INLINE | {"main", "br"}:
            raise ValueError("unsupported HTML layout")
        if (
            set(a) - {"id", "lang", "href", "title"}
            or ("href" in a and tag != "a")
            or (a.get("lang") is not None and a["lang"] != self.language)
        ):
            raise ValueError("hidden, styled or mixed-language article")
        if tag == "br":
            self.parts.append("\n")
            return
        if tag in _BLOCK:
            self.parts.append("\n")
        self.opened.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag != "br" and self.opened:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.opened:
            return
        if tag != self.opened[-1]:
            raise ValueError("ambiguous HTML nesting")
        self.opened.pop()
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.opened:
            self.parts.append(data)


def static_html_layer(original: bytes, language: str) -> str:
    if language not in {"fr", "nl"} or len(original) > MAX_HTML:
        raise ValueError("unsupported HTML source")
    p = _Layer(language)
    p.feed(original.decode("utf-8-sig"))
    p.close()
    if p.main_count != 1 or p.opened:
        raise ValueError("no complete independent legal main")
    lines = [" ".join(line.split()) for line in "".join(p.parts).splitlines()]
    result = "\n".join(line for line in lines if line)
    if not result:
        raise ValueError("empty HTML source")
    return result
