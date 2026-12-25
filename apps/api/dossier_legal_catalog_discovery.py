"""Conservative, discovery-only anchors for broad Belgian document metadata.

No mirror or model calls. All mentions originate from the exact authorized
Word region passed by the signed route. Neither source text nor titles from a
private draft are sent back to callers, published, or written to an index.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from application.litigation.legal_discovery_catalog import (
    CatalogQuery,
    DatedTitleQuery,
    normalize_article_identifier,
)
from apps.api.dossier_legal_identity_aliases import ALIASES, WRAPPERS, annotated_selector, named_selector
from apps.api.legal_locator_qualifiers import (
    LocatorQualifier,
    coverage_qualifier,
    incomplete_locator,
    owner_separator,
)

Language = Literal["fr", "nl"]
_SUFFIX = (
    "bis|ter|quater|quinquies|sexies|septies|octies|novies|decies|"
    "undecies|duodecies|terdecies|quaterdecies|quinquiesdecies|"
    "sexiesdecies|septiesdecies|octiesdecies|noviesdecies|vicies"
)
_H = r"[ \t\u00a0\u202f\u2009]"
_WS = _H + "+"
# The structural parser and catalog own the canonical identifiers. Whitespace
# around an established Latin ordinal may be normalized; numeric punctuation
# is never guessed or rewritten.
_SEGMENT = rf"(?:[0-9]{{1,6}}(?:er|ste|{_H}?(?:{_SUFFIX}))?|[A-Z]{{1,8}})"
_ARTICLE = rf"(?:unique|enig|{_SEGMENT}(?:[.:/-]{_SEGMENT})*)"
_PREFIX = rf"(?<![\w.])(?P<prefix>Article|Artikel|Art\.?){_WS}(?P<article>{_ARTICLE})(?:\.(?={_H}))?(?![\w.:/-])"
_NUMAC = r"(?P<numac>[0-9]{4}[0-9A-Za-z][0-9]{5})(?![\w])"
_NUMAC_MARKER = re.compile(rf"^{_H}*(?:[,(]{_H}*)?NUMAC\b", re.IGNORECASE)
_NUMAC_BODY = rf"(?P<paren>\()?(?:{_H}*)NUMAC\b(?:{_H}*[:#]{_H}*|{_WS}){_NUMAC}(?(paren)\))"
_NUMAC_SUFFIX = re.compile(rf"^{_H}*(?:,{_H}*)?" + _NUMAC_BODY, re.IGNORECASE)
_DIRECT_NUMAC = re.compile(_PREFIX + _NUMAC_SUFFIX.pattern.removeprefix("^"), re.IGNORECASE)
_CONNECTORS = {
    "fr": rf"(?:(?:de{_WS}la|des|du|de){_WS}|de{_WS}l['’]{_H}*)",
    "nl": rf"(?:van(?:{_WS}(?:de|het))?{_WS})",
}
# Tokens are the mirror's declared document types/regions, not legal
# validity or an inference about who is competent in the user's case.
_TYPES: dict[str, dict[str, tuple[str, str | None]]] = {
    "fr": {
        "loi": ("act", None), "décret": ("decree", None),
        "decret": ("decree", None), "ordonnance": ("ordinance", None),
        "arrêté royal": ("royal-decree", None), "arrete royal": ("royal-decree", None),
        "arrêté-loi": ("decree-law", None), "accord de coopération": ("cooperation-agreement", None),
        "décret flamand": ("decree", "flandre"), "décret wallon": ("decree", "wallonie"),
        "ordonnance bruxelloise": ("ordinance", "bruxelles"),
        "décret de la communauté française": ("decree", "communaute-francaise"),
        "décret de la communauté germanophone": ("decree", "communaute-germanophone"),
    },
    "nl": {
        "wet": ("act", None), "decreet": ("decree", None),
        "ordonnantie": ("ordinance", None), "koninklijk besluit": ("royal-decree", None),
        "besluitwet": ("decree-law", None), "samenwerkingsakkoord": ("cooperation-agreement", None),
        "vlaams decreet": ("decree", "flandre"), "waals decreet": ("decree", "wallonie"),
        "brusselse ordonnantie": ("ordinance", "bruxelles"),
        "decreet van de franse gemeenschap": ("decree", "communaute-francaise"),
        "decreet van de duitstalige gemeenschap": ("decree", "communaute-germanophone"),
    },
}
_MONTHS = {
    "fr": ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre"),
    "nl": ("januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus",
           "september", "oktober", "november", "december"),
}
_CODE_ACTS = {
    "fr": {
        "C. jud.": "belgium:code-judiciaire",
        "C.jud.": "belgium:code-judiciaire",
        "Code judiciaire": "belgium:code-judiciaire",
        "C. civ.": "belgium:civil-code-unspecified",
        "C.civ.": "belgium:civil-code-unspecified",
        "Code civil": "belgium:civil-code-unspecified",
        "Nouveau Code civil": "belgium:civil-code-unspecified",
        "ancien Code civil": "belgium:old-code-civil",
        "désormais ancien Code civil": "belgium:old-code-civil",
        "ancien C. civ.": "belgium:old-code-civil",
        "ancien C.civ.": "belgium:old-code-civil",
        "nouveau Code pénal": "belgium:code-penal-2024",
        "Const.": "belgium:constitution",
        "CNB": "belgium:code-nationalite",
        "C. DIP": "belgium:code-international-prive",
        "C.DIP": "belgium:code-international-prive",
        "CODIP": "belgium:code-international-prive",
        "CDIP": "belgium:code-international-prive",
        "C. instr. crim.": "belgium:code-instruction-criminelle",
        "C.instr.crim.": "belgium:code-instruction-criminelle",
        "C.i.cr.": "belgium:code-instruction-criminelle",
        "C. i. cr.": "belgium:code-instruction-criminelle",
        "Code du bien-être au travail": "belgium:code-bien-etre-travail",
        "Code de droit économique": "belgium:code-economique",
        "CDE": "belgium:code-economique",
        "Code pénal 2024": "belgium:code-penal-2024",
        "Code pénal de 2024": "belgium:code-penal-2024",
        "Code pénal social": "belgium:code-penal-social",
        "C. pén. soc.": "belgium:code-penal-social",
        "C.pén.soc.": "belgium:code-penal-social",
        "C. soc. pén.": "belgium:code-penal-social",
        "C.soc.pén.": "belgium:code-penal-social",
        "Code de droit international privé": "belgium:code-international-prive",
        "Code du bien-être au travail 2017": "belgium:code-bien-etre-travail",
        "Code pénal": "belgium:code-penal-unspecified",
        "C. pén.": "belgium:code-penal-unspecified",
        "C.pén.": "belgium:code-penal-unspecified",
        "Code d'instruction criminelle": "belgium:code-instruction-criminelle",
        "Code d’instruction criminelle": "belgium:code-instruction-criminelle",
        "Code de la nationalité belge": "belgium:code-nationalite",
        "Code des sociétés et des associations": "belgium:code-societes-associations",
        "CSA": "belgium:code-societes-associations",
        "La Constitution coordonnée": "belgium:constitution",
        "Constitution coordonnée": "belgium:constitution",
        "Constitution belge": "belgium:constitution",
        "Constitution": "belgium:constitution",
    },
    "nl": {
        "Ger.W.": "belgium:code-judiciaire",
        "Ger. W.": "belgium:code-judiciaire",
        "Gerechtelijk Wetboek": "belgium:code-judiciaire",
        "Burgerlijk Wetboek": "belgium:civil-code-unspecified",
        "BW": "belgium:civil-code-unspecified",
        "B.W.": "belgium:civil-code-unspecified",
        "NBW": "belgium:civil-code-unspecified",
        "Nieuw Burgerlijk Wetboek": "belgium:civil-code-unspecified",
        "oud Burgerlijk Wetboek": "belgium:old-code-civil",
        "oude Burgerlijk Wetboek": "belgium:old-code-civil",
        "oud BW": "belgium:old-code-civil",
        "oude BW": "belgium:old-code-civil",
        "oud B.W.": "belgium:old-code-civil",
        "oude B.W.": "belgium:old-code-civil",
        "nieuw Strafwetboek": "belgium:code-penal-2024",
        "Gw.": "belgium:constitution",
        "WBN": "belgium:code-nationalite",
        "WIPR": "belgium:code-international-prive",
        "Soc.Sw.": "belgium:code-penal-social",
        "Soc. Sw.": "belgium:code-penal-social",
        "Sv.": "belgium:code-instruction-criminelle",
        "Codex over het welzijn op het werk": "belgium:code-bien-etre-travail",
        "Wetboek van economisch recht": "belgium:code-economique",
        "Wetboek Economisch Recht": "belgium:code-economique",
        "WER": "belgium:code-economique",
        "Strafwetboek 2024": "belgium:code-penal-2024",
        "Strafwetboek van 2024": "belgium:code-penal-2024",
        "Sociaal Strafwetboek": "belgium:code-penal-social",
        "Wetboek van internationaal privaatrecht": "belgium:code-international-prive",
        "Codex over het welzijn op het werk 2017": "belgium:code-bien-etre-travail",
        "Strafwetboek": "belgium:code-penal-unspecified",
        "Sw.": "belgium:code-penal-unspecified",
        "Wetboek van Strafvordering": "belgium:code-instruction-criminelle",
        "Wetboek van de Belgische nationaliteit": "belgium:code-nationalite",
        "Wetboek van vennootschappen en verenigingen": "belgium:code-societes-associations",
        "WVV": "belgium:code-societes-associations",
        "De gecoördineerde Grondwet": "belgium:constitution",
        "Gecoördineerde Grondwet": "belgium:constitution",
        "Belgische Grondwet": "belgium:constitution",
        "Grondwet": "belgium:constitution",
    },
}
_CODE_TITLES = {
    "fr": ("Code belge de la Navigation", "Code électoral", *ALIASES["fr"]),
    "nl": ("Belgisch Scheepvaartwetboek", "Kieswetboek", *ALIASES["nl"]),
}


@dataclass(frozen=True)
class CatalogMention:
    start: int
    end: int
    article: str
    language: Language
    query: CatalogQuery | None
    qualifier: LocatorQualifier | None = None


def _prefix_language(prefix: str, language: Language) -> bool:
    return prefix.casefold() in {"art", "art.", "article" if language == "fr" else "artikel"}


def _article(token: str) -> str | None:
    try:
        return normalize_article_identifier(token.translate({0xA0: " ", 0x202F: " ", 0x2009: " "}))
    except ValueError:
        return None


def explicit_numac_suffix(text: str, end: int) -> tuple[str | None, int, bool]:
    """Return exact adjacent NUMAC; malformed marker cannot be ignored."""
    suffix = text[end:end + 100].split("\n", 1)[0]
    marker = _NUMAC_MARKER.match(suffix)
    found = _NUMAC_SUFFIX.match(suffix)
    if found:
        return found["numac"].upper(), end + found.end(), True
    return None, end, marker is None


def _date_pattern(language: Language) -> str:
    return (
        rf"(?P<day>1er|[1-9]|[12][0-9]|3[01]){_WS}"
        rf"(?P<month>{'|'.join(_MONTHS[language])}){_WS}(?P<year>[12][0-9]{{3}})(?![\w])"
    )


def _alias_key(value: str) -> str:
    return " ".join(value.casefold().split())


def _literal_phrase(value: str) -> str:
    return _WS.join(re.escape(token) for token in value.split(" "))


def _alternatives(values: Iterable[str]) -> str:
    return "|".join(_literal_phrase(value) for value in sorted(values, key=len, reverse=True))


def _owner_prefix(language: Language) -> str:
    return _PREFIX + owner_separator(language)


def _dated_pattern(language: Language) -> re.Pattern[str]:
    connector = _CONNECTORS[language]
    kinds = _alternatives(tuple(_TYPES[language]))
    return re.compile(
        _owner_prefix(language) + connector
        + rf"(?P<kind>{kinds}){_WS}(?:du|van){_WS}"
        + _date_pattern(language),
        re.IGNORECASE,
    )


def _title_pattern(language: Language) -> re.Pattern[str]:
    connector = _CONNECTORS[language]
    # Quote delimiters are matched in pairs. A title never crosses a Word
    # paragraph; no nearby title or free-form statement can become the query.
    quotes = r'(?:«(?P<guillemet>[^«»\r\n]{1,1024})»|“(?P<curly>[^“”\r\n]{1,1024})”|"(?P<straight>[^"\r\n]{1,1024})")'
    kinds = _alternatives(tuple(_TYPES[language]))
    return re.compile(_owner_prefix(language) + connector + rf"(?:(?:{kinds}){_WS})?" + quotes, re.IGNORECASE)


def _code_pattern(language: Language) -> re.Pattern[str]:
    titles = _alternatives((*_CODE_ACTS[language], *_CODE_TITLES[language]))
    # The same explicitly language-bound aliases can appear after a connector
    # or as a bare code citation. Prefix language still must agree.
    return re.compile(_owner_prefix(language) + rf"(?:{_CONNECTORS[language]})?(?P<title>{titles})(?![\w])", re.IGNORECASE)


# These literal subdivisions match the reviewed document identities, not
# inferred chapter numbering or legal applicability. In particular V and VI
# share one mirror document, and neither alone proves a title-level binding.
_PROCEDURE_PARTS = {
    "fr": {
        "livre i": "book-1", "titre préliminaire": "preliminary-title",
        "livre ii, titre i": "book-2-title-1", "livre ii, titre ii": "book-2-title-2",
        "livre ii, titre iii": "book-2-title-3", "livre ii, titre iv": "book-2-title-4",
        "livre ii, titres v et vi": "book-2-titles-5-6", "livre ii, titre vii": "book-2-title-7",
    },
    "nl": {
        "boek i": "book-1", "voorafgaande titel": "preliminary-title",
        "boek ii, titel i": "book-2-title-1", "boek ii, titel ii": "book-2-title-2",
        "boek ii, titel iii": "book-2-title-3", "boek ii, titel iv": "book-2-title-4",
        "boek ii, titels v en vi": "book-2-titles-5-6", "boek ii, titel vii": "book-2-title-7",
    },
}
_PART_CUE = re.compile(
    r"(?:livres?|titres?|parties?|boeken?|boek|titels?|delen|deel|voorafgaande titel)\b", re.IGNORECASE,
)
_PART_GROUP = re.compile(rf"^{_H}*\((?P<label>[^()\r\n]{{1,128}})\)")
_UNRESOLVED_PART_START = re.compile(rf"^{_H}*(?:[,;(]{_H}*)?(?:livres?|titres?|parties?|boeken?|boek|titels?|delen|deel|voorafgaande titel)\b", re.IGNORECASE)
_OWNER_NAMES = _alternatives(tuple(alias for lang in ("fr", "nl") for alias in (*_CODE_ACTS[lang], *_CODE_TITLES[lang])))
_REVERSE_OWNER = re.compile(rf"(?<![\w.])(?P<owner>{_OWNER_NAMES})(?![\w]){_H}*[,;:\u2013\u2014]{_H}*$", re.IGNORECASE)
_YEAR_QUALIFIER = re.compile(rf"^{_H}+(?:(?:de|van){_WS})?(?:18|19|20)[0-9]{{2}}(?![\w])", re.IGNORECASE)
# An explicit but unrecognized year must not be discarded by matching
# the shorter generic Penal Code title; two year qualifiers also conflict.
_PENAL_EXTRA_YEAR = re.compile(
    rf"^(?:{_WS}|{_H}*[\(\[]{_H}*)(?:(?:de|van){_WS})?[0-9]{{4}}", re.IGNORECASE,
)
_NEXT_OWNER = re.compile(rf"^{_H}*(?:[,;:/(\[\u2013\u2014-]{_H}*)?(?:{_OWNER_NAMES})(?![\w])", re.IGNORECASE)


# Same reviewed jurisdiction tokens as the suffix guard in the signed route.
# A country reference elsewhere in the paragraph says nothing about the
# current citation. Reject only an explicit, immediately adjacent owner
# phrase, never a country found by scanning unrelated prose.
FOREIGN_JURISDICTION = (
    r"(?:fran[çc]ais(?:e)?|france|luxembourgeois(?:e)?|luxembourg|"
    r"n[ée]erlandais(?:e)?|pays[- ]bas|nederland(?:s(?:e)?)?|"
    r"frankrijk|frans(?:e)?|luxemburg(?:s(?:e)?)?|"
    r"allemand(?:e)?|allemagne|duits(?:e|land)?|suisse|zwitsers(?:e)?|"
    r"espagnol(?:e)?|espagne|spaans(?:e)?|spanje|italien(?:ne)?|italie|"
    r"italiaans(?:e)?|itali[ëe]|portugais(?:e)?|portugal|"
    r"canadien(?:ne)?|canada|qu[ée]b[ée]cois(?:e)?|qu[ée]bec|"
    r"marocain(?:e)?|maroc|marokkaans(?:e)?|marokko|"
    r"tunisien(?:ne)?|tunisie|al[gj][ée]rien(?:ne)?|alg[ée]rie|"
    r"s[ée]n[ée]gal(?:ais(?:e)?)?|congolais(?:e)?|congo|"
    r"autrichien(?:ne)?|autriche|oostenrijk(?:s(?:e)?)?)"
)
_FOREIGN_EN_ADJECTIVE = (
    r"(?:French|Dutch|German|Luxembourgish|Swiss|Spanish|Italian|Portuguese|"
    r"Canadian|Moroccan|Tunisian|Algerian|Senegalese|Congolese|Austrian|"
    r"British|English|Irish|Scottish|American)"
)
_FOREIGN_OWNER_PREFIX = re.compile(
    rf"(?<![\w.])(?:"
    rf"(?:en{_WS}droit|selon{_WS}le{_WS}droit|d['’]après{_WS}le{_WS}droit|"
    rf"en{_WS}vertu{_WS}du{_WS}droit){_WS}{FOREIGN_JURISDICTION}|"
    rf"(?:naar|volgens|onder){_WS}(?:(?:het|de){_WS})?{FOREIGN_JURISDICTION}{_WS}recht|"
    rf"(?:under|according{_WS}to){_WS}(?:the{_WS})?{_FOREIGN_EN_ADJECTIVE}{_WS}law|"
    rf"(?:{_OWNER_NAMES}){_WS}(?:(?:de|du|des|van){_WS}(?:(?:la|het){_WS})?)?"
    rf"{FOREIGN_JURISDICTION}|"
    rf"{FOREIGN_JURISDICTION}{_WS}(?:{_OWNER_NAMES}))"
    rf"(?:{_WS}|{_H}*[,;:\u2013\u2014]{_H}*)"
    rf"(?:(?:voir|zie|see){_WS})?"
    rf"(?:{_H}*\({_H}*)?(?:l['’]|(?:le|het|the){_WS})?$",
    re.IGNORECASE,
)


def foreign_owner_prefix(text: str, start: int) -> bool:
    """Abstain on a local explicit foreign owner, without changing source offsets.

    This is not a determination of applicable law. Prefix and suffix guards
    protect the Belgian discovery index against a contradictory owner only.
    """
    before = text[max(0, start - 256):start].rsplit("\n", 1)[-1].rsplit("\r", 1)[-1]
    return _FOREIGN_OWNER_PREFIX.search(before) is not None


_FOREIGN_SCOPE_JOIN = re.compile(
    rf"{_H}*(?:,{_H}*(?:(?:et|en|and){_WS})?|(?:et|en|and){_WS})"
    rf"(?:l['’]|(?:le|het|the){_WS})?",
    re.IGNORECASE,
)


def foreign_owner_scope_starts(text: str, spans: Iterable[tuple[int, int]]) -> set[int]:
    """Carry a denied owner only through an exact adjacent citation list.

    No propagation across a new sentence, paragraph, unrelated clause, or
    explicit change of owner. Keep all original spans available for review.
    """
    exact_spans: dict[int, int] = {}
    for start, end in spans:
        exact_spans[start] = max(end, exact_spans.get(start, end))
    denied: set[int] = set()
    previous_end: int | None = None
    for start, end in sorted(exact_spans.items()):
        continued = (
            previous_end is not None
            and 0 <= start - previous_end <= 96
            and _FOREIGN_SCOPE_JOIN.fullmatch(text[previous_end:start]) is not None
        )
        if foreign_owner_prefix(text, start) or continued:
            denied.add(start)
            previous_end = end
        else:
            previous_end = None
    return denied


def _named_selection(
    title: str, article: str, text: str, end: int, language: Language,
) -> tuple[str | None, str | None, int, bool]:
    """Resolve only reviewed family/subdivision syntax, retaining original offsets."""
    act = next((identity for alias, identity in _CODE_ACTS[language].items()
                if _alias_key(alias) == _alias_key(title)), None)
    subdivision = None
    if act == "belgium:civil-code-unspecified":
        modern = re.match(r"^([1-9])\.", article)
        if modern is not None:
            act, subdivision = "belgium:code-civil", "book-" + modern.group(1)
    tail = text[end:end + 160].split("\n", 1)[0].split("\r", 1)[0]
    part = _PART_GROUP.match(tail)
    if part is not None:
        raw_label = part["label"]
        label = re.sub(r"\s*,\s*", ", ", _alias_key(raw_label))
        if _PART_CUE.match(label):
            end += part.end()
            if act == "belgium:code-instruction-criminelle":
                subdivision = _PROCEDURE_PARTS[language].get(label)
                return act, subdivision, end, subdivision is not None
            if act == "belgium:code-civil":
                # Explicit book and distinctive dotted article must agree.
                expected_book = "livre " if language == "fr" else "boek "
                return act, subdivision, end, label == expected_book + (subdivision or "").removeprefix("book-")
            return act, subdivision, end, False
    if act in {"belgium:code-penal-unspecified", "belgium:code-penal-2024"} and _PENAL_EXTRA_YEAR.match(tail):
        return act, subdivision, end, False
    if _UNRESOLVED_PART_START.match(tail) or _YEAR_QUALIFIER.match(tail):
        return act, subdivision, end, False
    return act, subdivision, end, True


def _has_reverse_owner(text: str, start: int) -> bool:
    """An explicit prefix owner conflicting with the forward owner must abstain.

    A previous complete citation is not a reversed owner of the next one.
    Compare exact spans in bounded adjacent text, not paragraph-wide tokens.
    """
    before = text[max(0, start - 256):start].rsplit("\n", 1)[-1].rsplit("\r", 1)[-1]
    reverse = _REVERSE_OWNER.search(before)
    if reverse is None:
        return False
    for lang in ("fr", "nl"):
        for hit in _code_pattern(lang).finditer(before):
            if _prefix_language(hit["prefix"], lang) and hit.end("title") == reverse.end("owner"):
                return False
    return True


# Two overt owners without a repeated article cue are not two proven
# citations. A generic noun needs an attached title/date cue: ordinary
# commentary ("et la loi le prévoit") does not name a second instrument.
_SECOND_NAMED_LAW = (
    rf"(?:{_alternatives((*_TYPES['fr'], *_TYPES['nl'], 'lois'))}){_WS}"
    rf"(?=(?:du|van){_WS}[0-9]|[«“\"‘]|(?:relatif|relative|portant|sur|modifiant|"
    rf"concernant|visant|betreffende|houdende|tot|inzake|over|coordonnées)\b)"
)
_CONJOINED_OWNER = re.compile(
    rf"^{_H}*(?:(?:[,;]{_H}*)?(?:et|ou|en|of|ainsi{_WS}que|evenals|dan{_WS}wel){_WS}|[/–—]{_H}*)"
    rf"(?:{_CONNECTORS['fr']}|{_CONNECTORS['nl']}|(?:la|le|les|de|het){_WS}|l['’])?"
    rf"(?:(?:{_OWNER_NAMES})(?![\w])|{_SECOND_NAMED_LAW}|(?:code|wetboek){_WS}\w)", re.I,
)
_FOREIGN_LAW_SUFFIX = re.compile(
    rf"^{_H}*(?:,{_H}*)?(?:de{_WS}droit|naar|volgens){_WS}"
    rf"(?:het{_WS})?{FOREIGN_JURISDICTION}(?![\w])", re.I,
)
_QUALIFIER_OWNER = re.compile(rf"^{_H}*(?:,{_H}*)?(?:de|du|des|van|uit)(?![\w])", re.I)


def _unsafe_owner_suffix(
    text: str, end: int, foreign_qualified: Callable[[str, int], bool],
) -> bool:
    """Preserve foreign/competing selectors even with Unicode layout punctuation.

    The callback receives only a normalized local suffix for this guard, never
    for constructing a lookup or altering any returned source offsets.
    """
    if foreign_qualified(text, end):
        return True
    tail = text[end:end + 128].split("\n", 1)[0].split("\r", 1)[0]
    if _NEXT_OWNER.match(tail) or _CONJOINED_OWNER.match(tail) or _FOREIGN_LAW_SUFFIX.match(tail):
        return True
    # An attached slash/dash followed by nonspace is not a reviewed alias.
    if re.match(r"^[-/\u2013\u2014][^\s]", tail):
        return True
    normalized = tail.translate({0xA0: " ", 0x202F: " ", 0x2009: " "})
    normalized = re.sub(r"^[ \t]*(?:[:\u2013\u2014-][ \t]*)?", "", normalized, count=1)
    return foreign_qualified(normalized, 0)


def _date(match: re.Match[str], lang: Language) -> str | None:
    try:
        d = 1 if match["day"].lower() == "1er" else int(match["day"])
        month = _MONTHS[lang].index(match["month"].lower()) + 1
        return date(int(match["year"]), month, d).isoformat()
    except ValueError:
        return None


# Detect explicit trailing selectors or formal unquoted titles that are not
# safely matched as one exact title. Do not ignore them to make a date/NUMAC
# or short code name look unique. For broad titles, enclose the exact title in
# quotation marks (the parser above accepts all three paired delimiters).
_ADJACENT_TITLE_SELECTOR = re.compile(
    r"^[ \t\u00a0]*(?:[,;(][ \t\u00a0]*)?"
    r"(?:(?:de(?:[ \t]+la)?|du|van(?:[ \t]+(?:de|het))?)[ \t\u00a0]*)?"
    r"(?:[«“‘’\"]|(?:loi|décret|decret|ordonnance|wet|decreet|ordonnantie|code|wetboek)"
    r"[ \t\u00a0]+(?:du|van|[«“\"])|relati[fv]e?|portant|concernant|"
    r"betreffende|houdende|tot[ \t]+(?:regeling|wijziging)|sur[ \t]+l['’])",
    re.IGNORECASE,
)


_FORMAL_TITLE_CUE = re.compile(
    r"^[ \t\u00a0]+(?:relatif(?:s)?|relative(?:s)?|portant|concernant|"
    r"sur|visant|modifiant|betreffende|houdende|tot|inzake|over)(?![\w])",
    re.IGNORECASE,
)
_TRAILING_RANGE = re.compile(
    r"^[ \t\u00a0]*(?:et[ \t]+suivants?|en[ \t]+volgende|à[ \t]+[0-9]|tot[ \t]+[0-9])",
    re.IGNORECASE,
)


def _formal_title(text: str, hit: re.Match[str]) -> tuple[str | None, str | None, int, bool]:
    """Bound a formal title to the same sentence, retaining its terminal dot.

    A suffix that accidentally includes explanatory prose will not match the
    catalog's exact title key; it must never be dropped to make a date unique.
    """
    tail = text[hit.end():hit.end() + 1024].split("\n", 1)[0]
    # French and Dutch practitioners often quote *only the title suffix*
    # after the date. Build the literal published kind + suffix while keeping
    # the date as its own exact selector. An apostrophe inside l’internement
    # cannot close the quotation. A malformed explicit title vetoes fallback.
    quote = re.match(rf"^{_H}*(?:,{_H}*)?(?P<left>[‘’«»“”\"'])", tail)
    if quote:
        right = dict(WRAPPERS).get(quote["left"])
        if right is None:
            return None, None, hit.end() + quote.end(), False
        for offset in range(quote.end(), len(tail)):
            if tail[offset] != right:
                continue
            if (right in {"’", "'"} and offset > quote.end() and offset + 1 < len(tail)
                    and tail[offset - 1].isalnum() and tail[offset + 1].isalnum()):
                continue  # Apostrophe within a word, not a quotation delimiter.
            body = tail[quote.end():offset].strip()
            end = hit.end() + offset + 1
            if (not body or not _FORMAL_TITLE_CUE.match(" " + body)
                    or (offset + 1 < len(tail) and tail[offset + 1].isalnum())):
                return None, None, end, False
            return text[hit.start("kind"):hit.end()] + " " + body, hit["kind"] + " " + body, end, True
        return None, None, hit.end() + quote.end(), False
    if not _FORMAL_TITLE_CUE.match(tail):
        return None, None, hit.end(), True
    dot = tail.find(".")
    semicolon = tail.find(";")
    # Keep a formal terminal period because publisher titles can include it.
    if dot >= 0 and (semicolon < 0 or dot < semicolon):
        end = hit.end() + dot + 1
        if dot + 1 < len(tail) and tail[dot + 1].isalnum():
            return None, None, end, False  # Internal dot, not the end of a title.
    elif semicolon >= 0:
        end = hit.end() + semicolon
    else:
        end = hit.end() + len(tail.rstrip())
    # If an explicit NUMAC precedes punctuation, it belongs to a separate
    # selector rather than to the typography of the title.
    marker = re.search(r"[ \t\u00a0]+(?:\([ \t\u00a0]*)?NUMAC\b",
                       text[hit.end():end], re.IGNORECASE)
    if marker:
        end = hit.end() + marker.start()
    return (text[hit.start("kind"):end].strip(),
            hit["kind"] + " " + text[hit.end():end].strip(), end, True)


def _base_mentions(
    text: str,
    *,
    requested_date: Callable[[str, int], str | None],
    foreign_qualified: Callable[[str, int], bool],
) -> Iterator[CatalogMention]:
    """Yield strictly bound NUMAC or explicit title/date selectors.

    A naked Art. has no FR/NL language signal; a direct NUMAC citation uses
    explicit Article/Artikel only. Named connectors provide that language for
    Art. when unambiguous. Dated matches use the real mirror type and signature
    date, never applicability. The catalog decides identity before the article.
    """
    for hit in _direct_mentions(text):
        prefix = hit["prefix"].casefold()
        if prefix in {"art", "art."}:
            continue
        direct_lang: Language = "fr" if prefix == "article" else "nl"
        article = _article(hit["article"])
        if article is None:
            continue
        query: CatalogQuery | None = None
        if (not _unsafe_owner_suffix(text, hit.end(), foreign_qualified)
                and not _has_reverse_owner(text, hit.start())
                and not foreign_owner_prefix(text, hit.start())
                and not _ADJACENT_TITLE_SELECTOR.match(text[hit.end():hit.end() + 100])
                and not _TRAILING_RANGE.match(text[hit.end():hit.end() + 100])):
            try:
                query = CatalogQuery(language=direct_lang, article=article,
                                     numac=hit["numac"].upper(),
                                     requested_date=requested_date(text, hit.end()))
            except ValueError:
                pass  # An unsupported locator stays visibly unresolved.
        qualifier = (LocatorQualifier(*hit.span("qualifier"))
                     if hit.groupdict().get("qualifier") is not None else None)
        yield CatalogMention(hit.start(), hit.end(), article, direct_lang, query, qualifier)

    languages: tuple[Language, ...] = ("fr", "nl")
    for lang in languages:
        for pattern, identity in (
            (_title_pattern(lang), "quoted-title"),
            (_dated_pattern(lang), "dated-type"),
            (_code_pattern(lang), "named-code"),
        ):
            for hit in pattern.finditer(text):
                if not _prefix_language(hit["prefix"], lang):
                    continue
                article = _article(hit["article"])
                if article is None:
                    continue
                formal_title, short_title, identity_end, selector_valid = (
                    _formal_title(text, hit) if identity == "dated-type" else (None, None, hit.end(), True)
                )
                act = subdivision = None
                if identity == "named-code":
                    act, subdivision, identity_end, selector_valid = _named_selection(
                        hit["title"], article, text, identity_end, lang,
                    )
                numac, end, valid = explicit_numac_suffix(text, identity_end)
                query = None
                trailing_selector = bool(_ADJACENT_TITLE_SELECTOR.match(text[end:end + 100])
                                         or _TRAILING_RANGE.match(text[end:end + 100]))
                if (valid and selector_valid and not trailing_selector
                        and not _has_reverse_owner(text, hit.start())
                        and not foreign_owner_prefix(text, hit.start())
                        and not _unsafe_owner_suffix(text, hit.end(), foreign_qualified)
                        and not _unsafe_owner_suffix(text, identity_end, foreign_qualified)
                        and not _unsafe_owner_suffix(text, end, foreign_qualified)):
                    try:
                        if identity == "quoted-title":
                            title = hit["guillemet"] or hit["curly"] or hit["straight"]
                            query = CatalogQuery(language=lang, article=article,
                                                 title=title, numac=numac,
                                                 requested_date=requested_date(text, end))
                        elif identity == "dated-type":
                            signed = _date(hit, lang)
                            if signed is not None:
                                kind, region = _TYPES[lang][_alias_key(hit["kind"])]
                                variants: list[str] = []
                                if short_title is not None and formal_title is not None:
                                    # The signature date is already constrained separately.
                                    # The catalogue may include it in the title or omit it.
                                    terminal_dot = text[identity_end - 1:identity_end] == "."
                                    for form in (short_title, formal_title):
                                        variants.append(form)
                                        if terminal_dot and form.endswith("."):
                                            variants.append(form[:-1])
                                    canonical = short_title.removesuffix(".") if terminal_dot else short_title
                                    annotated = annotated_selector(lang, kind, signed, canonical)
                                    if annotated is not None and annotated.title is not None:
                                        variants.append(annotated.title)
                                    query = DatedTitleQuery(
                                        language=lang, article=article, numac=numac,
                                        signature_date=signed, document_type=kind, region=region, title=formal_title,
                                        dated_title_variants=tuple(variants), requested_date=requested_date(text, end),
                                    )
                                else:
                                    query = CatalogQuery(
                                        language=lang, article=article, numac=numac, signature_date=signed,
                                        document_type=kind, region=region, requested_date=requested_date(text, end),
                                    )
                        else:
                            title = hit["title"]
                            pinned = named_selector(lang, title)
                            if pinned is not None:
                                if numac in (None, pinned.numac):
                                    query = CatalogQuery(
                                        language=lang, article=article, numac=pinned.numac, title=pinned.title,
                                        document_type=pinned.document_type, signature_date=pinned.signature_date,
                                        requested_date=requested_date(text, end),
                                    )
                            else:
                                query = CatalogQuery(language=lang, article=article, act=act, subdivision=subdivision,
                                                     title=title if act is None else None, numac=numac,
                                                     requested_date=requested_date(text, end))
                    except ValueError:
                        query = None
                qualifier = (LocatorQualifier(*hit.span("qualifier"))
                             if hit.groupdict().get("qualifier") is not None else None)
                yield CatalogMention(hit.start(), end, article, lang, query, qualifier)


def _direct_mentions(text: str) -> Iterator[re.Match[str]]:
    yield from _DIRECT_NUMAC.finditer(text)
    # A direct identifier does not supply a language. Require the exact full
    # language-bearing prefix rather than importing a language from NUMAC.
    prefixes: tuple[tuple[Language, str], ...] = (("fr", "article"), ("nl", "artikel"))
    for lang, prefix in prefixes:
        pattern = re.compile(_owner_prefix(lang) + _NUMAC_BODY, re.I)
        for hit in pattern.finditer(text):
            if hit["prefix"].casefold() == prefix and hit["qualifier"] is not None:
                yield hit


def catalog_mentions(
    text: str, *, requested_date: Callable[[str, int], str | None],
    foreign_qualified: Callable[[str, int], bool],
) -> Iterator[CatalogMention]:
    """Qualifiers are exact Word spans, never predicates of a catalog lookup."""
    for mention in _base_mentions(text, requested_date=requested_date, foreign_qualified=foreign_qualified):
        end = mention.end
        suffix = coverage_qualifier(text, end, mention.language)
        if suffix is not None:
            end = suffix.end
        qualifier = mention.qualifier or suffix
        if qualifier is None:
            # Even without a recognized qualifier, do not erase an immediately
            # attached malformed/plural locator while publishing the article.
            if incomplete_locator(text, end):
                mention = replace(mention, query=None)
            yield mention
            continue
        _, adjacent_numac_end, valid_numac = explicit_numac_suffix(text, end)
        denied = (
            (suffix is not None and (mention.qualifier is not None or _QUALIFIER_OWNER.match(text[end:end + 96])))
            or incomplete_locator(text, end)
            or _unsafe_owner_suffix(text, end, foreign_qualified)
            or _ADJACENT_TITLE_SELECTOR.match(text[end:end + 100]) is not None
            or not valid_numac or adjacent_numac_end != end
        )
        query = None if denied else mention.query
        yield replace(mention, end=end, qualifier=qualifier, query=query)
