from __future__ import annotations

import pytest

from application.litigation.legal_semantic_advisory import burden_modality_advisory, quoted_scope_advisory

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


@pytest.mark.parametrize(
    ("quote", "claim", "expected"),
    [
        ("Le juge peut prolonger le délai.", "Il en résulte que le juge doit prolonger le délai.",
         "quoted_permission_as_obligation_v1"),
        ("De rechter kan de termijn verlengen.", "Daaruit volgt dat de rechter de termijn moet verlengen.",
         "quoted_permission_as_obligation_v1"),
        ("De rechter kan de termijn verlengen.", "Daaruit volgt dat de rechter moet de termijn verlengen.", None),
        ("Le juge peut prolonger le délai si les pièces sont indisponibles.",
         "Il en résulte que le juge peut prolonger le délai.", "quoted_condition_omitted_v1"),
        ("De rechter kan de termijn verlengen als de stukken ontbreken.",
         "Daaruit volgt dat de rechter de termijn kan verlengen.", "quoted_condition_omitted_v1"),
        ("Le juge peut prolonger le délai, sauf si le jugement est définitif.",
         "Il en résulte que le juge peut prolonger le délai.", "quoted_condition_omitted_v1"),
        ("Le juge peut prolonger le délai si les pièces sont indisponibles.",
         "Il en résulte que le juge peut prolonger le délai si les pièces sont indisponibles.", None),
        ("Le juge peut prolonger le délai si les pièces sont indisponibles.",
         "Il en résulte que le juge doit prolonger le délai si une partie est malade.", None),
        ("Le juge peut prolonger le délai.", "Il en résulte que la juridiction doit prolonger le délai.", None),
        ("Le juge peut prolonger le délai.", "Il en résulte que le juge doit suspendre le délai.", None),
        ("Le juge peut prolonger le délai.", "Il en résulte que le juge ne doit pas prolonger le délai.", None),
        ("Le juge peut prolonger le délai.", "La partie adverse soutient que le juge doit prolonger le délai.", None),
        ("Le juge doit prolonger le délai si les pièces sont indisponibles.",
         "Il en résulte que le juge peut prolonger le délai.", None),
    ],
)
def test_quoted_scope_needs_same_actor_and_action(quote: str, claim: str, expected: str | None) -> None:
    citation = "Article 8.5 du Code civil"
    draft = f"Titre\n{citation} : «{quote}»\n{claim}\nSuite."
    article = f"Article 8.5. {quote}"
    start = len("Titre\n")
    lead = quoted_scope_advisory(draft, start=start, end=start + len(citation), article_text=article, quote=quote)
    if expected is None:
        assert lead is None
        return
    assert lead is not None and lead["rule_id"] == expected
    assert lead["disposition"] == "possible_overstatement"
    assert draft[lead["draft_start"]:lead["draft_end"]] == claim
    assert article[lead["source_start"]:lead["source_end"]] == quote
    assert quoted_scope_advisory(
        draft, start=start, end=start + len(citation), article_text=article + quote, quote=quote,
    ) is None


@pytest.mark.parametrize(("quote", "claim", "exception"), [
    ("Le juge peut prolonger le délai.", "Il en résulte que le juge peut prolonger le délai.",
     "Cette règle ne s’applique pas si le jugement est définitif."),
    ("De rechter kan de termijn verlengen.", "Daaruit volgt dat de rechter de termijn kan verlengen.",
     "Deze regel geldt niet indien het vonnis definitief is."),
])
def test_exact_quote_omits_explicit_adjacent_exception(quote: str, claim: str, exception: str) -> None:
    citation = "Article 8.5 du Code civil"
    draft = f"{citation} : «{quote}»\n{claim}"
    article = f"Art. 8.5. {quote} {exception}"
    lead = quoted_scope_advisory(draft, start=0, end=len(citation), article_text=article, quote=quote)
    assert lead is not None
    assert lead["rule_id"] == "quoted_condition_omitted_v1"
    assert lead["source_passage"] == f"{quote} {exception}"
    assert article[lead["source_start"]:lead["source_end"]] == lead["source_passage"]
    split_exception = exception.replace(' si ', ' si \n').replace(' indien ', ' indien \n')
    for ambiguous_source in (
        f"{quote}\n\n{exception}",
        f"{quote} Autre règle. {exception}",
        f"Introduction : {quote} {exception}",
        f"{quote} {split_exception}",
    ):
        assert quoted_scope_advisory(
            draft, start=0, end=len(citation), article_text=ambiguous_source, quote=quote,
        ) is None
