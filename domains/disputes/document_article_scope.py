"""Document scope named by a draft; no inference about authority or legal effect."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from domains.disputes.statute_parser import extract_anchored_statute_citations

Instrument = Literal["contract", "internal_rules"]
_H = r"[^\S\r\n]"
_NUM = r"[1-9][0-9]{0,3}(?:[./][0-9]{1,3})*(?:bis|ter|quater)?"
_ART = re.compile(rf"(?<!\w)(?:articles?|artikels?|art\.){_H}+(?P<n>{_NUM})(?![\w/]|\.[0-9])", re.I)
_CONTRACT = re.compile(rf"^{_H}+(?:du{_H}+(?:présent{_H}+)?(?:contrat|bail)|"
                       rf"van{_H}+(?:de{_H}+(?:raam|huur)?overeenkomst|het{_H}+(?:raam|huur)?contract))\b", re.I)
_INTERNAL = re.compile(rf"^{_H}+(?:du{_H}+(?:présent{_H}+)?règlement{_H}+(?:intérieur|de{_H}+travail)|"
                       rf"van{_H}+het{_H}+(?:huishoudelijk{_H}+reglement|arbeidsreglement))\b", re.I)
_OTHER_OWNER = re.compile(rf"^{_H}+(?:de|du|des|d['’]|van|uit)\b", re.I)
# The document *owns* the cited article. "The contract refers to Article N" alone
# is not sufficient: the reference may point to a statute, standard, or other source.
_FR_OWNS = re.compile(rf"\b(?:le|ce|ledit){_H}+(?:contrat|bail){_H}+(?:cite|vise|mentionne|"
                      rf"renvoie{_H}+à|prévoit{_H}+[àa]){_H}+(?:son{_H}+|ses{_H}+)\Z", re.I)
_NL_OWNS = re.compile(rf"\b(?:het|dit|de|deze){_H}+(?:contract|(?:raam|huur)?overeenkomst){_H}+"
                      rf"(?:verwijst{_H}+naar|vermeldt|citeert){_H}+(?:zijn|haar){_H}+(?:eigen{_H}+)?\Z", re.I)


@dataclass(frozen=True)
class DocumentArticle:
    start: int
    end: int
    article: str
    instrument: Instrument


def explicit_document_articles(text: str) -> list[DocumentArticle]:
    """Route only explicit document references. A statutory parse wins at the same offset."""
    hits: list[DocumentArticle] = []
    for m in _ART.finditer(text):
        number = m["n"].lower()
        if len(number) > 64:  # Outside the declared locator format; do not fail the whole dossier.
            continue
        suffix = text[m.end():m.end()+128]
        prefix = text[max(0, m.start()-128):m.start()]
        possessive = (_FR_OWNS.search(prefix) or _NL_OWNS.search(prefix)) and not _OTHER_OWNER.match(suffix)
        if _CONTRACT.match(suffix):
            hits.append(DocumentArticle(m.start(), m.end(), number, "contract"))
        elif _INTERNAL.match(suffix):
            # Internal rules can be public or private; the drafter's label does not decide.
            hits.append(DocumentArticle(m.start(), m.end(), number, "internal_rules"))
        elif possessive:
            hits.append(DocumentArticle(m.start(), m.end(), number, "contract"))
    if not hits:
        return hits
    known = {cite.span.start for cite in extract_anchored_statute_citations(text)}
    return [h for h in hits if h.start not in known]


# Only the first heading of a uniquely bound quote, not every mention inside it.
_HEADING = re.compile(rf"(?:article|artikel|art\.){_H}+(?P<n>{_NUM})(?:\.|:){_H}+(?=\S)", re.I)


def echoed_heading(text: str, quote: re.Match[str], article: str) -> int | None:
    start, end = next(quote.span(i) for i in range(1, len(quote.groups())+1) if quote.start(i) >= 0)
    heading = _HEADING.match(text, start, end)
    if heading and heading["n"].casefold() == article.casefold():
        return heading.start()
    return None
