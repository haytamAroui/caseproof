"""Narrow FR/NL milestone wording cues on one identifier-matched passage.

An earlier event in an exhibit does not disprove a later event in a pleading.
These patterns identify exactly that evidentiary gap, never adjudicate it.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

MilestoneGap = Literal["signature_not_shown", "delivery_not_shown", "payment_not_shown"]
_ID = r"(?P<id>[a-z]{2,12}-[0-9]{2,8}(?:-[0-9]{1,8})?)"
_TAIL = r"\.?\Z"

# Whole statements only. Do not silently drop a condition, quotation, negation,
# disputed attribution, party name or second identifier to force a match.
_NAMED: tuple[tuple[tuple[str, ...], str, str, str, MilestoneGap, str], ...] = (
    (("l['\u2019]avenant", "le contrat"), _ID, "a ete signe", "a ete envoye pour signature", "signature_not_shown",
     "(?:le fournisseur|le client) a signe {object}"),
    (("het contract", "de overeenkomst"), _ID, "(?:werd|is) ondertekend",
     "(?:werd|is) ter ondertekening verzonden", "signature_not_shown",
     "(?:de leverancier|de klant) heeft {object} ondertekend"),
    (("le colis", "la commande"), _ID, "a ete livr(?:e|ee)", "a ete expedie(?:e)?", "delivery_not_shown", "le transporteur a livre {object}"),
    (("het pakket", "de bestelling"), _ID, "(?:werd|is) geleverd", "(?:werd|is) verzonden",
     "delivery_not_shown", "de vervoerder heeft {object} geleverd"),
    (("la facture",), _ID, "a ete payee", "a ete envoyee", "payment_not_shown", "(?:le client|le debiteur) a paye {object}"),
    (("de factuur",), _ID, "(?:werd|is) betaald", "(?:werd|is) verzonden", "payment_not_shown",
     "(?:de klant|de schuldenaar) heeft {object} betaald"),
)


def _pattern(subject: tuple[str, ...], identity: str, event: str, *, claim: bool) -> re.Pattern[str]:
    # The canonical scope matcher already requires the identifier. A simple
    # trailing signer is allowed on the claim side only; the cue does not
    # identify or certify a signer. All other suffixes are deliberately out.
    tail = r"(?: par (?:le fournisseur|le client))?" if claim and event == "a ete signe" else ""
    return re.compile(r"(?P<subject>" + "|".join(subject) + r") " + identity + " " + event + tail + _TAIL)


_RULES: tuple[tuple[re.Pattern[str], re.Pattern[str], MilestoneGap], ...] = tuple(
    (asserted, _pattern(subject, ident, earlier, claim=False), label)
    for subject, ident, complete, earlier, label, active in _NAMED
    for asserted in (
        _pattern(subject, ident, complete, claim=True),
        re.compile(active.format(object=r"(?P<subject>" + "|".join(subject) + r") " + ident) + _TAIL),
    )
)


def _normalized(text: str) -> str:
    return " ".join(
        "".join(ch for ch in unicodedata.normalize("NFD", text.casefold().replace("\u2019", "'")) if not unicodedata.combining(ch)).split()
    )


def compare_exhibit_milestone(claim: str, passage: str) -> MilestoneGap | None:
    if not 0 < len(claim) <= 1200 or not 0 < len(passage) <= 600:
        return None
    claim_text, passage_text = _normalized(claim), _normalized(passage)
    for claimed, reported, gap in _RULES:
        left, right = claimed.fullmatch(claim_text), reported.fullmatch(passage_text)
        if left is not None and right is not None and left.group("subject", "id") == right.group("subject", "id"):
            return gap
    return None  # not checked; not evidence of support or agreement
