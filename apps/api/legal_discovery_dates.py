"""Conservative discovery-only association of an explicit as-of date to a citation.

This scanner never selects a statutory edition or establishes legal applicability.
It only consumes exact caller-provided citation offsets into one authorized Word
text region. No current date, external source, model or corpus is consulted.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

Language = Literal["fr", "nl"]
DateState = Literal["ATTACHED", "NO_DATE", "UNRESOLVED"]
DateReason = Literal[
    "no_version_date_cue", "missing_explicit_date", "invalid_date",
    "ambiguous_date_association", "conflicting_dates", "date_language_not_established",
    "date_scope_outside_bound", "date_role_unclear",
]
_MAX_REGION = 300_000  # The discovery route's existing MAX_CHARS bound.
_MAX_ANCHORS = 200
_MAX_CONTEXT = 320
# Horizontal spaces only: a date and citation must stay in the same paragraph.
_H = r"[^\S\r\n\v\f\x85\u2028\u2029]"
_WS = _H + "+"
_OPT = _H + "*"
_MONTHS: dict[Language, tuple[str, ...]] = {
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre"),
    "nl": ("januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus",
           "september", "oktober", "november", "december"),
}
# Broad date-shaped token solely to retain an explicit invalid date as evidence.
# Full calendar validation below is stricter. Reject trailing numeric segments;
# an ordinary sentence-final period is not part of the date token.
_WORD_MONTH = r"[A-Za-zÀ-ÖØ-öø-ÿ\u0300-\u036f]{2,20}"
_WRITTEN = rf"[0-9]{{1,2}}(?:er|ste)?{_WS}{_WORD_MONTH}{_WS}[0-9]{{1,6}}"
_NUMERIC = r"(?:[0-9]{1,6}-[0-9]{1,3}-[0-9]{1,6}|[0-9]{1,3}/[0-9]{1,3}/[0-9]{1,6})"
_DATE = rf"(?:{_NUMERIC}|{_WRITTEN})(?![\w/\-]|\.(?=[0-9]))"
_DATE_AT = re.compile(_DATE, re.IGNORECASE)
_DATE_ANY = re.compile(rf"(?<![\w/-]){_DATE}", re.IGNORECASE)
_ISO = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_DMY = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")
_WRITTEN_STRICT = re.compile(
    rf"([0-9]{{1,2}})(er|ste)?{_WS}({_WORD_MONTH}){_WS}([0-9]{{4}})", re.IGNORECASE,
)
# The explicit marker must describe a VERSION, not just an act, event or date.
_FR_VERSION = (rf"(?:la{_WS})?(?:r[ée]daction|version)"
               rf"(?:{_WS}de{_WS}l['’]article)?")
_FR_APPLICABLE = (rf"(?:(?:en{_WS}vigueur|applicable(?:s)?){_WS}(?:au|le|du)"
                  rf"|(?:au|du))")
_NL_VERSION = rf"(?:(?:de|het|zijn|haar){_WS})?(?:versie|tekst)"
_NL_EFFECTIVE = (rf"(?:zoals{_WS}(?:(?:die|het|hij|zij){_WS})?|(?:die|dat){_WS})?"
                 rf"(?:gold(?:en)?|geldend|van{_WS}kracht(?:{_WS}was)?){_WS}(?:op|van|vanaf)")
_NL_APPLICABLE = rf"(?:{_NL_EFFECTIVE}|op|van)"
_PRE_CUES: dict[Language, str] = {
    "fr": rf"{_FR_VERSION}{_WS}{_FR_APPLICABLE}",
    "nl": rf"{_NL_VERSION}{_WS}{_NL_APPLICABLE}",
}
_POST_CUES: dict[Language, str] = {
    "fr": (rf"(?:(?:tel(?:le)?{_WS}qu['’](?:il|elle){_WS}(?:est|[ée]tait){_WS})?"
           rf"(?:en{_WS}vigueur|applicable(?:s)?){_WS}(?:au|le|du)|"
           rf"(?:dans{_WS}(?:sa|la){_WS})?version{_WS}{_FR_APPLICABLE}|"
           rf"(?:est{_WS}(?:invoqu[ée]e?|cit[ée]e?|vis[ée]e?){_WS})?dans{_WS}(?:sa|la){_WS}"
           rf"r[ée]daction{_WS}{_FR_APPLICABLE})"),
    "nl": (rf"(?:{_NL_EFFECTIVE}|zoals{_WS}(?:die|dat|het){_WS}luid(?:t|de){_WS}op|"
           rf"(?:in{_WS}(?:de|zijn|haar){_WS})?"
           rf"versie{_WS}{_NL_APPLICABLE})"),
}
# Permit only immediate punctuation between an already validated citation span
# and its temporal clause, never a sentence break/newline/another citation.
_PRE_JOIN = rf"{_OPT}(?:[,:(]{_OPT})?$"
_POST_JOIN = rf"^{_OPT}(?:\){_OPT})?(?:[,:(]{_OPT})?"
_PRE_PATTERNS = {
    lang: re.compile(rf"(?<![\w])(?P<cue>{cue}){_WS}(?P<day>{_DATE}){_PRE_JOIN}", re.IGNORECASE)
    for lang, cue in _PRE_CUES.items()
}
# Complete, sentence-initial requests for one provision. A reference verb
# or an interrogative is permitted here only as part of this finite grammar:
# no arbitrary intervening words, factual dates, or nearest-date heuristic.
# Match on the original region (not a sliced string) to retain real boundaries.
_FRAME_START = rf"(?<![^.!?;\r\n\v\f\x85\u2028\u2029]){_OPT}"
_FRAME_SEP = rf"{_OPT}[,:]{_OPT}"
_FR_READING = rf"(?:quelle{_WS}[ée]tait{_WS}la{_WS}(?:r[ée]daction|version)|quel{_WS}[ée]tait{_WS}le{_WS}texte)"
_FR_TARGET = rf"de{_WS}(?:la{_WS}disposition{_WS}suivante|l['’]article{_WS}suivant)"
_NL_READING = rf"welke{_WS}(?:tekst|versie){_WS}(?:gold{_WS}op|was{_WS}van{_WS}kracht{_WS}op)"
_NL_TARGET = rf"voor{_WS}(?:deze{_WS}bepaling|de{_WS}volgende{_WS}bepaling|het{_WS}volgende{_WS}artikel)"
_PRE_FRAMES = {
    lang: tuple(re.compile(rf"{_FRAME_START}{frame}$", re.I) for frame in frames)
    for lang, frames in {
        "fr": (
            rf"pour{_WS}(?P<cue>{_PRE_CUES['fr']}){_WS}(?P<day>{_DATE}){_FRAME_SEP}(?:voir|consulter){_WS}(?:l['’])?",
            rf"(?P<cue>au|le){_WS}(?P<day>{_DATE}){_FRAME_SEP}{_FR_READING}{_WS}{_FR_TARGET}{_OPT}:{_OPT}",
        ),
        "nl": (
            rf"voor{_WS}(?P<cue>{_PRE_CUES['nl']}){_WS}(?P<day>{_DATE}){_FRAME_SEP}(?:zie|raadpleeg){_WS}",
            rf"(?P<cue>{_NL_READING}){_WS}(?P<day>{_DATE}){_WS}{_NL_TARGET}{_OPT}:{_OPT}",
        ),
    }.items()
}
_POST_PATTERNS = {
    lang: re.compile(rf"{_POST_JOIN}(?P<cue>{cue})(?![\w]){_OPT}", re.IGNORECASE)
    for lang, cue in _POST_CUES.items()
}
_VERSION_INTENT: dict[Language, re.Pattern[str]] = {
    "fr": re.compile(r"\b(?:version(?:s)?|r[ée]daction(?:s)?|en\s+vigueur|applicable(?:s)?)\b", re.I),
    "nl": re.compile(r"\b(?:versie(?:s)?|tekst(?:en)?|zoals\s+die\s+gold(?:en)?|geldend|van\s+kracht)\b", re.I),
}
_FACTS = {
    "fr": re.compile(rf"{_POST_JOIN}(?:en{_WS}vigueur{_WS})?[àa]{_WS}la{_WS}date{_WS}des{_WS}faits\b", re.I),
    "nl": re.compile(rf"{_POST_JOIN}(?:van{_WS}kracht{_WS})?ten{_WS}tijde{_WS}van{_WS}de{_WS}feiten\b", re.I),
}
_CONTINUATION = re.compile(
    rf"^{_OPT}(?P<connector>ou|of|et|en|au|[àa]|,|"
    rf"jusqu['’][aà]u?|tot(?:{_WS}en{_WS}met)?|[–—-]){_OPT}"
    rf"(?:(?:au|le|op|van|du){_WS})?(?=[0-9])", re.IGNORECASE,
)
_COORD = rf"(?:et|en|ou|of|ainsi{_WS}que|evenals|alsook)"
_GROUP_JOIN = re.compile(rf"^{_OPT}(?:,(?:{_OPT}{_COORD})?|{_COORD}){_OPT}(?:l['’])?$", re.I)
# Explicitly shared/plural version grammar must remain ambiguous rather than
# attributing a date to the final joined citation only.
_PLURAL_POST = re.compile(rf"{_POST_JOIN}(?:applicables{_WS}(?:au|le|du)|zoals{_WS}die{_WS}golden{_WS}op)", re.I)
_QUESTION_RANGE = re.compile(r"\b(?:entre\b|tussen\b|quelle\s+version|welke\s+versie)\b", re.I)
_OPEN_INTERVAL: dict[Language, re.Pattern[str]] = {
    "fr": re.compile(r"\b(?:en\s+vigueur|applicable)\s+du$", re.I),
    "nl": re.compile(r"\b(?:gold(?:en)?|geldend|van\s+kracht(?:\s+was)?)\s+(?:van|vanaf)$", re.I),
}
# Repeated or elided wording ("celle du …", "die van …") can introduce
# a second possible as-of date. Accept those only as continuations after an
# existing explicit version cue, never as the primary date association.
_ELIDED_CUES: dict[Language, str] = {
    "fr": rf"(?:celle|celui){_WS}{_FR_APPLICABLE}",
    "nl": rf"(?:die|dat){_WS}(?:op|van|{_NL_EFFECTIVE})",
}
_REPEATED_CUES = {
    lang: rf"(?:{_PRE_CUES[lang]}|{_POST_CUES[lang]}|{_ELIDED_CUES[lang]})"
    for lang in _PRE_CUES
}
_PRE_RANGE_PATTERNS = {
    lang: re.compile(
        rf"(?<![\w])(?P<cue>{cue}){_WS}(?P<first>{_DATE})"
        rf"(?:{_WS}(?:{_COORD}|au|[àa]|jusqu['’][aà]u?|tot(?:{_WS}en{_WS}met)?|[–—-]){_OPT}"
        rf"|{_OPT},{_OPT}(?:{_COORD}{_WS})?)"
        rf"(?:(?:au|le|op|van|du|{_REPEATED_CUES[lang]}){_WS})?(?P<second>{_DATE}){_PRE_JOIN}",
        re.IGNORECASE,
    )
    for lang, cue in _PRE_CUES.items()
}
_PRE_WITHOUT_DAY = {
    "fr": re.compile(
        rf"(?<![\w])(?P<cue>{_FR_VERSION}{_WS}(?:en{_WS}vigueur|applicable){_WS}(?:au|le|du)){_PRE_JOIN}",
        re.IGNORECASE,
    ),
    # "De tekst van art. ..." is a normal citation, not a missing date cue.
    "nl": re.compile(
        rf"(?<![\w])(?P<cue>{_NL_VERSION}{_WS}{_NL_EFFECTIVE}){_PRE_JOIN}",
        re.IGNORECASE,
    ),
}
_NEXT_EXPLICIT = {
    lang: re.compile(
        rf"^{_OPT}(?:(?:,{_OPT})?(?P<connector>{_COORD}){_WS}|[,;]{_OPT})"
        rf"(?P<cue>{cue})(?![\w]){_OPT}",
        re.IGNORECASE,
    )
    for lang, cue in _REPEATED_CUES.items()
}


@dataclass(frozen=True, slots=True)
class CitationSpan:
    """An exact existing citation anchor. Raw dates are never caller-supplied."""

    start: int
    end: int
    language: Language | None


@dataclass(frozen=True, slots=True)
class DateSpan:
    """Offsets into the original region (including invalid date-shaped tokens)."""

    start: int
    end: int
    iso_date: str | None

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end <= _MAX_REGION:
            raise ValueError("Invalid date evidence offsets")
        if self.iso_date is not None and date.fromisoformat(self.iso_date).isoformat() != self.iso_date:
            raise ValueError("Date evidence must use canonical ISO")


@dataclass(frozen=True, slots=True)
class DateCapture:
    state: DateState
    requested_date: str | None
    reason: DateReason | None
    rule: str | None
    spans: tuple[DateSpan, ...] = ()

    def __post_init__(self) -> None:
        if self.state == "ATTACHED":
            if self.requested_date is None or self.reason is not None or not self.spans:
                raise ValueError("An attached date requires evidence and no abstention reason")
            if any(span.iso_date != self.requested_date for span in self.spans):
                raise ValueError("Attached date evidence must agree")
        elif self.requested_date is not None or self.reason is None:
            raise ValueError("An unresolved or absent date cannot select a day")
        if self.state == "NO_DATE" and (self.rule is not None or self.spans):
            raise ValueError("An absent date cannot have date evidence")
        if len(self.spans) > 8:
            raise ValueError("Date evidence limit exceeded")


_NO_DATE = DateCapture("NO_DATE", None, "no_version_date_cue", None)


def _unresolved(
    reason: DateReason, rule: str | None = None, spans: tuple[DateSpan, ...] = (),
) -> DateCapture:
    return DateCapture("UNRESOLVED", None, reason, rule, spans)


def _iso_date(raw: str, language: Language) -> str | None:
    """Strict full-token parse. Explicit FR/NL slash dates use Belgian DMY."""
    isot = _ISO.fullmatch(raw)
    dmy = _DMY.fullmatch(raw)
    written = _WRITTEN_STRICT.fullmatch(raw)
    try:
        if isot:
            year, month, day = map(int, isot.groups())
        elif dmy:
            day, month, year = map(int, dmy.groups())
        elif written:
            day_token, suffix, month_token, year_token = written.groups()
            day, year = int(day_token), int(year_token)
            if suffix and (day != 1 or suffix.casefold() != ("er" if language == "fr" else "ste")):
                return None
            month = _MONTHS[language].index(unicodedata.normalize("NFC", month_token).casefold()) + 1
        else:
            return None
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _span(text: str, begin: int, end: int, language: Language) -> DateSpan:
    return DateSpan(begin, end, _iso_date(text[begin:end], language))


def _quotes(text: str) -> tuple[tuple[int, int], ...]:
    """Protect literal quotation regions, including unterminated quotes.

    Apostrophes within surrounding words do not open/close a single quotation.
    Nested paired quote delimiters are bounded by the current paragraph.
    """
    spans: list[tuple[int, int]] = []
    stack: list[tuple[str, int]] = []
    for i, char in enumerate(text):
        if char in "\r\n\v\f\x85\u2028\u2029":
            if stack:
                spans.append((stack[0][1], i))
                stack.clear()
            continue
        prev = text[i - 1] if i else ""
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if stack:
            opener, begin = stack[-1]
            closing = ((opener, char) in (("«", "»"), ("“", "”"), ("„", "“"), ("„", "”"), ('"', '"'))
                       or (opener == "‘" and char == "’" and not nxt.isalnum())
                       or (opener == "'" and char == "'" and not nxt.isalnum()))
            if closing:
                stack.pop()
                if not stack:
                    spans.append((begin, i + 1))
                continue
        if char in ("«", "“", "„", '"', "‘") or (
            char == "'" and not prev.isalnum() and bool(nxt) and not nxt.isspace()
        ):
            stack.append((char, i))
    if stack:
        spans.append((stack[0][1], len(text)))
    return tuple(spans)


def _inside_quote(begin: int, end: int, quotes: tuple[tuple[int, int], ...]) -> bool:
    """Test a bounded token against sorted, nonoverlapping quote regions."""
    index = bisect_right(quotes, (begin, _MAX_REGION + 1))
    return bool((index and quotes[index - 1][1] > begin)
                or (index < len(quotes) and quotes[index][0] < end))


def _context_bounds(text: str, anchor: CitationSpan) -> tuple[int, int]:
    lo, hi = max(0, anchor.start - _MAX_CONTEXT), min(len(text), anchor.end + _MAX_CONTEXT)
    for char in "\r\n\v\f\x85\u2028\u2029;!?":
        prev = text.rfind(char, lo, anchor.start)
        nxt = text.find(char, anchor.end, hi)
        if prev >= 0:
            lo = max(lo, prev + 1)
        if nxt >= 0:
            hi = min(hi, nxt)
    return lo, hi


def _pre_date(
    text: str, lo: int, anchor: CitationSpan, language: Language, quotes: tuple[tuple[int, int], ...],
) -> tuple[tuple[DateSpan, ...], DateReason | None]:
    # Match the entire cue/date-to-citation join. Dates elsewhere in prose do
    # not compete just because the citation is nearby.
    # Resolve a coordinated range first; a repeated cue at the end could
    # otherwise make the last alternative look like a unique date.
    for match in _PRE_RANGE_PATTERNS[language].finditer(text, lo, anchor.start):
        if match.end() != anchor.start or _inside_quote(match.start(), match.end(), quotes):
            continue
        spans = tuple(_span(text, *match.span(name), language) for name in ("first", "second"))
        issue: DateReason = (
            "invalid_date" if any(span.iso_date is None for span in spans)
            else "ambiguous_date_association" if spans[0].iso_date == spans[1].iso_date
            else "conflicting_dates"
        )
        return spans, issue
    result: list[DateSpan] = []
    for pattern in (_PRE_PATTERNS[language], *_PRE_FRAMES[language]):
        pre_match = pattern.search(text, lo, anchor.start)
        if not pre_match or pre_match.end() != anchor.start or _inside_quote(pre_match.start(), pre_match.end(), quotes):
            continue
        value = _span(text, *pre_match.span("day"), language)
        if _OPEN_INTERVAL[language].search(pre_match["cue"]):
            return (value,), "date_role_unclear"
        result.append(value)
    if result:
        return tuple(result), None
    for match in _PRE_WITHOUT_DAY[language].finditer(text, lo, anchor.start):
        if match.end() == anchor.start and not _inside_quote(match.start(), match.end(), quotes):
            return (), "missing_explicit_date"
    return (), None


def _post_date(
    text: str, anchor: CitationSpan, hi: int, language: Language, quotes: tuple[tuple[int, int], ...],
) -> tuple[tuple[DateSpan, ...], DateReason | None, str | None]:
    tail = text[anchor.end:hi]
    if _FACTS[language].match(tail):
        return (), "missing_explicit_date", f"{language}_facts_without_date"
    cue = _POST_PATTERNS[language].match(tail)
    if not cue or _inside_quote(anchor.end + cue.start("cue"), anchor.end + cue.end(), quotes):
        return (), None, None
    pos = cue.end()
    if pos == len(tail):
        return (), "missing_explicit_date", f"{language}_post_version_date"
    # The explicit cue ended immediately before the date; no broad search.
    first = _DATE_AT.match(tail, pos)
    rule = f"{language}_post_version_date"
    if not first:
        # A partial, malformed or unsupported token is never silently accepted.
        remaining = tail[pos:].lstrip()
        return (), "invalid_date" if remaining and remaining[0].isdigit() else "missing_explicit_date", rule
    if _inside_quote(anchor.end + first.start(), anchor.end + first.end(), quotes):
        return (), "date_role_unclear", rule
    dates = [_span(text, anchor.end + first.start(), anchor.end + first.end(), language)]
    end = first.end()
    explicit_choice = False
    for _ in range(4):
        sep = _CONTINUATION.match(tail[end:])
        second_cue = _NEXT_EXPLICIT[language].match(tail[end:]) if sep is None else None
        if sep is None and second_cue is None:
            break
        if sep is not None:
            nextpos = end + sep.end()
        else:
            assert second_cue is not None
            nextpos = end + second_cue.end()
        following = _DATE_AT.match(tail, nextpos)
        explicit_choice |= sep is not None or (
            second_cue is not None and second_cue["connector"] is not None
        )
        if following is None:
            return tuple(dates), "ambiguous_date_association", rule
        if _inside_quote(anchor.end + following.start(), anchor.end + following.end(), quotes):
            return tuple(dates), "ambiguous_date_association", rule
        dates.append(_span(text, anchor.end + following.start(), anchor.end + following.end(), language))
        end = following.end()
    distinct = {span.iso_date for span in dates}
    if None in distinct:
        return tuple(dates), "invalid_date", rule
    if len(distinct) > 1:
        return tuple(dates), "conflicting_dates", rule
    if explicit_choice or _CONTINUATION.match(tail[end:]) or _NEXT_EXPLICIT[language].match(tail[end:]):
        return tuple(dates), "ambiguous_date_association", rule
    if _OPEN_INTERVAL[language].search(cue["cue"]):
        return tuple(dates), "date_role_unclear", rule
    return tuple(dates), None, rule


def _unclear_range(
    text: str, lo: int, anchor: CitationSpan, hi: int, language: Language,
    quotes: tuple[tuple[int, int], ...],
) -> tuple[DateSpan, ...]:
    """An explicit unresolved range version request, not a nearest-date rule."""
    local = text[lo:anchor.start] + " " + text[anchor.end:hi]
    if not (_QUESTION_RANGE.search(local) and _VERSION_INTENT[language].search(local)):
        return ()
    dates: list[DateSpan] = []
    for begin, end in ((lo, anchor.start), (anchor.end, hi)):
        for hit in _DATE_ANY.finditer(text, begin, end):
            if not _inside_quote(hit.start(), hit.end(), quotes):
                dates.append(_span(text, hit.start(), hit.end(), language))
                if len(dates) == 8:
                    return tuple(dates)
    return tuple(dates) if len(dates) >= 2 else ()


def _capture(
    text: str, lo: int, anchor: CitationSpan, hi: int, quotes: tuple[tuple[int, int], ...],
) -> DateCapture:
    if _inside_quote(anchor.start, anchor.end, quotes):
        return _NO_DATE
    if anchor.language not in ("fr", "nl"):
        # No inferred language or date for an unresolved mixed-language anchor.
        if any(any(pattern.search(text, lo, anchor.start)
                   for pattern in (_PRE_PATTERNS[lang], *_PRE_FRAMES[lang]))
               or _POST_PATTERNS[lang].match(text[anchor.end:hi]) for lang in _PRE_CUES):
            return _unresolved("date_language_not_established")
        return _NO_DATE
    language: Language = anchor.language
    pre, pre_issue = _pre_date(text, lo, anchor, language, quotes)
    post, issue, rule = _post_date(text, anchor, hi, language, quotes)
    spans = tuple(sorted(set(pre + post), key=lambda span: (span.start, span.end)))
    if pre or pre_issue is not None:
        rule = f"{language}_pre_and_post_version_date" if rule else f"{language}_pre_version_date"
    if not spans and issue is None and pre_issue is None:
        ambiguous = _unclear_range(text, lo, anchor, hi, language, quotes)
        if ambiguous:
            return _unresolved("ambiguous_date_association", f"{language}_version_range", ambiguous)
        return _NO_DATE
    distinct = {span.iso_date for span in spans}
    if len(distinct - {None}) > 1:
        return _unresolved("conflicting_dates", rule, spans)
    if pre_issue is not None:
        return _unresolved(pre_issue, rule, spans)
    if issue is not None:
        return _unresolved(issue, rule, spans)
    if None in distinct:
        return _unresolved("invalid_date", rule, spans)
    if not spans or spans[0].iso_date is None:
        return _unresolved("missing_explicit_date", rule, spans)
    return DateCapture("ATTACHED", spans[0].iso_date, None, rule, spans)


def capture_requested_dates(text: str, anchors: Sequence[CitationSpan]) -> tuple[DateCapture, ...]:
    """One discovery date result per final exact citation, in input order.

    Neighbouring anchors bound local syntax matching. An explicit plural/group
    request is not silently resolved to its last citation. Overlapping anchors
    are unsafe and receive an ambiguity rather than a guessed date.
    """
    if not isinstance(text, str):
        raise TypeError("Discovery region text must be a string")
    if len(text) > _MAX_REGION or len(anchors) > _MAX_ANCHORS:
        return tuple(_unresolved("date_scope_outside_bound") for _ in anchors)
    if any(type(anchor.start) is not int or type(anchor.end) is not int
           or not 0 <= anchor.start < anchor.end <= len(text) for anchor in anchors):
        raise ValueError("Date association requires exact citation offsets")
    ordered = sorted(enumerate(anchors), key=lambda item: (item[1].start, item[1].end))
    quotes = _quotes(text)
    results = [_NO_DATE] * len(anchors)
    for i, (original_index, anchor) in enumerate(ordered):
        previous = ordered[i - 1][1] if i else None
        following = ordered[i + 1][1] if i + 1 < len(ordered) else None
        if (previous and previous.end > anchor.start) or (following and following.start < anchor.end):
            results[original_index] = _unresolved("ambiguous_date_association")
            continue
        lo, hi = _context_bounds(text, anchor)
        if previous:
            lo = max(lo, previous.end)
        if following:
            hi = min(hi, following.start)
        results[original_index] = _capture(text, lo, anchor, hi, quotes)
    # One physical date token between two citations cannot independently
    # prove both associations. E.g. "A, version applicable au D (B)" fits
    # both the A-post and B-pre grammars. Preserve the evidence but do not
    # allocate that shared token to either citation without explicit scope.
    owners: dict[tuple[int, int], list[int]] = {}
    for i, capture in enumerate(results):
        for span in capture.spans:
            owners.setdefault((span.start, span.end), []).append(i)
    for indices in owners.values():
        if len(indices) > 1:
            for i in indices:
                capture = results[i]
                if capture.reason != "conflicting_dates":
                    results[i] = _unresolved("ambiguous_date_association", capture.rule, capture.spans)

    # If multiple citations are joined explicitly, a trailing date cannot be
    # attributed only to the last without evidence. Reject ambiguous shared
    # requests; independent dates with independent cues are still retained.
    # Contiguous group detection is separate from individual date parsing so
    # that an A, B and C construction cannot falsely resolve just B and C.
    groups: list[list[int]] = []
    for i, (original_index, anchor) in enumerate(ordered):
        if i and ordered[i - 1][1].end <= anchor.start and _GROUP_JOIN.fullmatch(
            text[ordered[i - 1][1].end:anchor.start],
        ):
            groups[-1].append(original_index)
        else:
            groups.append([original_index])
    for group in groups:
        if len(group) < 2 or all(results[i].state == "NO_DATE" for i in group):
            continue
        if (any(results[i].state == "NO_DATE" for i in group)
                or any(results[i].state == "ATTACHED" for i in group)
                or _PLURAL_POST.match(text[anchors[group[-1]].end:anchors[group[-1]].end + _MAX_CONTEXT])):
            for i in group:
                prior_capture = results[i]
                if prior_capture.reason == "conflicting_dates":
                    continue
                results[i] = _unresolved("ambiguous_date_association", prior_capture.rule, prior_capture.spans)
    return tuple(results)
