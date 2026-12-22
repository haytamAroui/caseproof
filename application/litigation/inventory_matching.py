"""Deterministic advisory matching between preserved inventory and exhibit PDFs.

Candidate suggestions never confirm exhibit identity or page ranges. Explicit
human confirmation remains the sole authority for identity and page bindings.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from application.capacity_envelope import MAX_EXHIBITS, MAX_PDF_PAGES, MAX_TOTAL_DOSSIER_PAGES
from domains.disputes.reference_detection import detect_exhibit_references

_GENERIC_TOKENS = frozenset({
    "annexe",
    "bijlage",
    "bundel",
    "bundle",
    "copie",
    "copy",
    "deel",
    "doc",
    "document",
    "dossier",
    "exhibit",
    "exhibits",
    "file",
    "kopie",
    "liasse",
    "part",
    "partie",
    "pdf",
    "piece",
    "pieces",
    "scan",
    "stuk",
    "stukken",
    "tome",
    "vol",
})

_BUNDLE_RANGE_RE = re.compile(
    r"(?:^|[\s_.-])(?:pieces?|stukken|bundel|bundle|liasse)[\s_.-]*(\d{1,4})"
    r"[\s_.-]*(?:-|–|—|tot|to|au|a|t/m)[\s_.-]*(\d{1,4})(?=$|[\s_.-])",
    re.I,
)
_EXPLICIT_NUMBER_RE = re.compile(
    r"(?:^|[\s_.-])(pieces?|stuk(?:ken)?|p|s)[\s_.-]*0*(\d{1,4}(?:bis|ter)?)(?=$|[\s_.-]|(?:part|partie|deel|vol|tome))",
    re.I,
)
_LEADING_NUMBER_RE = re.compile(r"^0*(\d{1,4}(?:bis|ter)?)(?=[\s_.-])", re.I)
_PART_SUFFIX_RE = re.compile(r"(?:^|[\s_.-])(?:part|partie|deel|vol|tome)[\s_.-]*0*(\d{1,2})(?=$|[\s_.-])", re.I)
_WORD_TOKEN_RE = re.compile(r"[a-z0-9]{4,}")
_MAX_DESCRIPTION_CHARS = 240


class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SuggestedBinding(_Contract):
    source_version_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    part_order: int = Field(default=1, ge=1, le=MAX_EXHIBITS)
    pdf_page_start: int | None = Field(default=None, ge=1, le=MAX_PDF_PAGES)
    pdf_page_end: int | None = Field(default=None, ge=1, le=MAX_PDF_PAGES)


class InventoryMatchCandidate(_Contract):
    label: Literal["stuk", "piece"]
    number: str = Field(pattern=r"^\d{1,4}(?:bis|ter)?$")
    inventory_description: str = Field(max_length=_MAX_DESCRIPTION_CHARS)
    match_kind: Literal[
        "single_pdf",
        "multi_exhibit_bundle_candidate",
        "multi_pdf_exhibit_candidate",
        "ambiguous",
        "unmatched",
    ]
    confidence: Literal["high", "medium", "low"]
    basis: str = Field(max_length=120)
    suggested_bindings: list[SuggestedBinding] = Field(default_factory=list, max_length=MAX_EXHIBITS)
    confirmed: Literal[False] = False


class MissingExhibitAnomaly(_Contract):
    label: Literal["stuk", "piece"]
    number: str = Field(pattern=r"^\d{1,4}(?:bis|ter)?$")
    inventory_description: str = Field(max_length=_MAX_DESCRIPTION_CHARS)


class DuplicateContentGroup(_Contract):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    version_ids: list[str] = Field(min_length=2, max_length=MAX_EXHIBITS)
    filenames: list[str] = Field(min_length=2, max_length=MAX_EXHIBITS)


class DuplicateInventoryEntry(_Contract):
    label: Literal["stuk", "piece"]
    number: str = Field(pattern=r"^\d{1,4}(?:bis|ter)?$")
    occurrences: int = Field(ge=2, le=512)
    descriptions: list[str] = Field(max_length=16)


class DuplicateExhibitsSummary(_Contract):
    duplicate_content: list[DuplicateContentGroup] = Field(default_factory=list, max_length=MAX_EXHIBITS)
    duplicate_inventory_entries: list[DuplicateInventoryEntry] = Field(default_factory=list, max_length=64)


class UnexpectedExhibitAnomaly(_Contract):
    version_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    filename: str = Field(min_length=1, max_length=128)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class IntakeMatchingSummary(_Contract):
    schema_version: Literal["caseproof-intake-matching-v1"] = Field(alias="schema")
    candidates: list[InventoryMatchCandidate] = Field(default_factory=list, max_length=512)
    missing_exhibits: list[MissingExhibitAnomaly] = Field(default_factory=list, max_length=512)
    duplicate_exhibits: DuplicateExhibitsSummary
    unexpected_exhibits: list[UnexpectedExhibitAnomaly] = Field(default_factory=list, max_length=MAX_EXHIBITS)
    total_pdf_pages: int = Field(ge=0)
    max_total_dossier_pages: int = Field(ge=1)
    advisory_notice: str = Field(max_length=320)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _stem(filename: str) -> str:
    lower = filename.strip()
    if lower.lower().endswith(".pdf"):
        lower = lower[:-4]
    return _fold(lower)


def _canonical_number(raw: str) -> str:
    match = re.fullmatch(r"0*(\d{1,4})((?:bis|ter)?)", raw.casefold())
    if not match:
        return raw.casefold()
    digits = match.group(1) or "0"
    return f"{int(digits)}{match.group(2)}"


def _meaningful_tokens(text: str) -> set[str]:
    return {tok for tok in _WORD_TOKEN_RE.findall(_fold(text)) if tok not in _GENERIC_TOKENS}


def _parse_inventory(inventory_text: str) -> tuple[
    list[tuple[Literal["stuk", "piece"], str, str]],
    list[DuplicateInventoryEntry],
    int,
]:
    ordered_keys: list[tuple[Literal["stuk", "piece"], str]] = []
    descriptions_by_key: dict[tuple[Literal["stuk", "piece"], str], list[str]] = defaultdict(list)
    for line in inventory_text.splitlines():
        if not line.strip():
            continue
        refs = detect_exhibit_references(line, region="inventory")
        for idx, ref in enumerate(refs):
            family: Literal["stuk", "piece"] = "stuk" if ref.label.startswith("stuk") else "piece"
            key = (family, ref.number)
            if key not in descriptions_by_key:
                ordered_keys.append(key)
            next_start = refs[idx + 1].start if idx + 1 < len(refs) else len(line)
            desc = line[ref.end : next_start].strip(" \t-:;,.")[:_MAX_DESCRIPTION_CHARS]
            descriptions_by_key[key].append(desc)
    entries = [
        (label, number, descriptions_by_key[(label, number)][0])
        for label, number in ordered_keys
    ]
    duplicates = [
        DuplicateInventoryEntry(
            label=label,
            number=number,
            occurrences=len(descriptions_by_key[(label, number)]),
            descriptions=descriptions_by_key[(label, number)][:16],
        )
        for label, number in ordered_keys
        if 2 <= len(descriptions_by_key[(label, number)]) <= 512
    ]
    shown = duplicates[:64]
    omitted = sum(len(items) > 1 for items in descriptions_by_key.values()) - len(shown)
    return entries, shown, omitted


def _parse_filename_metadata(filename: str) -> dict[str, Any]:
    stem = _stem(filename)
    bundle_ranges: list[tuple[int, int]] = []
    for match in _BUNDLE_RANGE_RE.finditer(stem):
        start, end = int(match.group(1)), int(match.group(2))
        if 1 <= start < end <= 9999 and end - start <= 200:
            bundle_ranges.append((start, end))
    if bundle_ranges:
        return {
            "kind": "bundle_range",
            "ranges": bundle_ranges,
            "numbers": [],
            "part_number": None,
            "family_hint": None,
            "tokens": _meaningful_tokens(stem),
        }
    explicit: list[tuple[str | None, str, int]] = []
    for match in _EXPLICIT_NUMBER_RE.finditer(stem):
        prefix = match.group(1).casefold()
        family: str | None = (
            "stuk" if prefix.startswith("stuk") or prefix == "s"
            else "piece" if prefix.startswith("piece") or prefix == "p"
            else None
        )
        explicit.append((family, _canonical_number(match.group(2)), match.end()))
    part_number: int | None = None
    if explicit:
        tail = stem[explicit[0][2] :]
        part_match = _PART_SUFFIX_RE.search(tail)
        if part_match:
            part_number = int(part_match.group(1))
        return {
            "kind": "explicit",
            "ranges": [],
            "numbers": [(fam, num) for fam, num, _ in explicit],
            "part_number": part_number,
            "family_hint": explicit[0][0],
            "tokens": _meaningful_tokens(stem),
        }
    lead = _LEADING_NUMBER_RE.match(stem)
    if lead:
        tail = stem[lead.end() :]
        part_match = _PART_SUFFIX_RE.search(tail)
        if part_match:
            part_number = int(part_match.group(1))
        return {
            "kind": "leading_number",
            "ranges": [],
            "numbers": [(None, _canonical_number(lead.group(1)))],
            "part_number": part_number,
            "family_hint": None,
            "tokens": _meaningful_tokens(stem),
        }
    return {
        "kind": "none",
        "ranges": [],
        "numbers": [],
        "part_number": None,
        "family_hint": None,
        "tokens": _meaningful_tokens(stem),
    }


def _numeric_part(number: str) -> int | None:
    return int(number) if number.isascii() and number.isdigit() else None


def detect_duplicate_content(sources: Sequence[Mapping[str, Any]]) -> list[DuplicateContentGroup]:
    by_sha: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in sources:
        if row.get("role") != "exhibit":
            continue
        sha = row.get("sha256")
        if isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha):
            by_sha[sha].append(row)
    groups: list[DuplicateContentGroup] = []
    for sha in sorted(by_sha):
        rows = by_sha[sha]
        if len(rows) > 1:
            groups.append(
                DuplicateContentGroup(
                    sha256=sha,
                    version_ids=[str(r["version_id"]) for r in rows[:MAX_EXHIBITS]],
                    filenames=[str(r["filename"]) for r in rows[:MAX_EXHIBITS]],
                )
            )
    return groups


def _bound_version_ids(confirmed_entries: Sequence[Mapping[str, Any]] | None) -> tuple[
    set[tuple[str, str]],
    set[str],
]:
    identities: set[tuple[str, str]] = set()
    versions: set[str] = set()
    for entry in confirmed_entries or ():
        label = entry.get("label")
        number = entry.get("number")
        bound_here: list[str] = []
        primary = entry.get("source_version_id")
        if isinstance(primary, str) and primary:
            bound_here.append(primary)
        for binding in entry.get("source_bindings") or ():
            if isinstance(binding, Mapping):
                ver = binding.get("source_version_id")
                if isinstance(ver, str) and ver:
                    bound_here.append(ver)
        if bound_here and isinstance(label, str) and isinstance(number, str):
            identities.add((label, number))
            versions.update(bound_here)
    return identities, versions


def build_intake_matching(
    *,
    inventory_text: str | None,
    sources: Sequence[Mapping[str, Any]],
    confirmed_entries: Sequence[Mapping[str, Any]] | None = None,
) -> IntakeMatchingSummary:
    """Compute advisory matches and anomalies across 1-50 uploaded exhibit PDFs."""
    exhibits = [dict(s) for s in sources if s.get("role") == "exhibit"]
    total_pdf_pages = sum(
        p for s in exhibits if type(p := s.get("page_count")) is int and p > 0
    )
    duplicate_content = detect_duplicate_content(exhibits)
    if inventory_text is None:
        return IntakeMatchingSummary(
            schema="caseproof-intake-matching-v1",
            candidates=[],
            missing_exhibits=[],
            duplicate_exhibits=DuplicateExhibitsSummary(
                duplicate_content=duplicate_content,
                duplicate_inventory_entries=[],
            ),
            unexpected_exhibits=[],
            total_pdf_pages=total_pdf_pages,
            max_total_dossier_pages=MAX_TOTAL_DOSSIER_PAGES,
            advisory_notice=(
                "Inventory text is not yet readable. Candidate matching requires "
                "preserved UTF-8 inventory bytes; nothing is confirmed automatically."
            ),
        )

    entries, duplicate_inventory, omitted = _parse_inventory(inventory_text)
    parsed_exhibits = [
        (row, _parse_filename_metadata(str(row.get("filename", ""))))
        for row in exhibits
    ]
    confirmed_identities, confirmed_versions = _bound_version_ids(confirmed_entries)
    matched_version_ids: set[str] = set()
    candidates: list[InventoryMatchCandidate] = []
    unmatched_entry_indices: list[int] = []

    for idx, (label, number, description) in enumerate(entries):
        canon = _canonical_number(number)
        direct_matches: list[tuple[dict[str, Any], dict[str, Any], str]] = []
        bundle_matches: list[dict[str, Any]] = []
        for row, meta in parsed_exhibits:
            if meta["kind"] == "bundle_range":
                numeric = _numeric_part(canon)
                if numeric is not None and any(start <= numeric <= end for start, end in meta["ranges"]):
                    bundle_matches.append(row)
                continue
            for fam, num in meta["numbers"]:
                if num != canon:
                    continue
                if fam is not None and fam != label:
                    continue
                basis = "filename_exhibit_number" if fam == label else "filename_number_prefix"
                direct_matches.append((row, meta, basis))
                break

        if len(direct_matches) == 1:
            row, meta, basis = direct_matches[0]
            vid = str(row["version_id"])
            matched_version_ids.add(vid)
            candidates.append(
                InventoryMatchCandidate(
                    label=label,
                    number=number,
                    inventory_description=description,
                    match_kind="single_pdf",
                    confidence="high" if basis == "filename_exhibit_number" else "medium",
                    basis=basis,
                    suggested_bindings=[SuggestedBinding(source_version_id=vid, part_order=1)],
                )
            )
            continue

        if len(direct_matches) > 1:
            part_numbers = [meta["part_number"] for _, meta, _ in direct_matches]
            vids = [str(row["version_id"]) for row, _, _ in direct_matches]
            matched_version_ids.update(vids)
            if (
                all(type(p) is int and p >= 1 for p in part_numbers)
                and len(set(part_numbers)) == len(direct_matches)
            ):
                ordered = sorted(
                    direct_matches,
                    key=lambda item: (int(item[1]["part_number"]), str(item[0]["filename"])),
                )
                candidates.append(
                    InventoryMatchCandidate(
                        label=label,
                        number=number,
                        inventory_description=description,
                        match_kind="multi_pdf_exhibit_candidate",
                        confidence="medium",
                        basis="filename_multipart_suffix",
                        suggested_bindings=[
                            SuggestedBinding(
                                source_version_id=str(row["version_id"]),
                                part_order=order,
                            )
                            for order, (row, _, _) in enumerate(ordered, start=1)
                        ],
                    )
                )
            else:
                ordered = sorted(direct_matches, key=lambda item: str(item[0]["filename"]))
                candidates.append(
                    InventoryMatchCandidate(
                        label=label,
                        number=number,
                        inventory_description=description,
                        match_kind="ambiguous",
                        confidence="low",
                        basis="multiple_filename_matches",
                        suggested_bindings=[
                            SuggestedBinding(
                                source_version_id=str(row["version_id"]),
                                part_order=order,
                            )
                            for order, (row, _, _) in enumerate(ordered, start=1)
                        ],
                    )
                )
            continue

        if len(bundle_matches) == 1:
            row = bundle_matches[0]
            vid = str(row["version_id"])
            matched_version_ids.add(vid)
            candidates.append(
                InventoryMatchCandidate(
                    label=label,
                    number=number,
                    inventory_description=description,
                    match_kind="multi_exhibit_bundle_candidate",
                    confidence="medium",
                    basis="filename_bundle_range_requires_page_span",
                    suggested_bindings=[SuggestedBinding(source_version_id=vid, part_order=1)],
                )
            )
            continue

        if len(bundle_matches) > 1:
            ordered_bundles = sorted(bundle_matches, key=lambda r: str(r["filename"]))
            matched_version_ids.update(str(r["version_id"]) for r in ordered_bundles)
            candidates.append(
                InventoryMatchCandidate(
                    label=label,
                    number=number,
                    inventory_description=description,
                    match_kind="ambiguous",
                    confidence="low",
                    basis="multiple_bundle_range_candidates",
                    suggested_bindings=[
                        SuggestedBinding(source_version_id=str(r["version_id"]), part_order=order)
                        for order, r in enumerate(ordered_bundles, start=1)
                    ],
                )
            )
            continue

        unmatched_entry_indices.append(idx)
        candidates.append(
            InventoryMatchCandidate(
                label=label,
                number=number,
                inventory_description=description,
                match_kind="unmatched",
                confidence="low",
                basis="no_filename_match",
                suggested_bindings=[],
            )
        )

    # Secondary deterministic description-token tie-breaker strictly among unmatched PDFs.
    unmatched_pdfs = [
        (row, meta)
        for row, meta in parsed_exhibits
        if str(row["version_id"]) not in matched_version_ids
    ]
    overlap_claims: dict[str, list[int]] = defaultdict(list)
    entry_best_pdfs: dict[int, list[tuple[int, dict[str, Any]]]] = {}
    for entry_idx in unmatched_entry_indices:
        _, _, description = entries[entry_idx]
        desc_tokens = _meaningful_tokens(description)
        if not desc_tokens:
            continue
        scored: list[tuple[int, dict[str, Any]]] = []
        for row, meta in unmatched_pdfs:
            common = desc_tokens & meta["tokens"]
            if len(common) >= 2 or (len(common) == 1 and len(next(iter(common))) >= 6):
                scored.append((len(common), row))
        if scored:
            max_score = max(score for score, _ in scored)
            top = [(score, row) for score, row in scored if score == max_score]
            entry_best_pdfs[entry_idx] = top
            for _, row in top:
                overlap_claims[str(row["version_id"])].append(entry_idx)

    for entry_idx, top in entry_best_pdfs.items():
        label, number, description = entries[entry_idx]
        if len(top) == 1 and len(overlap_claims[str(top[0][1]["version_id"])]) == 1:
            vid = str(top[0][1]["version_id"])
            matched_version_ids.add(vid)
            candidates[entry_idx] = InventoryMatchCandidate(
                label=label,
                number=number,
                inventory_description=description,
                match_kind="single_pdf",
                confidence="low",
                basis="filename_description_overlap",
                suggested_bindings=[SuggestedBinding(source_version_id=vid, part_order=1)],
            )
        elif len(top) > 1:
            ordered_top = sorted((row for _, row in top), key=lambda r: str(r["filename"]))
            matched_version_ids.update(str(r["version_id"]) for r in ordered_top)
            candidates[entry_idx] = InventoryMatchCandidate(
                label=label,
                number=number,
                inventory_description=description,
                match_kind="ambiguous",
                confidence="low",
                basis="ambiguous_description_overlap",
                suggested_bindings=[
                    SuggestedBinding(source_version_id=str(r["version_id"]), part_order=order)
                    for order, r in enumerate(ordered_top, start=1)
                ],
            )

    missing_exhibits = [
        MissingExhibitAnomaly(
            label=c.label,
            number=c.number,
            inventory_description=c.inventory_description,
        )
        for c in candidates
        if c.match_kind == "unmatched" and (c.label, c.number) not in confirmed_identities
    ]
    unexpected_exhibits = [
        UnexpectedExhibitAnomaly(
            version_id=str(row["version_id"]),
            filename=str(row["filename"]),
            sha256=str(row["sha256"]),
        )
        for row in exhibits
        if str(row["version_id"]) not in matched_version_ids
        and str(row["version_id"]) not in confirmed_versions
    ]
    return IntakeMatchingSummary(
        schema="caseproof-intake-matching-v1",
        candidates=candidates,
        missing_exhibits=missing_exhibits,
        duplicate_exhibits=DuplicateExhibitsSummary(
            duplicate_content=duplicate_content,
            duplicate_inventory_entries=duplicate_inventory,
        ),
        unexpected_exhibits=unexpected_exhibits,
        total_pdf_pages=total_pdf_pages,
        max_total_dossier_pages=MAX_TOTAL_DOSSIER_PAGES,
        advisory_notice=(
            "Suggested matches and anomalies are advisory only. "
            "Explicit human confirmation is required before identity or page bindings take effect."
            + (f" Duplicate groups omitted from summary: {omitted}. Review the original inventory." if omitted else "")
        ),
    )
