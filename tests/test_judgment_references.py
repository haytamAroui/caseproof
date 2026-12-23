from __future__ import annotations

from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from typing import cast

import pytest

from application.data_rights import RightsPolicy
from application.litigation.judgment_references import (
    Citation,
    Copy,
    Identity,
    JudgmentEvidence,
    Language,
    Material,
    Operation,
    Region,
    digest,
    draft_citation_anchored,
    ecli_candidate,
    open_original_from_report,
    review_judgment,
)
from infrastructure.legal_sources.juportal import ManualJudgmentRepository

FIXTURES = Path(__file__).parent / "fixtures" / "be_judgment_review"
ECLI = "ECLI:BE:DEMO:2026:ARR.20260512.01"
MATTER = "fictional-client"
WHEN = date(2026, 5, 12)


def source(language: Language = "fr") -> tuple[Copy, Material]:
    # Text fixtures physically contain a form-feed and two pages. No real court record.
    raw = (FIXTURES / f"{language}.txt").read_bytes()
    pages = tuple(raw.decode().split("\f"))
    h = pages[0].splitlines()
    text = pages[1]
    h_region = Region(1, 0, len(pages[0]), "identity_header")
    regions = [h_region]
    pos = 0
    for role, par, line in zip(
        ["headnote", "party_submission", "court_text", "court_text"],
        ["1", "2", "3", "4"],
        text.splitlines(keepends=True),
        strict=True,
    ):
        regions.append(Region(2, pos, pos + len(line), role, par))
        pos += len(line)
    identity = Identity(h[1], WHEN, h[3], language, h[2], h[4], h[5])
    return (
        Copy(
            MATTER,
            "selected-" + language,
            digest(raw),
            "selected_court_copy",
            identity,
            "court-copy:demo-" + language,
            "text/plain",
            "pseudonymised",
            "readable",
            "fixture-permission",
            "fixture-review",
            tuple(digest(p.encode()) for p in pages),
            tuple(regions),
        ),
        Material(raw, pages),
    )


class Harness:
    def __init__(self, copy: Copy, material: Material) -> None:
        self.rows = [copy]
        self.data = {copy.copy_id: material}
        self.signed = True
        self.process, self.export = True, True
        self.policy_exists = True
        self.reads: list[Operation] = []
        self.after_list = False

        def signed(m: str, i: str, sha: str) -> bool:
            return self.signed and m == MATTER

        def pol(m: str, i: str, sha: str) -> RightsPolicy | None:
            return (
                RightsPolicy(1, "review", {"process": self.process, "export": self.export})
                if self.policy_exists
                else None
            )

        def read(m: str, i: str, sha: str, op: Operation) -> Material | None:
            self.reads.append(op)
            if self.after_list or not signed(m, i, sha):
                return None
            return self.data.get(i)

        self.repo = ManualJudgmentRepository(
            list_for_signed_matter=lambda m: self.rows, can_read=signed, rights=pol, read_authorized=read
        )


def query(c: Copy, text: str | None = None, **kw: object) -> Citation:
    q = Citation("draft", c.identity.language, ecli=c.identity.ecli, court=c.identity.court, quotation=text)
    q = replace(q, **kw)
    raw = f"{q.court or ''}, {q.decision_date or ''}, {q.docket or ''}; {q.ecli or ''}; § 3."
    return replace(q, raw=raw)


@pytest.mark.parametrize(("language", "word", "wrong"), [("fr", "payé", "impayé"), ("nl", "betaald", "onbetaald")])
def test_original_draft_requires_whole_quoted_word_but_ignores_later_citation(language, word, wrong):
    q = Citation(ECLI, language, ecli=ECLI, quotation=word)
    assert not draft_citation_anchored(ECLI + ": " + wrong, q)
    assert draft_citation_anchored(ECLI + ": " + word + ". Voir ECLI:BE:DEMO:2026:OTHER.", q)
    assert not draft_citation_anchored(ECLI + ".999", replace(q, quotation=None))


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_scoped_wording_is_not_a_legal_opinion(language: Language) -> None:
    c, m = source(language)
    h = Harness(c, m)
    expected = m.pages[1].splitlines()[2]
    q = query(c, expected, physical_page=2, paragraph="3")
    result = review_judgment(h.repo, MATTER, q)
    assert result.identity == "matched_selected_copy" and result.wording == "matches_court_wording_only"
    assert result.raw_citation == q.raw and result.source_sha256 == digest(m.original)
    assert result.page == 2 and result.paragraph == "3" and result.excerpt.strip() == expected
    assert result.match_start is not None and m.pages[1][result.match_start : result.match_end] == expected
    assert result.holding == "lawyer_review_required" and result.later_treatment == "not_assessed"


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_headnote_and_party_arguments_cannot_speak_for_court(language: Language) -> None:
    c, m = source(language)
    h = Harness(c, m)
    for idx in [0, 1]:
        assert (
            review_judgment(h.repo, MATTER, query(c, m.pages[1].splitlines()[idx])).wording
            == "matches_non_court_text_only"
        )
    assert (
        review_judgment(h.repo, MATTER, query(c, "La Cour corrige.", paragraph="99")).wording
        == "locator_not_reviewed"
    )
    # Real text on a different physical page is not verified at the supplied locator.
    assert (
        review_judgment(h.repo, MATTER, query(c, m.pages[1].splitlines()[2], physical_page=1)).wording
        == "locator_not_reviewed"
    )


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_false_quote_and_anonymisation_never_fuzzy_match(language: Language) -> None:
    c, m = source(language)
    h = Harness(c, m)
    for false in [m.pages[1].splitlines()[-1].replace("[A]", "Dupont"), m.pages[1].splitlines()[2] + " D."]:
        o = review_judgment(h.repo, MATTER, query(c, false))
        assert o.wording == "not_found_in_reviewed_regions" and o.excerpt is None


def test_unique_triple_multiple_copies_ambiguity_and_explicit_selection() -> None:
    c, m = source()
    h = Harness(c, m)
    q = query(c, ecli=None, decision_date=WHEN, docket=c.identity.docket)
    assert review_judgment(h.repo, MATTER, q).identity == "matched_selected_copy"
    other = replace(c, copy_id="second", identity=replace(c.identity, docket="other"))
    h.rows.append(other)
    assert review_judgment(h.repo, MATTER, q).identity == "matched_selected_copy"
    assert review_judgment(h.repo, MATTER, replace(q, docket=None)).identity == "identity_incomplete"
    # Same ECLI + same day, two selected editions; no silent first result.
    assert review_judgment(h.repo, MATTER, query(c)).identity == "ambiguous_select_copy"
    assert review_judgment(h.repo, MATTER, query(c), copy_id=c.copy_id).identity == "matched_selected_copy"
    assert (
        review_judgment(h.repo, MATTER, query(c, court="other"), copy_id=c.copy_id).identity
        == "citation_metadata_conflict"
    )
    h.rows.append(c)
    assert review_judgment(h.repo, MATTER, q).identity == "ambiguous_select_copy"
    assert open_original_from_report(h.repo, MATTER, c.copy_id, c.sha256) is None


def test_missing_wrong_language_or_identifier_does_not_claim_nonexistence() -> None:
    c, m = source()
    h = Harness(c, m)
    for q in [query(c, ecli=ECLI.replace("2026:", "2025:")), query(c, language="nl")]:
        result = review_judgment(h.repo, MATTER, q)
        assert result.identity == "not_in_permitted_selection" and not h.reads
    assert review_judgment(h.repo, MATTER, query(c, ecli="prefix:" + ECLI)).identity == "invalid_ecli"
    assert ecli_candidate(ECLI.lower()) == ECLI
    assert ecli_candidate("ECLI:NL:NOT:2026:1") is None


@pytest.mark.parametrize(
    "state,expected", [("withdrawn", "copy_withdrawn"), ("unreadable", "copy_unreadable")]
)
def test_unavailable_copy_has_no_download_or_positive_coverage(state: str, expected: str) -> None:
    c, m = source()
    c = replace(c, state=state)
    h = Harness(c, m)
    result = review_judgment(h.repo, MATTER, query(c))
    assert result.identity == expected and not result.excerpt and not h.reads
    assert open_original_from_report(h.repo, MATTER, c.copy_id, c.sha256) is None


def test_revoke_rechecks_on_old_report_and_does_not_open_across_matters() -> None:
    c, m = source()
    h = Harness(c, m)
    q = query(c, m.pages[1].splitlines()[2])
    old = review_judgment(h.repo, MATTER, q)
    assert open_original_from_report(h.repo, MATTER, old.copy_id, old.source_sha256) == m.original
    assert review_judgment(h.repo, MATTER, q, export_excerpt=True).excerpt
    n = len(h.reads)
    h.export = False
    assert open_original_from_report(h.repo, MATTER, c.copy_id, c.sha256) is None
    assert not review_judgment(h.repo, MATTER, q, export_excerpt=True).excerpt and len(h.reads) == n
    assert review_judgment(h.repo, "different", q).identity == "not_in_permitted_selection"
    assert open_original_from_report(h.repo, "different", c.copy_id, c.sha256) is None and len(h.reads) == n
    h.process = False
    assert review_judgment(h.repo, MATTER, q).identity == "not_in_permitted_selection" and len(h.reads) == n


@pytest.mark.parametrize(
    "cause",
    [
        "changed_original",
        "changed_page",
        "no_review",
        "wrong_date",
        "other_docket",
        "no_basis",
        "overlap",
        "public_uri_with_query",
        "prosecutor_opinion",
    ],
)
def test_read_back_binds_metadata_role_to_the_selected_version(cause: str) -> None:
    c, m = source()
    if cause == "changed_original":
        m = replace(m, original=b"not the selected bytes")
    elif cause == "changed_page":
        m = replace(m, pages=(m.pages[0], m.pages[1] + "!"))
    elif cause == "no_review":
        c = replace(c, review_ref=" ")
    elif cause == "wrong_date":
        c = replace(c, identity=replace(c.identity, decision_date=date(2026, 4, 12)))
    elif cause == "other_docket":
        c = replace(c, identity=replace(c.identity, docket=c.identity.docket[:-1]))
    elif cause == "no_basis":
        c = replace(c, access_basis_ref="")
    elif cause == "overlap":
        c = replace(c, regions=(*c.regions, c.regions[2]))
    elif cause == "public_uri_with_query":
        c = replace(
            c, source="selected_juportal_copy", source_locator=f"https://juportal.be/content/{ECLI}?q=private"
        )
    else:
        c = replace(c, identity=replace(c.identity, ecli=ECLI.replace("ARR.", "CONC.")))
    h = Harness(c, m)
    result = review_judgment(h.repo, MATTER, query(c))
    assert result.identity == "copy_or_metadata_unverified" and result.excerpt is None


def test_final_storage_denial_abstains_and_receipt_has_no_body() -> None:
    c, m = source()
    h = Harness(c, m)
    h.after_list = True
    obs = review_judgment(h.repo, MATTER, query(c))
    assert obs == JudgmentEvidence(identity="source_access_unavailable")
    assert ECLI not in str(asdict(obs))
    h.after_list = False
    h.signed = False
    assert h.repo.open(MATTER, c, cast(Operation, "force")) is None
    assert open_original_from_report(h.repo, MATTER, c.copy_id, c.sha256) is None


def test_original_citation_must_actually_contain_selected_ecli_or_full_triple() -> None:
    c, m = source()
    h = Harness(c, m)
    q = query(c)
    for raw in [
        "See a completely different judgment.",
        ECLI.replace("2026:", "2025:"),
        ECLI + "-not-a-real-suffix",
        ECLI + "; " + ECLI,
    ]:
        assert review_judgment(h.repo, MATTER, replace(q, raw=raw)).identity == "invalid_ecli"
    q = replace(q, ecli=None, raw="(" + ECLI.lower() + ").")
    assert review_judgment(h.repo, MATTER, q).raw_citation == q.raw
    q = replace(q, raw="Only 1 April 1999.", decision_date=WHEN, docket=c.identity.docket)
    assert review_judgment(h.repo, MATTER, q).identity == "identity_incomplete"


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_real_local_pdf_page_projection_grounds_selected_quote(language: Language) -> None:
    from io import BytesIO

    from pypdf import PdfReader
    from reportlab.pdfgen.canvas import Canvas

    from application.litigation.judgment_evidence_view import PinnedJudgmentRow, judgment_section

    c, m = source(language)
    buffer = BytesIO()
    canvas = Canvas(buffer)
    for page in m.pages:
        pos = canvas.beginText(40, 780)
        for line in page.splitlines():
            pos.textLine(line)
        canvas.drawText(pos)
        canvas.showPage()
    canvas.save()
    original = buffer.getvalue()
    pages = tuple(page.extract_text() for page in PdfReader(BytesIO(original)).pages)
    # The PDF bytes above physically encode the same paragraphs. Blank lines at the
    # bottom are not content; the approved per-page digest is for the actual extracted bytes.
    assert [p.splitlines() for p in pages] == [p.splitlines() for p in m.pages]
    c = replace(
        c,
        media_type="application/pdf",
        sha256=digest(original),
        page_sha256=tuple(digest(p.encode()) for p in pages),
        source="selected_juportal_copy",
        source_locator=f"https://juportal.be/content/{ECLI}",
    )
    h = Harness(c, Material(original, pages))
    q = query(c, pages[1].splitlines()[2], physical_page=2, paragraph="3")
    row = PinnedJudgmentRow(q, c.copy_id, c.sha256)
    result = judgment_section(h.repo, MATTER, (row,), export=False)
    assert result["rows"][0]["wording"] == "matches_court_wording_only"
    assert result["rows"][0]["source_sha256"] == digest(original)
    assert open_original_from_report(h.repo, MATTER, c.copy_id, c.sha256) == original
    assert (
        judgment_section(h.repo, MATTER, (replace(row, source_sha256="0" * 64),), export=True)["rows"][0][
            "identity"
        ]
        == "snapshot_changed"
    )
    h.export = False
    limited = judgment_section(h.repo, MATTER, (row,), export=True)
    assert limited["rows"][0]["excerpt"] is None and ECLI not in str(limited)
    assert open_original_from_report(h.repo, MATTER, c.copy_id, c.sha256) is None


def test_repeated_court_passage_needs_a_narrower_locator() -> None:
    c, m = source()
    line = m.pages[1].splitlines(keepends=True)[-1]
    raw = m.original + b"\n" + line.encode()
    pages = tuple(raw.decode().split("\f"))
    start = pages[1].rfind(line)
    duplicate = Region(2, start, start + len(line), "court_text", "5")
    c = replace(
        c,
        sha256=digest(raw),
        page_sha256=tuple(digest(p.encode()) for p in pages),
        regions=(*c.regions, duplicate),
    )
    h = Harness(c, Material(raw, pages))
    q = query(c, line.strip())
    assert review_judgment(h.repo, MATTER, q).wording == "ambiguous_passage"
    assert review_judgment(h.repo, MATTER, replace(q, paragraph="5")).wording == "matches_court_wording_only"


@pytest.mark.parametrize("language,substring", [("fr", "onstate"), ("nl", "torting")])
def test_suffix_of_a_different_word_never_matches(language: Language, substring: str) -> None:
    c, m = source(language)
    h = Harness(c, m)
    assert substring in m.pages[1].splitlines()[2]
    assert review_judgment(h.repo, MATTER, query(c, substring)).wording == "not_found_in_reviewed_regions"
