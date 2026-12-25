"""Curated extension of the pinned LawCodex instrument-identity manifest.

Every identifier/directory pair below was observed in BOTH language trees of
cbfb9da3336b0360cd663b8aadecefabd950ef4e. Category membership alone is not
identity: enactments, notices and old codes can share a directory. This lookup
only groups discovery candidates, not editions or applicable law.
"""
from __future__ import annotations

from application.litigation.legal_discovery_lawcodex import FileIdentity, file_identity

_MODERN = {
    "2022A32057": 1,
    "2022A30600": 2,  # Book 2, title 3 only; not a claim of full Book 2.
    "2020A20347": 3,
    "2022B30600": 4,
    "2022A32058": 5,
    "2024A01600": 6,
    "2026A05775": 7,
    "2019A12168": 8,
    "2025A05089": 9,
}
_SINGLE = (
    ("fr/codes/code-de-droit-economique", "nl/wetboeken/wetboek-van-economisch-recht", "2013A11134", "belgium:code-economique"),
    ("fr/codes/code-des-societes-et-des-associations", "nl/wetboeken/wetboek-van-vennootschappen-en-verenigingen", "2019A40586", "belgium:code-societes-associations"),
    ("fr/constitution", "nl/grondwet", "1994021048", "belgium:constitution"),
    ("fr/codes/code-de-la-nationalite-belge", "nl/wetboeken/wetboek-van-de-belgische-nationaliteit", "1984900065", "belgium:code-nationalite"),
    ("fr/codes/code-penal", "nl/wetboeken/strafwetboek", "2024A02052", "belgium:code-penal-2024"),
    ("fr/codes/code-penal-social", "nl/wetboeken/sociaal-strafwetboek", "2010A09589", "belgium:code-penal-social"),
    ("fr/codes/code-de-droit-international-prive", "nl/wetboeken/wetboek-van-internationaal-privaatrecht", "2004009511", "belgium:code-international-prive"),
    ("fr/codes/code-du-bien-etre-au-travail", "nl/wetboeken/codex-over-het-welzijn-op-het-werk", "2017A10461", "belgium:code-bien-etre-travail"),
)
_PROCEDURE = {
    "1808111701": "book-1",
    "1808111901": "book-2-title-1",
    "1808120950": "book-2-title-2",
    "1808121050": "book-2-title-3",
    "1808121250": "book-2-title-4",
    "1808121450": "book-2-titles-5-6",
    "1808121650": "book-2-title-7",
    "1878041750": "preliminary-title",
}


def canonical_code_identity(path: str, numac: str) -> FileIdentity | None:
    """Return a pinned known grouping only when folder and filename both bind.

    Call after frontmatter/path/language/NUMAC validation in the importer. The
    filename guard is repeated because this mapping is also independently tested.
    """
    folder, sep, filename = path.rpartition("/")
    language = folder.split("/", 1)[0]
    if (not sep or language not in ("fr", "nl") or not filename.endswith(".md")
            or filename.partition("-")[0].upper() != numac):
        return None
    if folder in ("fr/codes/code-civil", "nl/wetboeken/burgerlijk-wetboek") and numac in _MODERN:
        return FileIdentity("belgium:code-civil", f"book-{_MODERN[numac]}", language, numac)
    if folder in ("fr/codes/code-d-instruction-criminelle", "nl/wetboeken/wetboek-van-strafvordering") and numac in _PROCEDURE:
        return FileIdentity("belgium:code-instruction-criminelle", _PROCEDURE[numac], language, numac)
    for fr, nl, expected, act in _SINGLE:
        if folder in (fr, nl) and numac == expected:
            return FileIdentity(act, None, language, numac)
    return file_identity(path)
