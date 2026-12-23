"""Local verification against a permitted, selected copy (not a general Belgian case-law citator).

The catalog and reviewed page/role index are trusted, digest-bound inputs from the host.
A citation in a draft cannot provide its own catalog, source or rights.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal, Protocol

from application.litigation.quote_matching import quote_occurrences

Operation = Literal["inspect", "export_excerpt", "export_original"]
Role = Literal["identity_header", "court_text", "headnote", "editorial_summary", "party_submission"]
Language = Literal["fr", "nl"]
Roles = {"identity_header", "court_text", "headnote", "editorial_summary", "party_submission"}
SHA = re.compile(r"[0-9a-f]{64}")
ECLI = re.compile(r"ECLI:BE:([A-Z0-9]{1,7}):([0-9]{4}):([A-Z0-9]+(?:\.[A-Z0-9]+)*)", re.ASCII | re.I)
MAX_BYTES = 16 * 1024 * 1024
MAX_TEXT = 2_500_000


def ecli_candidate(raw: str) -> str | None:
    """Parse ONE identifier, without altering the untouched raw citation in the view."""
    if len(raw) > 500:
        return None
    match = ECLI.fullmatch(raw.strip())
    if not match or len(match[3]) > 25:
        return None
    return match[0].upper()


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class Identity:
    court: str
    decision_date: date
    docket: str
    language: Language
    date_in_header: str  # reviewed original FR/NL spelling (or ISO)
    ecli: str | None = None
    chamber: str | None = None


@dataclass(frozen=True)
class Region:
    """Half-open physical-page character range, indexed in a reviewed copy, not a draft."""

    page: int
    start: int
    end: int
    role: Role
    paragraph: str | None = None


@dataclass(frozen=True)
class Copy:
    matter_id: str
    copy_id: str
    sha256: str
    source: Literal["selected_juportal_copy", "selected_court_copy"]
    identity: Identity
    source_locator: str
    media_type: Literal["text/plain", "application/pdf"]
    redaction: Literal["pseudonymised", "not_redacted", "unknown"]
    state: Literal["readable", "unreadable", "withdrawn"]
    access_basis_ref: str
    review_ref: str
    page_sha256: tuple[str, ...]
    regions: tuple[Region, ...]


@dataclass(frozen=True)
class Material:
    original: bytes
    pages: tuple[str, ...]


class SelectedCopies(Protocol):
    def visible(self, matter_id: str) -> Sequence[Copy]: ...
    def open(self, matter_id: str, selected: Copy, operation: Operation) -> Material | None: ...


@dataclass(frozen=True)
class Citation:
    raw: str
    language: Language
    ecli: str | None = None
    court: str | None = None
    decision_date: date | None = None
    docket: str | None = None
    chamber: str | None = None
    quotation: str | None = None
    physical_page: int | None = None
    paragraph: str | None = None


_ECLI_TOKEN = re.compile(r"(?<![A-Z0-9:])ECLI:[A-Z0-9:.]*", re.ASCII | re.I)


def _literal_eclis(text: str, *, before: int) -> tuple[str, ...] | None:
    """Read complete Word tokens, even if a reviewed span ends inside one."""
    ids: list[str] = []
    for m in _ECLI_TOKEN.finditer(text):
        if m.start() >= before:
            break
        if m.end() < len(text) and (text[m.end()].isalnum() or text[m.end()] in "_/-"
                                    or unicodedata.category(text[m.end()]).startswith("M")):
            return None
        raw = m[0].rstrip(".")
        if raw.endswith(":") and (m.end() == len(text) or text[m.end()].isspace() or text[m.end()] in "«“\""):
            raw = raw[:-1]  # punctuation introducing quoted words, not another identifier segment
        code = ecli_candidate(raw)
        if code is None or ids:
            return None  # no guessing which authority owns the passage
        ids.append(code)
    return tuple(ids)


def draft_citation_anchored(paragraph: str, q: Citation) -> bool:
    """Tie an operator selection to the actual paragraph, not a prefix of another ECLI."""
    if not q.raw or not paragraph.startswith(q.raw):
        return False
    before = len(q.raw)
    if q.quotation:
        start = paragraph.find(q.quotation)
        if start < 0:
            return False
        before = max(before, start)
        stop = start + len(q.quotation)
        if (start > 0 and q.quotation[0].isalnum() and paragraph[start - 1].isalnum()) or (
            stop < len(paragraph) and q.quotation[-1].isalnum() and paragraph[stop].isalnum()
        ):
            return False
    expected = _literal_eclis(q.raw, before=len(q.raw))
    return expected is not None and _literal_eclis(paragraph, before=before) == expected


@dataclass(frozen=True)
class JudgmentEvidence:
    identity: str = "not_checked"
    wording: str = "not_checked"
    coverage: str = "selected_permitted_copies_only"
    citation_identity: Identity | None = None
    source_kind: str | None = None
    source_locator: str | None = None
    copy_id: str | None = None
    source_sha256: str | None = None
    raw_citation: str | None = None
    page: int | None = None
    paragraph: str | None = None
    excerpt: str | None = None
    match_start: int | None = None  # raw character offsets on the physical page
    match_end: int | None = None
    redaction: str | None = None
    holding: str = "lawyer_review_required"
    later_treatment: str = "not_assessed"


_MONTHS = {
    "fr": "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split(),
    "nl": "januari februari maart april mei juni juli augustus september oktober november december".split(),
}


def _header_date(text: str, language: Language) -> date | None:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    plain = "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))
    match = re.fullmatch(r"([0-9]{1,2})(?:er)? ([a-z]+) ([0-9]{4})", plain)
    if not match:
        return None
    try:
        return date(int(match[3]), _MONTHS[language].index(match[2]) + 1, int(match[1]))
    except ValueError:
        return None


def _valid_locator(copy: Copy) -> bool:
    if copy.source == "selected_juportal_copy":
        code = ecli_candidate(copy.identity.ecli or "")
        return code is not None and copy.source_locator == f"https://juportal.be/content/{code}"
    return (
        copy.source == "selected_court_copy"
        and re.fullmatch(r"court-copy:[A-Za-z0-9_-]{1,80}", copy.source_locator) is not None
    )


def _identity_fields_ok(identity: Identity) -> bool:
    values = (identity.court, identity.date_in_header, identity.docket)
    if not all(isinstance(s, str) and 0 < len(s.strip()) <= 200 for s in values):
        return False
    if identity.language not in ("fr", "nl") or (
        identity.chamber is not None and not identity.chamber.strip()
    ):
        return False
    if _header_date(identity.date_in_header, identity.language) != identity.decision_date:
        return False
    if identity.ecli is not None:
        code = ecli_candidate(identity.ecli)
        if not code or code.split(":")[3] != str(identity.decision_date.year):
            return False
        # The Belgian ECLI scheme also identifies prosecutors' opinions. Not a judgment.
        if code.split(":")[-1].startswith("CONC."):
            return False
    return True


def _validated(copy: Copy, data: Material) -> bool:
    if (
        not _identity_fields_ok(copy.identity)
        or not copy.review_ref.strip()
        or not copy.access_basis_ref.strip()
        or not _valid_locator(copy)
        or copy.redaction not in ("pseudonymised", "not_redacted", "unknown")
        or not SHA.fullmatch(copy.sha256)
        or not data.original
        or len(data.original) > MAX_BYTES
        or len(data.pages) not in range(1, 1501)
        or sum(map(len, data.pages)) > MAX_TEXT
        or len(copy.regions) > 15_000
        or digest(data.original) != copy.sha256
    ):
        return False
    if copy.media_type == "text/plain":
        try:
            if tuple(data.original.decode("utf-8").split("\f")) != data.pages:
                return False
        except UnicodeError:
            return False
    elif copy.media_type != "application/pdf" or not data.original.startswith(b"%PDF-"):
        return False
    if tuple(digest(p.encode()) for p in data.pages) != copy.page_sha256:
        return False
    ends: dict[int, int] = {}
    headers: list[str] = []
    for r in sorted(copy.regions, key=lambda a: (a.page, a.start)):
        if (
            r.role not in Roles
            or type(r.page) is not int
            or r.page not in range(1, len(data.pages) + 1)
            or type(r.start) is not int
            or type(r.end) is not int
            or not ends.get(r.page, 0) <= r.start < r.end <= len(data.pages[r.page - 1])
        ):
            return False
        ends[r.page] = r.end
        if r.role == "identity_header":
            headers.append(data.pages[r.page - 1][r.start : r.end])
    # Each value must be an entire header field, not a substring or a mention in submissions.
    values = {s.strip() for h in headers for s in h.splitlines()}
    i = copy.identity
    return all(v in values for v in (i.court, i.date_in_header, i.docket, i.chamber, i.ecli) if v)


def _select(q: Citation, visible: Sequence[Copy], copy_id: str | None) -> tuple[str, Copy | None]:
    candidates = [s for s in visible if s.identity.language == q.language]
    if q.ecli is not None:
        code = ecli_candidate(q.ecli)
        if not code:
            return "invalid_ecli", None
        candidates = [s for s in candidates if s.identity.ecli and ecli_candidate(s.identity.ecli) == code]
    elif not (q.court and q.decision_date and q.docket):
        return "identity_incomplete", None
    else:
        candidates = [
            s
            for s in candidates
            if (s.identity.court, s.identity.decision_date, s.identity.docket)
            == (q.court, q.decision_date, q.docket)
        ]
    if copy_id is not None:
        candidates = [s for s in candidates if s.copy_id == copy_id]
    if not candidates:
        return "not_in_permitted_selection", None
    if len(candidates) != 1:
        return "ambiguous_select_copy", None
    c = candidates[0]
    if not all(
        v is None or v == actual
        for v, actual in (
            (q.court, c.identity.court),
            (q.decision_date, c.identity.decision_date),
            (q.docket, c.identity.docket),
            (q.chamber, c.identity.chamber),
        )
    ):
        return "citation_metadata_conflict", None
    return "candidate", c


def review_judgment(
    repo: SelectedCopies,
    matter_id: str,
    q: Citation,
    *,
    copy_id: str | None = None,
    export_excerpt: bool = False,
    expected_sha: str | None = None,
) -> JudgmentEvidence:
    """Rebuild this section on every view/export. No private contents in a stale receipt."""
    if (
        not q.raw.strip()
        or len(q.raw) > 1200
        or q.language not in ("fr", "nl")
        or q.quotation is not None
        and not 1 <= len(q.quotation.strip()) <= 4096
        or q.physical_page is not None
        and (type(q.physical_page) is not int or q.physical_page < 1)
    ):
        return JudgmentEvidence(identity="invalid_reference")
    # Resolve only the ECLI present in this exact displayed citation; a separately
    # supplied candidate must agree. Keep the original text/case/punctuation intact.
    codes = _literal_eclis(q.raw, before=len(q.raw))
    if codes is None:
        return JudgmentEvidence(identity="invalid_ecli")
    if codes:
        if q.ecli is not None and codes[0] != ecli_candidate(q.ecli):
            return JudgmentEvidence(identity="invalid_ecli")
        q = replace(q, ecli=codes[0])
    elif q.ecli is not None:
        return JudgmentEvidence(identity="invalid_ecli")
    elif q.court and q.decision_date and q.docket:
        if not (q.court in q.raw and q.docket in q.raw):
            return JudgmentEvidence(identity="identity_incomplete")
        dates = re.findall(
            r"(?<![0-9])(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}(?:er)? [^\W\d_]+ [0-9]{4})(?![0-9])", q.raw
        )
        if q.decision_date not in {_header_date(v, q.language) for v in dates}:
            return JudgmentEvidence(identity="identity_incomplete")
    status, c = _select(q, [s for s in repo.visible(matter_id) if s.matter_id == matter_id], copy_id)
    if c is None:
        return JudgmentEvidence(identity=status)
    if expected_sha is not None and c.sha256 != expected_sha:
        return JudgmentEvidence(identity="snapshot_changed")
    if c.state != "readable":
        return JudgmentEvidence(identity="copy_withdrawn" if c.state == "withdrawn" else "copy_unreadable")
    data = repo.open(matter_id, c, "export_excerpt" if export_excerpt else "inspect")
    if data is None:
        return JudgmentEvidence(identity="source_access_unavailable")
    if not _validated(c, data):
        return JudgmentEvidence(identity="copy_or_metadata_unverified")
    base = JudgmentEvidence(
        identity="matched_selected_copy",
        citation_identity=c.identity,
        source_kind=c.source,
        source_locator=c.source_locator,
        copy_id=c.copy_id,
        source_sha256=c.sha256,
        raw_citation=q.raw,
        redaction=c.redaction,
    )
    if q.quotation is None:
        return base
    scoped = [
        r
        for r in c.regions
        if r.role != "identity_header"
        and (q.physical_page is None or r.page == q.physical_page)
        and (q.paragraph is None or r.paragraph == q.paragraph)
    ]
    if not scoped:
        return replace(base, wording="locator_not_reviewed")
    hits: list[tuple[Region, int, int]] = []
    other = False
    for r in scoped:
        text = data.pages[r.page - 1][r.start : r.end]
        # A substring inside a different word is not a faithful quoted word
        # (e.g. FR payé/impayé; NL betaald/onbetaald).
        matches = [
            (lo, hi)
            for lo, hi in quote_occurrences(text, q.quotation)
            if not (lo and text[lo - 1].isalnum() and text[lo].isalnum())
            and not (hi < len(text) and text[hi - 1].isalnum() and text[hi].isalnum())
        ]
        if matches and r.role != "court_text":
            other = True
        elif matches:
            hits.extend((r, r.start + lo, r.start + hi) for lo, hi in matches)
        if len(hits) > 1:
            return replace(base, wording="ambiguous_passage")
    if not hits:
        return replace(
            base, wording="matches_non_court_text_only" if other else "not_found_in_reviewed_regions"
        )
    r, lo, hi = hits[0]
    excerpt = data.pages[r.page - 1][max(r.start, lo - 90) : min(r.end, hi + 90)]
    return replace(
        base,
        wording="matches_court_wording_only",
        page=r.page,
        paragraph=r.paragraph,
        match_start=lo,
        match_end=hi,
        excerpt=excerpt,
    )


def open_original_from_report(
    repo: SelectedCopies, matter_id: str, copy_id: str, expected_sha: str
) -> bytes | None:
    """Protected download entry point: receipt is a locator, not a capability."""
    matches = [
        c
        for c in repo.visible(matter_id)
        if c.matter_id == matter_id and c.copy_id == copy_id and c.sha256 == expected_sha
    ]
    if len(matches) != 1 or matches[0].state != "readable":
        return None
    material = repo.open(matter_id, matches[0], "export_original")
    return material.original if material and _validated(matches[0], material) else None
