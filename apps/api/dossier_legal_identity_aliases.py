"""Finite, language-bound selectors for discovery, never for legal authority.

Check the full instrument before accepting a statutory nickname. These are
identifiers, not text, editions, or reviewed historical bindings. Titles below
are pinned catalogue metadata (LawCodex cbfb9da3); a different title, date or
missing article cannot be ignored to produce a candidate.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Language = Literal["fr", "nl"]


@dataclass(frozen=True)
class InstrumentSelector:
    numac: str
    document_type: str
    signature_date: str
    # The tax instrument is not in this mirror: never fill it in from commentary.
    title: str | None


_LABOUR_NL = InstrumentSelector(
    "1978070303", "act", "1978-07-03", "Wet betreffende de arbeidsovereenkomsten.",
)
_COUNCIL_FR = InstrumentSelector(
    "1973011250", "act", "1973-01-12", "LOIS COORDONNEES SUR LE CONSEIL D'ETAT.",
)
_TAX = InstrumentSelector("1992041050", "act", "1992-04-10", None)

# A genuinely exact quoted suffix can locate the act even when the mirror
# includes an editorial annotation in the title. Never strip arbitrary text
# from publisher titles, use startswith(), or choose by article availability.
_INTERNE_FR = InstrumentSelector(
    "2014009316", "act", "2014-05-05",
    "Loi relative à l'internement [...] <Intitulé modifié par L 2016-05-04/03 , art. 143, 005; En vigueur : 23-05-2016>",
)
_INTERNE_NL = InstrumentSelector(
    "2014009316", "act", "2014-05-05",
    "Wet betreffende de internering [...] <Opschrift gewijzigd bij W 2016-05-04/03 , art. 143, 005; Inwerkingtreding : 23-05-2016>",
)

WRAPPERS = (("‘", "’"), ("«", "»"), ("“", "”"), ('"', '"'), ("'", "'"))


def key(value: str) -> str:
    """Only case, whitespace, and the two conventional apostrophes in aliases."""
    return " ".join(value.casefold().replace("’", "'").split())


def _council_aliases() -> tuple[str, ...]:
    forms: list[str] = []
    for ap in ("'", "’"):
        suffix = f"sur le Conseil d{ap}État"
        forms.append(f"lois coordonnées {suffix}")
        for left, right in WRAPPERS:
            forms.append(f"lois coordonnées {left}{suffix}{right}")
    return tuple(forms)


ALIASES: dict[Language, dict[str, InstrumentSelector]] = {
    "fr": {
        **dict.fromkeys(_council_aliases(), _COUNCIL_FR),
        **dict.fromkeys(("CIR 92", "CIR 1992", "CIR’92", "CIR'92",
                         "Code des impôts sur les revenus 1992"), _TAX),
    },
    "nl": {
        **dict.fromkeys(("Arbeidsovereenkomstenwet",), _LABOUR_NL),
        **dict.fromkeys(("WIB 92", "WIB 1992", "WIB’92", "WIB'92",
                         "Wetboek van de inkomstenbelastingen 1992"), _TAX),
    },
}
_NAMED = {lang: {key(k): v for k, v in forms.items()} for lang, forms in ALIASES.items()}


def named_selector(language: Language, title: str) -> InstrumentSelector | None:
    return _NAMED[language].get(key(title))


_ANNOTATED = {
    ("fr", "act", "2014-05-05", key("Loi relative à l'internement")): _INTERNE_FR,
    ("nl", "act", "2014-05-05", key("Wet betreffende de internering")): _INTERNE_NL,
}


def annotated_selector(
    language: Language, document_type: str, signature_date: str, title: str,
) -> InstrumentSelector | None:
    return _ANNOTATED.get((language, document_type, signature_date, key(title)))
