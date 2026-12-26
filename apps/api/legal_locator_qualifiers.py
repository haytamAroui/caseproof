"""Finite FR/NL locator grammar; these spans are context, not verified legal text."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Language = Literal["fr", "nl"]
_LANGUAGES: tuple[Language, Language] = ("fr", "nl")
# Horizontal layout only, with bounded gaps: never search past arbitrary prose,
# a sentence, another citation, an article list or even a paragraph separator.
_H = r"[ \t\u00a0\u202f\u2009]"
_S = _H + "{1,16}"
_O = _H + "{0,16}"
_JOIN = rf"(?:{_O},{_O}|{_S})"
_N = r"[1-9][0-9]{0,2}"
# The numeric token must terminate, including when a regex engine backtracks.
_STOP = r"(?![\w/°º:\-]|\.[\w.])"
_ORD = rf"{_N}[°º](?![\w°º])"
_NUM = {
    "fr": rf"(?:1er|{_N}(?:bis|ter|quater)?){_STOP}",
    "nl": rf"{_N}(?:bis|ter|quater)?{_STOP}",
}
_PAR = {
    "fr": rf"(?:§{_O}|paragraphe{_S}|par\.{_S}){_NUM['fr']}",
    "nl": rf"(?:§{_O}|paragraaf{_S}|par\.{_S}){_NUM['nl']}",
}
_LID = {
    "fr": rf"(?:alinéa|al\.){_S}(?:premier|{_NUM['fr']})(?!\w)",
    "nl": (rf"(?:lid{_S}{_NUM['nl']}|(?:eerste|tweede|derde|vierde|vijfde|zesde|"
           rf"zevende|achtste|negende|tiende|{_N}(?:e|de|ste)){_S}lid(?!\w))"),
}


def _grammar(lang: Language) -> str:
    """One locator, in descending granularity. A second same-level item is a list."""
    par, lid = _PAR[lang], _LID[lang]
    return rf"(?:{par}(?:{_JOIN}{lid})?(?:{_JOIN}{_ORD})?|{lid}(?:{_JOIN}{_ORD})?|{_ORD})"


def owner_separator(lang: Language) -> str:
    """For an already-anchored article: ordinary space or exactly one locator + join."""
    return rf"(?:(?<!\.){_JOIN}(?P<qualifier>{_grammar(lang)}){_JOIN}|{_H}+)"


@dataclass(frozen=True, slots=True)
class LocatorQualifier:
    # Offsets reconstitute the exact unmodified substring from the cited Word
    # region without copying private draft text into a new API field.
    start: int
    end: int

    def projection(self) -> dict[str, int | str]:
        return {"start": self.start, "end": self.end, "status": "NOT_EXAMINED",
                "scope": "article_identity_only"}


_COMMA = re.compile(_O + ",")
_COVERAGE = {lang: re.compile(rf"{_JOIN}(?P<qualifier>{_grammar(lang)})", re.I)
             for lang in _LANGUAGES}


def coverage_qualifier(text: str, offset: int, language: Language | None) -> LocatorQualifier | None:
    """Bound even an unresolved mention; no instrument or language inference."""
    # An abbreviation which ends in a dot needs a comma before a trailing
    # locator; a sentence break must not attach an isolated section mark.
    if offset and text[offset - 1] == "." and not _COMMA.match(text, offset):
        return None
    languages = (language,) if language else _LANGUAGES
    hits = [m for lang in languages if (m := _COVERAGE[lang].match(text, offset))]
    if not hits:
        return None
    hit = max(hits, key=lambda match: match.end())
    return LocatorQualifier(*hit.span("qualifier"))


# An incomplete locator or second item must not be discarded to return an
# article-only candidate. Match only immediately adjacent syntax, not prose.
_LABEL = r"(?:§|alinéas?\b|al\.|paragraphes?\b|paragra(?:af|fen)\b|par\.|leden\b|lid\b)"
_NUMBER = r"(?:[0-9]|[IVXLCDM]+(?=\s|[.,;)]|$))"
_COORD = rf"(?:et|ou|en|of|à|tot|à{_S}partir{_S}de)"
_CONTINUATION = re.compile(
    rf"(?:{_JOIN}{_LABEL}|{_O}(?:[,;–—−/-]|{_S}{_COORD}{_S}){_O}(?:{_LABEL}|{_NUMBER})|"
    rf"{_S}(?:et{_S}suivants?|en{_S}volgende[n]?)(?!\w))", re.I,
)


def incomplete_locator(text: str, offset: int) -> bool:
    return _CONTINUATION.match(text, offset) is not None


# Only for displaying unresolved coverage. Never split these into queries.
_LIST_JOIN = rf"(?:{_JOIN}|{_O}[-–—]{_O}|{_S}(?:et|ou|en|of|à|tot){_S})"
_MORE = {lang: re.compile(rf"{_LIST_JOIN}(?:{_grammar(lang)})", re.I) for lang in _LANGUAGES}
_PLURAL_START = re.compile(rf"{_JOIN}§§{_O}{_N}{_STOP}", re.I)


def coverage_locator_end(text: str, offset: int, language: Language | None) -> tuple[int, bool, bool]:
    """End, compound, truncated for a singular locator or explicit locator list."""
    first = coverage_qualifier(text, offset, language)
    plural = _PLURAL_START.match(text, offset)
    if first is None and plural is None:
        return offset, False, False
    if first is not None:
        end = first.end
    else:
        assert plural is not None
        end = plural.end()
    languages = (language,) if language else _LANGUAGES
    compound = plural is not None
    for _ in range(8):
        more = [hit for lang in languages if (hit := _MORE[lang].match(text, end))]
        if not more:
            return end, compound, False
        end = max(hit.end() for hit in more)
        compound = True
    return end, compound, any(_MORE[lang].match(text, end) for lang in languages)
