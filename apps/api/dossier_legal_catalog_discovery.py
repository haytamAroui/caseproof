"""Conservative, discovery-only anchors for broad Belgian document metadata.

No mirror or model calls. All mentions originate from the exact authorized
Word region passed by the signed route. Neither source text nor titles from a
private draft are sent back to callers, published, or written to an index.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import Literal

from application.litigation.legal_discovery_catalog import CatalogQuery, normalize_article_identifier

Language = Literal["fr", "nl"]
_SUFFIX = "bis|ter|quater|quinquies|sexies|septies|octies|novies|decies"
_SEGMENT = rf"(?:[0-9]{{1,6}}(?:er|ste|[ \t]?(?:{_SUFFIX}))?|[A-Z]{{1,8}})"
_ARTICLE = rf"(?:unique|enig|{_SEGMENT}(?:[.:/-]{_SEGMENT})*)"
_WS = r"[ \t\u00a0]+"
_PREFIX = rf"(?<![\w.])(?P<prefix>Article|Artikel|Art\.){_WS}(?P<article>{_ARTICLE})(?![\w.:/-])"
_NUMAC = r"(?P<numac>[0-9]{4}[0-9A-Za-z][0-9]{5})(?![\w])"
_NUMAC_MARKER = re.compile(r"^[ \t\u00a0]*(?:[,(][ \t\u00a0]*)?NUMAC\b", re.IGNORECASE)
_NUMAC_SUFFIX = re.compile(
    rf"^[ \t\u00a0]*(?:,[ \t\u00a0]*)?(?P<paren>\()?[ \t\u00a0]*NUMAC\b(?:[ \t\u00a0]*[:#][ \t\u00a0]*|[ \t\u00a0]+){_NUMAC}(?(paren)\))",
    re.IGNORECASE,
)
_DIRECT_NUMAC = re.compile(_PREFIX + _NUMAC_SUFFIX.pattern.removeprefix("^"), re.IGNORECASE)
_CONNECTORS = {
    "fr": r"(?:de[ \t]+la|de[ \t]+l['’]|du|de)(?:[ \t\u00a0]*)",
    "nl": r"(?:van(?:[ \t]+(?:de|het))?)(?:[ \t\u00a0]*)",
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
        "Code de droit économique": "belgium:code-economique",
        "CDE": "belgium:code-economique",
        "Code pénal 2024": "belgium:code-penal-2024",
        "Code pénal social": "belgium:code-penal-social",
        "Code de droit international privé": "belgium:code-international-prive",
        "Code du bien-être au travail 2017": "belgium:code-bien-etre-travail",
        "Code pénal": "belgium:code-penal-unspecified",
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
        "Wetboek van economisch recht": "belgium:code-economique",
        "WER": "belgium:code-economique",
        "Strafwetboek 2024": "belgium:code-penal-2024",
        "Sociaal Strafwetboek": "belgium:code-penal-social",
        "Wetboek van internationaal privaatrecht": "belgium:code-international-prive",
        "Codex over het welzijn op het werk 2017": "belgium:code-bien-etre-travail",
        "Strafwetboek": "belgium:code-penal-unspecified",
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
    "fr": ("Code belge de la Navigation", "Code électoral"),
    "nl": ("Belgisch Scheepvaartwetboek", "Kieswetboek"),
}


@dataclass(frozen=True)
class CatalogMention:
    start: int
    end: int
    article: str
    language: Language
    query: CatalogQuery | None


def _prefix_language(prefix: str, language: Language) -> bool:
    return prefix.casefold() in {"art.", "article" if language == "fr" else "artikel"}


def _article(token: str) -> str | None:
    try:
        return normalize_article_identifier(token)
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


def _dated_pattern(language: Language) -> re.Pattern[str]:
    connector = _CONNECTORS[language]
    kinds = "|".join(re.escape(k) for k in sorted(_TYPES[language], key=len, reverse=True))
    return re.compile(
        _PREFIX + _WS + connector
        + rf"(?P<kind>{kinds}){_WS}(?:du|van){_WS}"
        + _date_pattern(language),
        re.IGNORECASE,
    )


def _title_pattern(language: Language) -> re.Pattern[str]:
    connector = _CONNECTORS[language]
    # Quote delimiters are matched in pairs. A title never crosses a Word
    # paragraph; no nearby title or free-form statement can become the query.
    quotes = r'(?:«(?P<guillemet>[^«»\r\n]{1,1024})»|“(?P<curly>[^“”\r\n]{1,1024})”|"(?P<straight>[^"\r\n]{1,1024})")'
    kinds = "|".join(re.escape(k) for k in sorted(_TYPES[language], key=len, reverse=True))
    return re.compile(_PREFIX + _WS + connector + rf"(?:(?:{kinds}){_WS})?" + quotes, re.IGNORECASE)


def _code_pattern(language: Language) -> re.Pattern[str]:
    titles = "|".join(re.escape(t) for t in sorted((*_CODE_ACTS[language], *_CODE_TITLES[language]), key=len, reverse=True))
    # The same explicitly language-bound aliases can appear after a connector
    # or as a bare code citation. Prefix language still must agree.
    return re.compile(_PREFIX + _WS + rf"(?:{_CONNECTORS[language]})?(?P<title>{titles})(?![\w])", re.IGNORECASE)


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
    r"(?:[«“\"]|(?:loi|décret|decret|ordonnance|wet|decreet|ordonnantie|code|wetboek)"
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


def _formal_title(text: str, hit: re.Match[str]) -> tuple[str | None, int]:
    """Bound a formal title to the same sentence, retaining its terminal dot.

    A suffix that accidentally includes explanatory prose will not match the
    catalog's exact title key; it must never be dropped to make a date unique.
    """
    tail = text[hit.end():hit.end() + 1024].split("\n", 1)[0]
    if not _FORMAL_TITLE_CUE.match(tail):
        return None, hit.end()
    dot = tail.find(".")
    semicolon = tail.find(";")
    # Keep a formal terminal period because publisher titles can include it.
    if dot >= 0 and (semicolon < 0 or dot < semicolon):
        end = hit.end() + dot + 1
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
    return text[hit.start("kind"):end].strip(), end



def catalog_mentions(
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
    for hit in _DIRECT_NUMAC.finditer(text):
        prefix = hit["prefix"].casefold()
        if prefix == "art.":
            continue
        direct_lang: Language = "fr" if prefix == "article" else "nl"
        article = _article(hit["article"])
        if article is None:
            continue
        query: CatalogQuery | None = None
        if (not foreign_qualified(text, hit.end()) and
                not _ADJACENT_TITLE_SELECTOR.match(text[hit.end():hit.end() + 100])):
            try:
                query = CatalogQuery(language=direct_lang, article=article,
                                     numac=hit["numac"].upper(),
                                     requested_date=requested_date(text, hit.end()))
            except ValueError:
                pass  # An unsupported locator stays visibly unresolved.
        yield CatalogMention(hit.start(), hit.end(), article, direct_lang, query)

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
                formal_title, identity_end = (_formal_title(text, hit) if identity == "dated-type"
                                              else (None, hit.end()))
                numac, end, valid = explicit_numac_suffix(text, identity_end)
                query = None
                trailing_selector = bool(_ADJACENT_TITLE_SELECTOR.match(text[end:end + 100])
                                         or _TRAILING_RANGE.match(text[end:end + 100]))
                if (valid and not trailing_selector and not foreign_qualified(text, hit.end())
                        and not foreign_qualified(text, end)):
                    try:
                        if identity == "quoted-title":
                            title = hit["guillemet"] or hit["curly"] or hit["straight"]
                            query = CatalogQuery(language=lang, article=article,
                                                 title=title, numac=numac,
                                                 requested_date=requested_date(text, end))
                        elif identity == "dated-type":
                            signed = _date(hit, lang)
                            if signed is not None:
                                kind, region = _TYPES[lang][hit["kind"].casefold()]
                                query = CatalogQuery(
                                    language=lang, article=article, numac=numac,
                                    signature_date=signed, document_type=kind, region=region, title=formal_title,
                                    requested_date=requested_date(text, end),
                                )
                        else:
                            title = hit["title"]
                            act = next((identity for alias, identity in _CODE_ACTS[lang].items()
                                        if alias.casefold() == title.casefold()), None)
                            query = CatalogQuery(language=lang, article=article, act=act,
                                                 title=title if act is None else None, numac=numac,
                                                 requested_date=requested_date(text, end))
                    except ValueError:
                        query = None
                yield CatalogMention(hit.start(), end, article, lang, query)
