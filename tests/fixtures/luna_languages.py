"""Blind synthetic counterparts for the protected signed-browser handoff.

The draft alleges 30 days. The cited invoice shows only an amount, not a term.
These strings are fixture data, never classifier or authorization inputs.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class FixtureLanguage:
    reference: str
    paragraphs: tuple[str, ...]
    inventory: str
    invoice: tuple[str, str]
    receipt: tuple[str, str, str]
    inventory_label: str


_FIXTURES = {
    "nl": FixtureLanguage(
        "Stuk 1",
        ("Zie Stuk 1, PDF p. 1. De overeenkomst geeft een betalingstermijn van dertig dagen.",
         "Zie Stuk 2, gedrukte p. 7.", "Zie Stuk 1, bundel p. 12.", "Zie Stuk 3, PDF p. 1.",
         "Zie Stuk 9, PDF p. 1.", "Zie Stuk 4, PDF p. 1.", "Zie Stuk 1, PDF p. 99.", "Zie Stuk 1, p. 1."),
        "Stuk 1 factuur\nStuk 2 ontvangstbewijs\nStuk 3 ontbrekend document\nStuk 4 onduidelijke identiteit\n",
        ("STUK 1 - SYNTHETISCHE FACTUUR", "Bedrag: 1250 EUR. PDF-pagina 1."),
        ("STUK 2 - ONTVANGSTBEWIJS", "ONTVANGEN: 1250 EUR", "GEDRUKTE PAGINA 7"),
        "stuk",
    ),
    "fr": FixtureLanguage(
        "Pièce 1",
        ("Voir Pièce 1, PDF p. 1. Le contrat accorde un délai de paiement de trente jours.",
         "Voir Pièce 2, imprimée p. 7.", "Voir Pièce 1, liasse p. 12.", "Voir Pièce 3, PDF p. 1.",
         "Voir Pièce 9, PDF p. 1.", "Voir Pièce 4, PDF p. 1.", "Voir Pièce 1, PDF p. 99.", "Voir Pièce 1, p. 1."),
        "Pièce 1 facture\nPièce 2 reçu\nPièce 3 document manquant\nPièce 4 identité incertaine\n",
        ("PIÈCE 1 - FACTURE FICTIVE", "Montant : 1250 EUR. Page PDF 1."),
        ("PIÈCE 2 - REÇU", "MONTANT REÇU : 1250 EUR", "PAGE IMPRIMÉE 7"),
        "piece",
    ),
}


def fixture_language(code: str) -> FixtureLanguage:
    if code not in _FIXTURES:
        raise ValueError("HANDOFF_UNSUPPORTED_FIXTURE_LANGUAGE")
    return _FIXTURES[code]
