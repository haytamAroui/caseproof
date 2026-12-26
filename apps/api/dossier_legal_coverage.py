"""Bounded lexical coverage for unresolved legal-reference-looking draft text.

This scanner is not an article parser or legal-identity resolver. It may
recognise a citation-shaped span the exact parsers cannot interpret, but it
never constructs a CatalogQuery, infers jurisdiction, establishes language
from surrounding prose, or sends draft text to an index. Offsets refer to
unchanged Word-region text. The caller excludes already routed/checked spans.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from application.litigation.legal_discovery_catalog import normalize_article_identifier
from apps.api.legal_locator_qualifiers import coverage_locator_end

CoverageReason = Literal[
    "unsupported_citation_format", "unrecognized_act_alias", "identity_unbound", "range_unresolved",
]
Language = Literal["fr", "nl"]

_H = r"[ \t\u00a0\u202f\u2009]"
# This is intentionally more permissive than the reviewed structural parser:
# malformed numeric segments, multi-segment identifiers, plural/missing-dot
# prefixes and spacing are coverage cues, not supported legal identifiers.
_SUFFIX = (r"(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies|undecies|"
           r"duodecies|terdecies|quaterdecies|quinquiesdecies|sexiesdecies|septiesdecies|"
           r"octiesdecies|noviesdecies|vicies)")
_SEP = r"[.:/\-．：／－]"
_ALNUM = r"[^\W_]"
_ID = (rf"(?:\d{_ALNUM}*|[A-Za-z]{{1,8}}(?={_SEP}+\d)|[IVXLCDMⅠ-Ⅿⅰ-ⅿ]+|unique|enig)"
       rf"(?:{_SEP}+{_ALNUM}+)*(?:[/:：／\-－]+|[.．]{{2,}})?")
_CUE = re.compile(
    rf"(?<![\w.])(?P<prefix>articles?|artikelen|artikels?|arts?\.?)(?![A-Za-z])"
    rf"(?P<gap>{_H}*)(?P<article>{_ID}(?:{_H}+{_SUFFIX})?)"
    rf"(?![\w]|{_SEP}+{_ALNUM})", re.IGNORECASE,
)
_RANGE_ID = rf"(?:\d[\dA-Za-z]*(?:{_SEP}+[\dA-Za-z]+)*|(?-i:[IVXLCDMⅠ-Ⅿⅰ-ⅿ]+))"
_RANGE = re.compile(
    rf"(?:{_H}*(?:,|;){_H}*{_RANGE_ID}|{_H}+(?:et|en|à|tot){_H}+{_RANGE_ID}|"
    rf"{_H}*[-–—−]{_H}*{_RANGE_ID}|"
    rf"{_H}+(?:et{_H}+suivants?|en{_H}+volgende[n]?|et{_H}+seq\.))(?![\w]|{_SEP}+[\dA-Za-z])",
    re.IGNORECASE,
)
# Adjacent syntactic owner cues only. None of these terms maps to an act/NUMAC.
# Capturing a private unknown name is unnecessary for identity; only its exact
# bounded span is shown as unexamined. Known named-document routes win first.
_CONNECTOR = (rf"(?:(?:de{_H}+la|de{_H}+l['’]|du|des|de|van{_H}+het|van{_H}+de|van|uit){_H}*)?")
_QUALIFIER = rf"(?:(?:ancien|ancienne|nouveau|nouvelle|oud|oude|nieuw|nieuwe){_H}+)?"
_LAW_WORD = (r"(?:code|constitution|loi|décret|decret|ordonnance|arrêté(?:-loi)?|"
             r"arrete(?:-loi)?|règlement|reglement|directive|accord|traité|traite|"
             rf"(?:burgerlijk|gerechtelijk|sociaal){_H}+wetboek|(?:sociaal{_H}+)?strafwetboek|"
             r"wetboek|grondwet|wet|decreet|ordonnantie|besluit(?:wet)?|codex|"
             r"verordening|richtlijn|verdrag|akkoord)")
_JOIN = rf"(?:{_H}+|{_H}*,{_H}*)"
_OWNER = re.compile(rf"^{_JOIN}{_CONNECTOR}{_QUALIFIER}{_LAW_WORD}(?![\w])", re.IGNORECASE)
_NON_LAW_OWNER = re.compile(
    rf"^{_JOIN}{_CONNECTOR}(?:(?:présent|present|deze|dit){_H}+)?"
    rf"(?:contrat|bail|(?:raam|huur)?overeenkomst|(?:raam|huur)?contract|"
    rf"règlement{_H}+(?:intérieur|de{_H}+travail)|arbeidsreglement|"
    rf"huishoudelijk{_H}+reglement)(?![\w])", re.IGNORECASE,
)
# Dotted or uppercase legal-code-shaped abbreviations. This only bounds the
# unresolved mention; the subsequent classifier MUST NOT treat one as a law.
_ABBR_TOKEN = r"(?:[A-Za-z]{1,12}\.|[A-Z]{2,12}(?![A-Za-z]))"
_ABBR = re.compile(
    rf"^{_JOIN}(?i:{_CONNECTOR}{_QUALIFIER}){_ABBR_TOKEN}"
    rf"(?:{_H}*{_ABBR_TOKEN}){{0,4}}(?![\w])",
)
# Exact separators or clause starters stop the lexical owner span. In
# particular no title crosses a paragraph, sentence, next citation or clause.
_STOP_OWNER = re.compile(
    r"[;!?()\[\]\r\n]|\.(?![0-9])|,|"
    rf"{_H}+(?=(?:articles?|artikelen|artikels?|arts?\.)(?:{_H}|[0-9]))|"
    rf"{_H}+(?=(?:dispose|prévoit|prevoit|exige|impose|bepaalt|schrijft|eist|"
    r"wordt|moet|is|est|doit|comme|zoals|selon|conformément)\b)", re.IGNORECASE,
)
# Reversed formats (e.g. C. jud., art. 848) are not interpreted. Include the
# immediately preceding code-shaped owner only with an explicit separator.
_REVERSED = re.compile(
    rf"(?<![\w.])(?:{_ABBR_TOKEN}(?:{_H}*{_ABBR_TOKEN}){{0,4}}|"
    rf"(?i:{_QUALIFIER}{_LAW_WORD})(?:{_H}+[\w'’\-]{{1,32}}){{0,8}})"
    rf"{_H}*[,;:]{_H}*$",
)
_MAX_ADJACENT = 256
_MAX_RANGE_ITEMS = 8


@dataclass(frozen=True, slots=True)
class CoverageMention:
    start: int
    end: int
    cue_start: int
    article: str
    language: Language | None
    reason: CoverageReason
    truncated: bool = False


def _language(prefix: str) -> Language | None:
    # A bare 'art.' is mixed-language notation. Do not guess its language.
    normalized = prefix.casefold().rstrip(".")
    if normalized in {"article", "articles"}:
        return "fr"
    if normalized in {"artikel", "artikels", "artikelen"}:
        return "nl"
    return None


def _token(raw: str) -> tuple[str, bool]:
    try:
        return normalize_article_identifier(raw), True
    except ValueError:
        # Preserve a bounded citation-shaped display token. It is not a
        # resolved article and cannot reach an index. The anchor validator
        # rejects tokens over its declared 96-character bound.
        display = unicodedata.normalize("NFKC", raw)
        display = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in display)
        return re.sub(r"\s+", "", display), False


def _tail(text: str, offset: int) -> str:
    return text[offset:offset + _MAX_ADJACENT].split("\n", 1)[0].split("\r", 1)[0]


def _owner_end(tail: str) -> int | None:
    named = _OWNER.match(tail)
    if named is not None:
        suffix = tail[named.end():]
        stop = _STOP_OWNER.search(suffix)
        # A following range belongs to the article locator, not its owner.
        # The caller records it as unexamined rather than looking up only
        # the first article and silently dropping the range.
        range_hit = _RANGE.search(suffix)
        boundary = min(stop.start() if stop else len(suffix),
                       range_hit.start() if range_hit else len(suffix))
        end = named.end() + boundary
        return len(tail[:end].rstrip())
    abbr = _ABBR.match(tail)
    return abbr.end() if abbr else None


def _range_end(text: str, offset: int) -> tuple[int, bool, bool]:
    end = offset
    compound = False
    for _ in range(_MAX_RANGE_ITEMS):
        hit = _RANGE.match(_tail(text, end))
        if hit is None:
            break
        compound = True
        end += hit.end()
    # Mark lexical bounds honestly instead of claiming the rest of a long list
    # was examined or looking up its first article as if it were the whole list.
    truncated = _RANGE.match(_tail(text, end)) is not None
    return end, compound, truncated


def coverage_mentions(text: str) -> Iterator[CoverageMention]:
    """Yield local exact spans, never a lookup or a verification candidate.

    This is lexical coverage, not a claim that every possible legal reference
    format was recognised. Scans are bounded by the signed route's region and
    row caps, and by bounded local context below.
    """
    for hit in _CUE.finditer(text):
        article, structural = _token(hit["article"])
        prefix = hit["prefix"].casefold()
        end = hit.end()
        if _NON_LAW_OWNER.match(_tail(text, end)):
            continue
        compound = prefix in {"articles", "artikels", "artikelen", "arts", "arts."}
        # Keep a bounded explicit list/range as one unresolved span. Never
        # turn it into a sequence of article lookup requests.
        language = _language(prefix)
        end, sub_list, sub_truncated = coverage_locator_end(text, end, language)
        end, extra, truncated = _range_end(text, end)
        compound |= extra or sub_list
        truncated |= sub_truncated
        tail = _tail(text, end)
        if _NON_LAW_OWNER.match(tail):
            continue
        owner_end = _owner_end(tail)
        if owner_end is not None:
            truncated |= (owner_end == _MAX_ADJACENT and end + owner_end < len(text)
                          and text[end + owner_end] not in "\r\n")
            end += owner_end
            end, sub_list, sub_truncated = coverage_locator_end(text, end, language)
            end, extra, more = _range_end(text, end)
            compound |= extra or sub_list
            truncated |= more or sub_truncated
        start = hit.start()
        before = text[max(0, start - _MAX_ADJACENT):start]
        reversed_owner = _REVERSED.search(before)
        if reversed_owner is not None:
            start -= len(before) - reversed_owner.start()
        reason: CoverageReason
        if compound:
            reason = "range_unresolved"
        elif not structural or not hit["gap"] or prefix == "art" or reversed_owner is not None:
            reason = "unsupported_citation_format"
        elif owner_end is not None:
            reason = "unrecognized_act_alias"
        else:
            reason = "identity_unbound"
        yield CoverageMention(start, end, hit.start(), article, _language(prefix), reason, truncated)
