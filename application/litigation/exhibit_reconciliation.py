"""Read-only comparison of detected citations, inventory labels and uploaded versions."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from domains.disputes.reference_detection import ExhibitReference, iter_grouped_exhibit_candidates

MAX_ROWS = 100
MAX_GROUP_PREVIEWS = 20


def _entry_bound_versions(row: Mapping[str, Any]) -> list[str]:
    versions: list[str] = []
    raw_bindings = row.get("source_bindings")
    if isinstance(raw_bindings, list) and raw_bindings:
        for binding in raw_bindings:
            if isinstance(binding, Mapping):
                ver = binding.get("source_version_id")
                if isinstance(ver, str) and ver and ver not in versions:
                    versions.append(ver)
    elif isinstance(row.get("source_version_id"), str) and row["source_version_id"]:
        versions.append(str(row["source_version_id"]))
    return versions


def build_exhibit_reconciliation(
    references: Sequence[ExhibitReference],
    *,
    inventory_identities: Collection[tuple[str, str]],
    inventory_readable: bool,
    main_body_scanned: bool,
    confirmed_entries: Sequence[Mapping[str, Any]] | None,
    sources: Sequence[Mapping[str, Any]],
    draft_regions: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Compare exact identities only; missing confirmation never implies a missing PDF."""
    inventory = set(inventory_identities) if inventory_readable else set()
    cited = {("stuk" if ref.label.startswith("stuk") else "piece", ref.number) for ref in references
             if ref.label.startswith(("stuk", "pie", "pièce"))}
    exhibit_sources = [row for row in sources if row["role"] == "exhibit"]
    uploads = {row["version_id"] for row in exhibit_sources}
    sha_groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in exhibit_sources:
        sha = row.get("sha256")
        if isinstance(sha, str) and len(sha) == 64:
            sha_groups[sha].append(row)
    duplicate_content = [
        {
            "sha256": sha,
            "version_ids": [str(r["version_id"]) for r in rows],
            "filenames": [str(r.get("filename", "")) for r in rows],
        }
        for sha, rows in sorted(sha_groups.items())
        if len(rows) > 1
    ]
    by_label: dict[tuple[str, str], list[list[str]]] = defaultdict(list)
    if confirmed_entries is not None and inventory_readable:
        for row in confirmed_entries:
            identity = (row["label"], row["number"])
            if identity in inventory:
                by_label[identity].append(_entry_bound_versions(row))
    groups: list[dict[str, Any]] = []
    group_count = 0
    for part, text in (draft_regions or {}).items():
        for start, end, clipped in iter_grouped_exhibit_candidates(text):
            group_count += 1
            if len(groups) < MAX_GROUP_PREVIEWS:
                groups.append({"part": part, "start": start, "text": text[start:end], "clipped": clipped})
    issue_rows: list[dict[str, Any]] = []
    omitted = 0

    def add(kind: str, *, identity: tuple[str, str] | None = None,
            version: str | None = None, alternate: tuple[str, str] | None = None) -> None:
        nonlocal omitted
        if len(issue_rows) >= MAX_ROWS:
            omitted += 1
            return
        row: dict[str, Any] = {"kind": kind}
        if identity:
            row.update(label=identity[0], number=identity[1])
        if version:
            row["source_version_id"] = version
        if alternate:
            row.update(listed_label=alternate[0], listed_number=alternate[1])
        issue_rows.append(row)

    if inventory_readable:
        notation_keys: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
        for label, number in sorted(inventory):
            notation_keys[label, number.lstrip("0")].append((label, number))
        for identity in sorted(cited - inventory):
            family, number = identity
            other_label = ("piece" if family == "stuk" else "stuk", number)
            if other_label in inventory:
                add("label_differs", identity=identity, alternate=other_label)
            elif len(alternates := notation_keys.get((family, number.lstrip("0")), [])) == 1:
                # This is a review cue, never normalization for matching or binding.
                add("notation_differs", identity=identity, alternate=alternates[0])
            else:
                add("cited_not_listed", identity=identity)
    if confirmed_entries is not None and inventory_readable:
        bound: dict[str, set[tuple[str, str]]] = defaultdict(set)
        for identity in sorted(inventory):
            mappings = by_label.get(identity, [])
            if len(mappings) > 1:
                add("binding_ambiguous", identity=identity)
                continue
            versions = mappings[0] if mappings else []
            if not versions:
                add("listed_without_confirmed_upload", identity=identity)
            elif any(ver not in uploads for ver in versions):
                add("listed_upload_missing", identity=identity)
            else:
                for ver in versions:
                    bound[ver].add(identity)
        # A candidate upload with conflicting mappings cannot be called uncited.
        ambiguous_versions = {
            v
            for mappings in by_label.values()
            if len(mappings) > 1
            for vers in mappings
            for v in vers
        }
        for version in sorted(uploads):
            if version in ambiguous_versions:
                continue
            if version not in bound:
                add("upload_without_confirmed_label", version=version)
            elif main_body_scanned and not group_count and bound[version].isdisjoint(cited):
                add("upload_not_detected_in_pleading", version=version)
    return {
        "schema": "caseproof-exhibit-reconciliation-v1",
        "main_body_scanned": main_body_scanned,
        "inventory_readable": inventory_readable,
        "bindings_available": inventory_readable and confirmed_entries is not None,
        "detected_labels": len(cited),
        "detected_inventory_entries": len(inventory) if inventory_readable else None,
        "uploaded_exhibits": len(uploads),
        "rows": issue_rows,
        "omitted_rows": omitted,
        **({"duplicate_content": duplicate_content} if duplicate_content else {}),
        **({"grouped_citations": {"count": group_count, "previews": groups}} if group_count else {}),
    }
