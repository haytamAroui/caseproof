"""Explicit, snapshot-bindable EUR-Lex citations, no free query or date inference."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date

from application.litigation.eu_citations import EUReferenceError, Representation, parse_locator

MAX_REGION = 300_000
MAX_ROWS = 48
# The operator marker is intentionally explicit, immovable and bilingual-safe.
_MARKED = re.compile(
    r"(?P<locator>(?:article|artikel|considérant|overweging|annexe|bijlage) [^\[\]\r\n]{1,140})"
    r" \[CELEX:(?P<base>3[0-9]{4}R[0-9]{4}); (?P<lang>fr|nl); "
    r"(?P<day>[0-9]{4}-[0-9]{2}-[0-9]{2}); (?P<edition>[03][0-9]{4}R[0-9]{4}(?:-[0-9]{8})?)\]"
    r"[ \t]*:[ \t]*«(?P<quote>[^«»\r\n]{1,4000})»[ \t]*[.;]?",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class AnchoredEUQuote:
    reference_id: str
    start: int
    end: int
    literal: str
    instrument: str
    locator: str
    language: str
    date_requested: date
    edition_celex: str
    representation: Representation
    quote: str


def anchored_eu_quotes(text: str) -> tuple[AnchoredEUQuote, ...]:
    if len(text) > MAX_REGION:
        raise EUReferenceError("EU citation scan exceeds the fixed scope")
    offset, findings = 0, []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        match = _MARKED.fullmatch(body) if len(body) <= 4400 else None
        if match:
            locator, base, lang, day, edition, quote = match.groups()
            base, edition, lang = base.upper(), edition.upper(), lang.lower()
            try:
                requested = date.fromisoformat(day)
                parse_locator(locator, lang)
                is_original = edition == base
                if not is_original and not re.fullmatch("0" + base[1:] + r"-[0-9]{8}", edition):
                    raise EUReferenceError("edition belongs to a different instrument")
            except ValueError:
                offset += len(line)
                continue
            end = offset + len(body)
            digest = hashlib.sha256(f"{offset}:{end}:{body}".encode()).hexdigest()
            findings.append(AnchoredEUQuote(
                "eu-law-" + digest, offset, end, body, base, locator, lang, requested, edition,
                Representation.ORIGINAL_OJ if is_original else Representation.CONSOLIDATION, quote,
            ))
            if len(findings) > MAX_ROWS:
                raise EUReferenceError("too many explicit EU citations in this draft")
        offset += len(line)
    return tuple(findings)
