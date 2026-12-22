"""Deterministic dossier findings; explicit human mappings, never filename inference."""

from __future__ import annotations

import re
from typing import Any

from domains.disputes.exhibit_identity import InventoryStatus, resolve_exhibit_identity

ALGORITHM = "caseproof-dossier-v4"
# Canonical page-suffix pattern after an exhibit reference. Public so the
# signed-path reference adapter reuses the SAME accepted syntax; never fork it.
PAGE_AFTER_REFERENCE = re.compile(
    r"^\s*[,;:]?\s*(?:(PDF|printed|gedrukte|imprimée|bundle|bundel|liasse)\s+)?(?:pp?|pages?|blz|pagina)\.?\s*([0-9]+|[IVXLCDMivxlcdm]{1,12})\b",
    re.I,
)


def _effective_bindings(
    entry: dict[str, Any] | None,
    sources: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """Return ordered exhibit bindings with resolved source rows and validity flag."""
    if not entry:
        return [], False
    raw_bindings = entry.get("source_bindings")
    if isinstance(raw_bindings, list) and raw_bindings:
        specs = sorted(
            (b for b in raw_bindings if isinstance(b, dict)),
            key=lambda b: int(b.get("part_order", 1))
            if type(b.get("part_order")) is int
            else 1,
        )
        if len(specs) != len(raw_bindings):
            return [], False
    elif entry.get("source_version_id") is not None:
        specs = [
            {
                "source_version_id": entry["source_version_id"],
                "part_order": 1,
                "pdf_page_start": None,
                "pdf_page_end": None,
            }
        ]
    else:
        return [], False
    resolved: list[dict[str, Any]] = []
    for spec in specs:
        ver = spec.get("source_version_id")
        candidates = [s for s in sources if s["version_id"] == ver and s["role"] == "exhibit"]
        if len(candidates) != 1:
            return [], False
        src = candidates[0]
        pinned = bool(
            isinstance(src.get("sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", src["sha256"])
            and type(src.get("page_count")) is int
            and 1 <= src["page_count"] <= 100_000
        )
        start = spec.get("pdf_page_start")
        end = spec.get("pdf_page_end")
        if (start is None) != (end is None):
            return [], False
        if start is not None and end is not None:
            if (
                type(start) is not int
                or type(end) is not int
                or not pinned
                or not 1 <= start <= end <= src["page_count"]
            ):
                return [], False
        resolved.append(
            {
                "source": src,
                "source_pinned": pinned,
                "source_version_id": ver,
                "part_order": spec.get("part_order", 1),
                "pdf_page_start": start,
                "pdf_page_end": end,
            }
        )
    return resolved, bool(resolved)


def _page_in_binding(page_num: int, binding: dict[str, Any]) -> bool:
    src = binding["source"]
    if not binding["source_pinned"] or not 1 <= page_num <= src.get("page_count", 0):
        return False
    start, end = binding["pdf_page_start"], binding["pdf_page_end"]
    if start is not None and end is not None:
        return bool(start <= page_num <= end)
    return True


def build_findings(
    discovery: Any,
    regions: dict[str, str],
    sources: list[dict[str, Any]],
    confirmation: dict[str, Any] | None,
    *,
    inventory_status: InventoryStatus | None = None,
) -> dict[str, Any]:
    entries = confirmation["payload"]["entries"] if confirmation else []
    complete = bool(
        confirmation
        and confirmation["payload"]["inventory_complete"]
        and not confirmation["payload"].get("exceptions")
    )
    status = inventory_status or (
        InventoryStatus.CONFIRMED_COMPLETE
        if complete
        else InventoryStatus.INCOMPLETE
        if confirmation
        else InventoryStatus.UNCONFIRMED
    )
    if confirmation and confirmation["payload"].get("exceptions"):
        status = InventoryStatus.INCOMPLETE
    complete = status is InventoryStatus.CONFIRMED_COMPLETE
    findings = []
    references = (*discovery.references, *getattr(discovery, "unsupported_references", ()))
    for index, ref in enumerate(references):
        supported = ref.label in {"stuk", "stukken", "piece", "pièce", "pieces", "pièces"}
        label = "stuk" if ref.label.startswith("stuk") else "piece"
        matches = [e for e in entries if supported and e["label"] == label and e["number"] == ref.number]
        entry = matches[0] if len(matches) == 1 else None
        bindings, has_valid_bindings = _effective_bindings(entry, sources)
        is_multi_pdf = len(bindings) >= 2
        single_binding = bindings[0] if len(bindings) == 1 else None
        source = single_binding["source"] if single_binding else None
        version = single_binding["source_version_id"] if single_binding else None
        # A database row is not sufficient evidence of an immutable original.
        # Do not assert a checked pinpoint without a well-formed source digest
        # and a bounded, genuine physical PDF page count.
        source_pinned = bool(single_binding and single_binding["source_pinned"])
        identities = tuple(f"entry-{i}" for i, _ in enumerate(matches))
        decision = resolve_exhibit_identity(
            inventory_status=status,
            matching_exhibit_ids=identities,
            authorized_source_ids=frozenset({"entry-0"}) if has_valid_bindings else frozenset(),
        )
        identity = decision.state.value.lower() if supported else "not_assessed"
        page = PAGE_AFTER_REFERENCE.match(regions.get(ref.region, "")[ref.end :])
        requested = None
        unsupported_sequence = False
        if page:
            raw_space = (page[1] or "").casefold()
            space = (
                "pdf"
                if raw_space == "pdf"
                else "printed"
                if raw_space in {"printed", "gedrukte", "imprimée"}
                else "bundle"
                if raw_space in {"bundle", "bundel", "liasse"}
                else "unspecified"
            )
            tail = regions.get(ref.region, "")[ref.end + page.end() :]
            unsupported_sequence = bool(
                re.match(
                    r"^\s*(?:[-–—−]|[,;]\s*\d|(?:and|en|et|to|tot\s+en\s+met|t/m|tot|au|jusqu['’]à|à)\s+\d)",
                    tail,
                    re.I,
                )
            )
            requested = {
                "space": space,
                "label": page[2],
                "kind": "sequence" if unsupported_sequence else "single",
            }
        mapped: list[dict[str, Any]] = []
        out_of_range_reason: str | None = None
        if (
            has_valid_bindings
            and entry
            and requested
            and not unsupported_sequence
            and requested["space"] != "unspecified"
        ):
            if requested["space"] == "pdf":
                if is_multi_pdf:
                    out_of_range_reason = "multi_pdf_exhibit_requires_explicit_page_mapping"
                elif single_binding and requested["label"].isascii() and requested["label"].isdigit():
                    physical = int(requested["label"])
                    if _page_in_binding(physical, single_binding):
                        mapped = [
                            {
                                "pdf_page": physical,
                                "basis": "physical_pdf_index",
                                "source_version_id": single_binding["source_version_id"],
                            }
                        ]
                    elif (
                        single_binding["source_pinned"]
                        and 1 <= physical <= single_binding["source"].get("page_count", 0)
                        and single_binding["pdf_page_start"] is not None
                    ):
                        out_of_range_reason = "pdf_page_outside_confirmed_exhibit_range"
            else:
                for p in entry["pages"]:
                    if p["space"] != requested["space"] or p["label"] != requested["label"]:
                        continue
                    target_ver = p.get("source_version_id")
                    matching_bindings = [
                        b
                        for b in bindings
                        if (target_ver == b["source_version_id"])
                        or (target_ver is None and not is_multi_pdf)
                    ]
                    for binding in matching_bindings:
                        if _page_in_binding(p["pdf_page"], binding):
                            mapped.append(
                                {
                                    **p,
                                    "source_version_id": binding["source_version_id"],
                                }
                            )
                        elif (
                            binding["source_pinned"]
                            and 1 <= p["pdf_page"] <= binding["source"].get("page_count", 0)
                            and binding["pdf_page_start"] is not None
                        ):
                            out_of_range_reason = "pdf_page_outside_confirmed_exhibit_range"
        targets = {(p["source_version_id"], p["pdf_page"]) for p in mapped}
        # Multiple mapping records are ambiguous even when they point to the same page.
        # A single target alone is not evidence that the mapping is uniquely confirmed.
        mapping_ambiguous = len(mapped) > 1
        resolved_target = next(iter(targets)) if len(mapped) == 1 and len(targets) == 1 else None
        if resolved_target is not None:
            resolved_ver, pdf_page = resolved_target
            matched_binding = next(b for b in bindings if b["source_version_id"] == resolved_ver)
            source = matched_binding["source"]
            version = resolved_ver
            source_pinned = matched_binding["source_pinned"]
            out_of_range_reason = None
        else:
            pdf_page = None
        if is_multi_pdf and resolved_target is None:
            source = None
            version = None
            source_pinned = False
        geometry = source.get("geometry", {}).get(str(pdf_page)) if source and pdf_page else None
        image_page = bool(source and pdf_page and pdf_page in source.get("image_only_pages", []))
        image_page = image_page or bool(source and source.get("image_only"))
        page_spaces = {"pdf": {"state": "mapped" if pdf_page else "unmapped", "value": pdf_page}}
        for page_space in ("printed", "bundle"):
            labels = (
                {
                    p["label"]
                    for p in entry["pages"]
                    if p["space"] == page_space
                    and p["pdf_page"] == pdf_page
                    and (p.get("source_version_id") in (None, version))
                }
                if entry and pdf_page
                else set()
            )
            page_spaces[page_space] = {
                "state": "mapped" if len(labels) == 1 else "conflicting" if labels else "unmapped",
                "value": next(iter(labels)) if len(labels) == 1 else None,
            }
        finding: dict[str, Any] = {
            "reference_id": f"ref-{index:04d}",
            "literal": ref.raw,
            "region": ref.region,
            "offsets": {"start": ref.start, "end": ref.end},
            "number": ref.number,
            "identity": identity,
            "identity_reason": (decision.reason.value if decision.reason else None)
            if supported
            else "UNSUPPORTED_REFERENCE_DIALECT",
            "requested_page": requested,
            "source_id": source["document_id"] if source else None,
            "version_id": source["version_id"] if source else None,
            "source_sha256": source["sha256"] if source else None,
            "page_mapping": "mapped" if pdf_page else "conflicting" if mapping_ambiguous else "unmapped",
            "pdf_page": pdf_page,
            "page_spaces": page_spaces,
            "page_mapping_reason": (
                "page_sequence_requires_review"
                if unsupported_sequence
                else "duplicate_or_conflicting_page_mapping_requires_review"
                if mapping_ambiguous
                else out_of_range_reason
            ),
            "printed_page": requested["label"]
            if pdf_page and requested and requested["space"] == "printed"
            else None,
            "bundle_page": requested["label"]
            if pdf_page and requested and requested["space"] == "bundle"
            else None,
            "mapping_basis": (
                [
                    {k: v for k, v in p.items() if k != "source_version_id"}
                    if not is_multi_pdf
                    else p
                    for p in mapped
                ]
                if pdf_page
                else []
            ),
            "source_page": {"version_id": version, "pdf_page": pdf_page} if pdf_page else None,
            "ocr_crop": geometry.get("crop") if geometry else None,
            "ocr_uncertainty": "requires_human_confirmation"
            if geometry
            else "image_only_no_usable_ocr"
            if image_page
            else "not_assessed",
            "fidelity": "ocr_unreliable" if geometry or image_page else "not_assessed",
            "support": "not_assessed",
            "technical_check": "checked" if identity == "resolved" and source_pinned and pdf_page else "unresolved",
        }
        if is_multi_pdf:
            finding["bound_source_version_ids"] = [b["source_version_id"] for b in bindings]
        findings.append(finding)
    checked = sum(f["technical_check"] == "checked" for f in findings)
    return {
        "algorithm": ALGORITHM,
        "findings": findings,
        "coverage": {
            "detected": len(findings),
            "unsupported_references": len(getattr(discovery, "unsupported_references", ())),
            "checked": checked,
            "unresolved": len(findings) - checked,
            "unprocessed_regions": len(discovery.unscanned_parts),
            "unprocessed_parts": list(discovery.unscanned_parts),
            "text_coverage_complete": discovery.text_coverage_complete,
            "reference_recall_measured": False,
            "fully_checked": False,
            "inventory_exceptions_pending": len(confirmation["payload"].get("exceptions", []))
            if confirmation
            else 0,
            "inventory_confirmed_complete": complete,
            "limits": [
                "English Exhibit labels are detected for review only; no identity or pinpoint verification.",
                "Explicit Stuk/Pièce numbers only; ranges and implicit references are not expanded.",
                "Checked means identity and pinpoint checks, not quote fidelity or semantic support.",
                "Printed/bundle labels require explicit reviewer mappings; plain p. is ambiguous.",
            ],
        },
    }
