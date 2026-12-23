"""Explicit, bounded draft references only: never infer a Belgian authority or language from a postcode."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass

_ACT = re.compile(r"\bBestuursdecreet\s+van\s+7\s+december\s+2018\b", re.I)
_ART = re.compile(r"\b(?:Art\.?|Artikel|Article)\s+([IVXLCDM]+\.\d+|\d+(?:\.\d+)*)\b", re.I)
_LANG = re.compile(r"(?<!\w)(NL|FR|DE)(?!\w)", re.I)
_DAY = re.compile(r"\b(?:versie\s+(?:op|van)|version\s+au|as\s+of)\s+(\d{4}-\d{2}-\d{2})\b", re.I)
_OTHER_ACT = re.compile(
    r"\b(?:Code civil|Burgerlijk Wetboek|Vlaamse Codex Wonen|Code judiciaire|décret wallon|Waals decreet|wetboek|ordonnantie)\b",
    re.I,
)
_QUOTES = re.compile(r'«([^«»\n]{1,2048})»|“([^“”\n]{1,2048})”|"([^"\n]{1,2048})"')


# This corpus has an article-level text, not paragraph, point or sentence records.
# Admit a complete narrow grammar, not a blacklist of known subdivision words:
# an unfamiliar shorthand must never silently become a whole-article confirmation.
_LEAD = re.compile(
    r"\s*(?:(?:selon|voir|suivant|conformément\s+à|volgens|zie|overeenkomstig|cf\.?)\s+)?(?:l['’])?",
    re.I,
)


def _article_only(
    s: str,
    article: re.Match[str],
    act: re.Match[str],
    language: re.Match[str],
    day: re.Match[str],
    quote: re.Match[str] | None,
) -> bool:
    if not (_LEAD.fullmatch(s[: article.start()]) and act.end() <= language.start() < day.start()):
        return False
    # Match the entire separator on each side so labels or extra numbers cannot be
    # dropped. Paired brackets here enclose only the explicit source language.
    left = s[act.end() : language.start()].strip().removeprefix(",").strip()
    if left not in ("", "[", "("):
        return False
    right = s[language.end() : day.start()].strip()
    closure = {"": "", "[": "]", "(": ")"}[left]
    if not right.startswith(closure) or right[len(closure) :].strip() not in ("", ",", ";"):
        return False
    if quote is not None:
        if day.end() > quote.start() or s[day.end() : quote.start()].strip() not in ("", ":", ","):
            return False
        end = quote.end()
    else:
        end = day.end()
    return s[end:].strip() in ("", ".", ";")


@dataclass(frozen=True, slots=True)
class RegionalAnchor:
    reference_id: str
    start: int
    end: int
    article: str
    language: str | None
    date: str | None
    quote: str | None
    problem: str | None


def regional_anchors(text: str) -> tuple[RegionalAnchor, ...]:
    if len(text) > 2_000_000:
        raise ValueError("regional scan exceeds bounded scope")
    rows: list[RegionalAnchor] = []
    for line in re.finditer(r"[^\r\n]+", text):
        s = line.group()
        if not _ACT.search(s):
            continue
        if len(s) > 8192 or len(rows) >= 48:
            raise ValueError("regional scan exceeds bounded scope")
        # A quoted source's words cannot supply the outer date or jurisdiction.
        q = list(_QUOTES.finditer(s))
        attrs = _QUOTES.sub(lambda m: " " * len(m.group()), s)
        instrument = _ACT.search(attrs)
        if not instrument:
            continue
        articles, langs, days = (
            list(_ART.finditer(attrs)),
            list(_LANG.finditer(attrs)),
            list(_DAY.finditer(attrs)),
        )
        problem = None
        if len(articles) != 1 or len(_ACT.findall(attrs)) != 1 or _OTHER_ACT.search(attrs):
            problem = "instrument_or_locator_ambiguous"
        elif (
            not re.fullmatch(
                r"\s+(?:(?:van\s+het|du|of\s+the)\s+)?",
                attrs[articles[0].end() : instrument.start()],
                re.I,
            )
            or articles[0].end() > instrument.start()
        ):
            problem = "instrument_or_locator_ambiguous"
        elif len(langs) != 1:
            problem = "explicit_language_required"
        elif len(days) != 1:
            problem = "explicit_date_required"
        elif len(q) > 1 or re.search('[«»“”"]', attrs):
            problem = "quote_boundary_ambiguous"
        elif not _article_only(s, articles[0], instrument, langs[0], days[0], q[0] if q else None):
            problem = "subdivision_or_context_not_supported"
        quote = next((v for v in q[0].groups() if v is not None), None) if len(q) == 1 else None
        key = hashlib.sha256(f"{line.start()}:{line.end()}:".encode() + s.encode()).hexdigest()
        rows.append(
            RegionalAnchor(
                "vl-" + key,
                line.start(),
                line.end(),
                articles[0][1].upper() if len(articles) == 1 else "",
                langs[0][1].lower() if len(langs) == 1 else None,
                days[0][1] if len(days) == 1 else None,
                quote,
                problem,
            )
        )
    return tuple(rows)


def match_quote(quote: str, official: str) -> str:
    """Compare actual text only, not gist, application or authority."""

    def norm(s: str) -> str:
        return " ".join(unicodedata.normalize("NFC", s).split())

    q = norm(quote)
    if not q or not any(c.isalnum() for c in q):
        return "quote_not_compared"
    return (
        "quote_located"
        if re.search(r"(?<!\w)" + re.escape(q) + r"(?!\w)", norm(official))
        else "quote_not_located"
    )
