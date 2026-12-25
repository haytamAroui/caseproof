from application.litigation.legal_discovery_code_identities import canonical_code_identity


def test_exact_civil_new_books_and_distinct_enactments() -> None:
    for numac, article_book in (("2022A32057", 1), ("2022A30600", 2), ("2020A20347", 3), ("2022B30600", 4), ("2022A32058", 5), ("2024A01600", 6), ("2026A05775", 7), ("2019A12168", 8), ("2025A05089", 9)):
        for folder in ("fr/codes/code-civil", "nl/wetboeken/burgerlijk-wetboek"):
            result = canonical_code_identity(f"{folder}/{numac.lower()}-title.md", numac)
            assert result is not None
            assert result.act == "belgium:code-civil"
            assert result.subdivision == f"book-{article_book}"
    assert canonical_code_identity("fr/codes/code-civil/2022032058-enactment.md", "2022032058") is None


def test_known_code_is_not_guessed_from_directory() -> None:
    folder = "nl/wetboeken/wetboek-van-economisch-recht"
    result = canonical_code_identity(f"{folder}/2013a11134-code.md", "2013A11134")
    assert result is not None and result.act == "belgium:code-economique"
    assert canonical_code_identity(f"{folder}/2013a11134-code.md", "2013A11135") is None
    assert canonical_code_identity(f"{folder}/2019015675-notice.md", "2019015675") is None
    assert canonical_code_identity("fr/lois/2013/2013a11134-code.md", "2013A11134") is None


def test_old_civil_and_judicial_split_stay_distinct() -> None:
    old = canonical_code_identity("fr/codes/code-civil/1804032150-old.md", "1804032150")
    judicial = canonical_code_identity("fr/codes/code-judiciaire/1967101055-part.md", "1967101055")
    assert old is not None and old.act == "belgium:old-code-civil"
    assert judicial is not None and judicial.subdivision == "part-4"
    assert canonical_code_identity("fr/codes/code-judiciaire/1967101058-annex.md", "1967101058") is None


def test_criminal_code_has_explicit_version_and_procedure_separate() -> None:
    criminal = canonical_code_identity("fr/codes/code-penal/2024a02052-code.md", "2024A02052")
    procedure = canonical_code_identity("nl/wetboeken/wetboek-van-strafvordering/1878041750-title.md", "1878041750")
    assert criminal is not None and criminal.act == "belgium:code-penal-2024"
    assert procedure is not None and procedure.subdivision == "preliminary-title"
    assert canonical_code_identity("fr/codes/code-penal/1867060850-old.md", "1867060850") is None
