from __future__ import annotations

import pytest

from application.litigation.exhibit_milestone_gap import compare_exhibit_milestone


@pytest.mark.parametrize(("claim", "passage", "flag"), [
    ("Le contrat CT-2026-041 a \u00e9t\u00e9 sign\u00e9 par le fournisseur.",
     "Le contrat CT-2026-041 a ete envoye pour signature.", "signature_not_shown"),
    ("Het contract CT-2026-041 werd ondertekend.",
     "Het contract CT-2026-041 werd ter ondertekening verzonden.", "signature_not_shown"),
    ("La commande BC-2026-041 a \u00e9t\u00e9 livr\u00e9e.",
     "La commande BC-2026-041 a \u00e9t\u00e9 exp\u00e9di\u00e9e.", "delivery_not_shown"),
    ("De bestelling BC-2026-041 is geleverd.",
     "De bestelling BC-2026-041 is verzonden.", "delivery_not_shown"),
    ("La facture FA-2026-041 a \u00e9t\u00e9 pay\u00e9e.",
     "La facture FA-2026-041 a \u00e9t\u00e9 envoy\u00e9e.", "payment_not_shown"),
    ("De factuur FA-2026-041 is betaald.",
     "De factuur FA-2026-041 is verzonden.", "payment_not_shown"),
    ("Le fournisseur a signé le contrat CT-2026-041.",
     "Le contrat CT-2026-041 a été envoyé pour signature.", "signature_not_shown"),
    ("De leverancier heeft de overeenkomst CT-2026-041 ondertekend.",
     "De overeenkomst CT-2026-041 werd ter ondertekening verzonden.", "signature_not_shown"),
    ("Le transporteur a livré la commande BC-2026-041.",
     "La commande BC-2026-041 a été expédiée.", "delivery_not_shown"),
    ("De vervoerder heeft de bestelling BC-2026-041 geleverd.",
     "De bestelling BC-2026-041 is verzonden.", "delivery_not_shown"),
    ("Le débiteur a payé la facture FA-2026-041.",
     "La facture FA-2026-041 a été envoyée.", "payment_not_shown"),
    ("De klant heeft de factuur FA-2026-041 betaald.",
     "De factuur FA-2026-041 werd verzonden.", "payment_not_shown"),
])
def test_exact_same_object_and_id_has_only_a_wording_gap(claim: str, passage: str, flag: str) -> None:
    assert compare_exhibit_milestone(claim, passage) == flag
    assert compare_exhibit_milestone(claim, claim) is None
    assert compare_exhibit_milestone(passage, claim) is None
    assert compare_exhibit_milestone(claim, passage.replace("041", "042")) is None
    assert compare_exhibit_milestone(claim, f"{passage} {claim}") is None
    assert compare_exhibit_milestone(f"Si {claim}", passage) is None
    assert compare_exhibit_milestone(claim, f"On conteste que {passage}") is None
    assert compare_exhibit_milestone(f"La partie adverse prétend : {claim}", passage) is None


def test_abstain_when_same_id_is_not_the_same_named_object() -> None:
    assert compare_exhibit_milestone(
        "De overeenkomst CT-2026-041 werd ondertekend.",
        "Het contract CT-2026-041 werd ter ondertekening verzonden.",
    ) is None
    assert compare_exhibit_milestone(
        "De factuur FA-2026-041 is niet betaald.", "De factuur FA-2026-041 is verzonden.",
    ) is None
