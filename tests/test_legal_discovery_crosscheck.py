"""Synthetic parser/safety tests, not live-source coverage or legal review."""
from __future__ import annotations

import hashlib
from dataclasses import asdict, replace

import pytest

from application.litigation.legal_discovery_crosscheck import (
    MIRROR_PINS,
    CrosscheckError,
    Mirror,
    crosscheck_markers,
)

HYPERED: Mirror = "hypered/iterata-md"
LEGALIZE: Mirror = "legalize-dev/legalize-be"
OPENJUSTICE: Mirror = "openjusticebe/be_laws_fr"
NUMAC = "1967101052"
LOCATOR = "https://www.ejustice.just.fgov.be/eli/loi/1967/10/10/1967101052/justel"
PATH = "texts/1967/10/1967101052.md"
MARKER = "PRIVATE_SYNTHETIC_MARKER_NOT_RETAINED"


def _hypered(body: str, *, url: str = LOCATOR) -> bytes:
    return f"---\nurl: {url}\ndate: 1967-10-10\nnumber: {NUMAC}\npublication: 1967-10-31\n---\n{body}\n".encode()


def test_hypered_exact_markers_and_first_article_normalization() -> None:
    blob = _hypered(f"**Article 1er.** {MARKER}\n\n**Art. 32quater/1.** Another sample")
    for key in ("1", "1er", "32quater/1"):
        result = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], PATH, blob,
                                    numac=NUMAC, article=key, language="fr")
        assert result.status == "MARKER_PRESENT"
        assert result.exact_markers == 1
        assert not result.verified and result.edition == "NOT_ESTABLISHED"
        assert result.blob_sha256 == hashlib.sha256(blob).hexdigest()
        assert result.locator == LOCATOR
        assert MARKER not in str(asdict(result))


@pytest.mark.parametrize("body,expected", [
    ("A sample mentions Article 42 in a sentence.", "MARKER_NOT_FOUND"),
    ("**Art. 420.** Example", "MARKER_NOT_FOUND"),
    ("**Art. 42 Région wallonne.** Example", "MARKER_NOT_FOUND"),
    ("```md\n**Art. 42.** Example\n```", "MARKER_NOT_FOUND"),
    ("<!--\n**Art. 42.** Example\n-->", "MARKER_NOT_FOUND"),
    ("**Art. 42.**\n\n## Heading", "EMPTY_MARKER"),
    ("**Art. 42.**\n\n`Abrogé par fixture`", "REPEALED_MARKER"),
    ("**Art. 42.** (Abrogé par fixture)", "REPEALED_MARKER"),
    ("**Art. 42.** Sample\n\n**Art. 42.** Other sample", "MARKER_AMBIGUOUS"),
    ("**Art. 42.** Sample\n\n**Art. 42 Région wallonne.** Variant", "MARKER_PRESENT"),
])
def test_hypered_marker_outcomes(body: str, expected: str) -> None:
    result = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], PATH, _hypered(body),
                                numac=NUMAC, article="42", language="fr")
    assert result.status == expected


def test_legalize_metadata_heading_and_out_of_order_records() -> None:
    blob = (f'---\nidentifier: "{NUMAC}"\nlanguage: "fr"\nsource: "{LOCATOR}"\n---\n'
            "##### Article 42.\n\nArtificial example.\n\n##### Article 1er.\n\nExample\n").encode()
    result = crosscheck_markers(LEGALIZE, MIRROR_PINS[LEGALIZE], f"be/{NUMAC}.md", blob,
                                numac=NUMAC, article="1", language="fr")
    assert result.status == "MARKER_PRESENT"
    assert result.article == "1"
    assert result.edition == "NOT_ESTABLISHED" and result.verified is False


def test_legalize_inline_heading_body_from_observed_format() -> None:
    blob = (f'---\nidentifier: "{NUMAC}"\nlanguage: "fr"\nsource: "{LOCATOR}"\n---\n'
            "##### Article 37. Inline synthetic example.\n\n##### Article 37/1. Another example.\n").encode()
    for key in ("37", "37/1"):
        result = crosscheck_markers(LEGALIZE, MIRROR_PINS[LEGALIZE], f"be/{NUMAC}.md", blob,
                                    numac=NUMAC, article=key, language="fr")
        assert result.status == "MARKER_PRESENT"
        assert result.exact_markers == 1


def test_openjustice_legacy_http_and_inline_marker_is_metadata_only() -> None:
    numac = "1804032151"
    path = "1804/loi-03-09-1807-fra-fictive-title-1804032151.md"
    url = f"http://www.ejustice.just.fgov.be/eli/loi/1804/03/21/{numac}/justel"
    blob = f"---\nlang: fra\nnumber: {numac}\nurl: {url}\n---\n**Art. 516.** {MARKER}\n".encode()
    result = crosscheck_markers(OPENJUSTICE, MIRROR_PINS[OPENJUSTICE], path, blob,
                                numac=numac, article="516", language="fr")
    assert result.status == "MARKER_PRESENT"
    assert result.locator == url
    assert result.edition == "NOT_ESTABLISHED" and not result.verified
    assert MARKER not in str(asdict(result))


def test_no_language_fallback_even_if_french_blob_supplied() -> None:
    result = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], PATH, _hypered("**Art. 1.** Example"),
                                numac=NUMAC, article="1", language="nl")
    assert result.status == "LANGUAGE_UNSUPPORTED"
    assert result.path is None and result.blob_sha256 is None and result.locator is None
    with pytest.raises(CrosscheckError, match="crosscheck_cannot_establish_edition_or_verification"):
        replace(result, verified=True)  # type: ignore[arg-type]


def test_constitution_locator_is_not_normalized_to_a_law() -> None:
    numac = "1994021048"
    url = f"https://www.ejustice.just.fgov.be/eli/constitution/1994/02/17/{numac}/justel"
    blob = f"---\nurl: {url}\ndate: 1994-02-17\nnumber: {numac}\n---\n**Art. 1.** Fictional test\n".encode()
    result = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], f"texts/1994/02/{numac}.md", blob,
                                numac=numac, article="1", language="fr")
    assert result.status == "MARKER_PRESENT" and result.locator == url
    result = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], f"texts/1994/02/{numac}.md",
                                blob.replace(b"/constitution/", b"/loi/"),
                                numac=numac, article="1", language="fr")
    assert result.status == "SOURCE_REJECTED"


def test_wrong_numac_and_path_are_not_replaced_by_enactment() -> None:
    result = crosscheck_markers(LEGALIZE, MIRROR_PINS[LEGALIZE], "be/2022032058.md", b"anything",
                                numac="2022A32058", article="5.1", language="fr")
    assert result.status == "SOURCE_REJECTED" and result.path is None
    result = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], "../../private.txt", b"anything",
                                numac=NUMAC, article="1", language="fr")
    assert result.reason == "unexpected_mirror_path"
    assert result.path is None and result.blob_sha256 is None


@pytest.mark.parametrize("url", [
    "https://other.invalid/eli/loi/1967/10/10/1967101052/justel",
    "https://www.ejustice.just.fgov.be/eli/wet/1967/10/10/1967101052/justel",
    LOCATOR.replace("1967101052", "1967101055"),
    LOCATOR + "?dangerous=true",
    LOCATOR.replace("https://", "http://"),
])
def test_locator_identity_and_scheme_guard(url: str) -> None:
    result = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], PATH,
                                _hypered("**Art. 1.** Example", url=url),
                                numac=NUMAC, article="1", language="fr")
    assert result.status == "SOURCE_REJECTED" and result.locator is None


def test_missing_and_bad_bytes_are_not_law_not_found() -> None:
    missing = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], PATH, None,
                                 numac=NUMAC, article="1", language="fr")
    assert missing.status == "FILE_UNAVAILABLE"
    invalid = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], PATH, b"\x80",
                                 numac=NUMAC, article="1", language="fr")
    assert invalid.status == "SOURCE_REJECTED"
    assert invalid.reason == "source_not_utf8"


def test_pin_and_metadata_duplicate_fail_closed() -> None:
    with pytest.raises(CrosscheckError, match="unapproved_source_or_commit_pin"):
        crosscheck_markers(HYPERED, "0" * 40, PATH, None,
                           numac=NUMAC, article="1", language="fr")
    duplicate = _hypered("**Art. 1.** Example").replace(b"---\nurl:", b"---\nurl: duplicate:\nurl:", 1)
    result = crosscheck_markers(HYPERED, MIRROR_PINS[HYPERED], PATH, duplicate,
                                numac=NUMAC, article="1", language="fr")
    assert result.reason == "duplicate_metadata_key"
