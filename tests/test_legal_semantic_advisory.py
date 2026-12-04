from __future__ import annotations

import pytest

from application.litigation.legal_semantic_advisory import burden_modality_advisory

_FR = (
    "Le juge peut, dans des circonstances exceptionnelles, désigner la partie qui supporte "
    "la charge de prouver, après examen des conditions."
)
_NL = (
    "De rechter kan in uitzonderlijke omstandigheden bepalen wie de bewijslast draagt, "
    "nadat de toepasselijke voorwaarden zijn onderzocht."
)


@pytest.mark.parametrize(
    ("text", "source", "expected"),
    [
        (
            "Le défaut de relevé renverse automatiquement la charge de la preuve en vertu de l’article 8.4 du Code civil.",
            _FR,
            True,
        ),
        (
            "Le juge peut exceptionnellement aménager la charge de la preuve en vertu de l’article 8.4 du Code civil.",
            _FR,
            False,
        ),
        (
            "Le défaut de relevé ne renverse pas automatiquement la charge de la preuve (article 8.4 du Code civil).",
            _FR,
            False,
        ),
        (
            "La partie adverse prétend que le défaut renverse automatiquement la charge de la preuve (article 8.4 du Code civil).",
            _FR,
            False,
        ),
        (
            "De bewijslast wordt automatisch omgekeerd op grond van artikel 8.4 van het Burgerlijk Wetboek.",
            _NL,
            True,
        ),
        (
            "De rechter kan de bewijslast in uitzonderlijke omstandigheden omkeren (artikel 8.4 van het Burgerlijk Wetboek).",
            _NL,
            False,
        ),
        (
            "De bewijslast wordt niet automatisch omgekeerd (artikel 8.4 van het Burgerlijk Wetboek).",
            _NL,
            False,
        ),
        (
            "Le délai court automatiquement si la charge de la preuve est inversée (article 8.4 du Code civil).",
            _FR,
            False,
        ),
        (
            "Le défaut de relevé renverse automatiquement la charge de la preuve (article 8.4 du Code civil).",
            "Le juge peut exceptionnellement écarter une pièce.",
            False,
        ),
    ],
)
def test_advisory_points_at_both_exact_passages(text: str, source: str, expected: bool) -> None:
    document = "Titre\n" + text
    start = (
        document.lower().index("article 8.4")
        if "article 8.4" in document.lower()
        else document.index("artikel 8.4")
    )
    source_text = "Article 8.4\n" + source
    advisory = burden_modality_advisory(
        document,
        start=start,
        end=start + 11,
        article_text=source_text,
    )
    assert (advisory is not None) is expected
    if advisory is not None:
        assert advisory["disposition"] == "possible_overstatement"
        assert document[advisory["draft_start"] : advisory["draft_end"]] == advisory["draft_passage"]
        assert source_text[advisory["source_start"] : advisory["source_end"]] == advisory["source_passage"]
