from __future__ import annotations

from pathlib import Path

import pytest

from application.litigation.legal_discovery_crosscheck import MIRROR_PINS, Mirror
from scripts.inventory_legal_discovery_mirrors import (
    InventoryError,
    build_manifest,
    lookup_manifest,
    overlap_report,
    parse_tree,
)

OID = "1" * 40


def _entry(path: str, *, mode: str = "100644", kind: str = "blob") -> bytes:
    return f"{mode} {kind} {OID}\t{path}\0".encode()


@pytest.mark.parametrize("source,path", [
    ("hypered/iterata-md", "texts/2022/A3/2022A32058.md"),
    ("legalize-dev/legalize-be", "be/2022A32058.md"),
    ("openjusticebe/be_laws_fr", "2022/loi-01-01-2022-fra-artificial-example-2022A32058.md"),
])
def test_metadata_only_path_inventory(source: Mirror, path: str) -> None:
    summary, rows = parse_tree(source, MIRROR_PINS[source], _entry(path) + _entry("README.md"))
    assert summary["fr_paths"] == 1 and summary["nl_paths"] == 0
    assert summary["unique_numac_language_keys"] == 1
    assert summary["unparsed_markdown_paths"] == 1
    assert len(rows) == 1 and rows[0].numac == "2022A32058"
    assert rows[0].git_blob_sha == OID and rows[0].path == path
    assert rows[0].locator == "NOT_INSPECTED" and rows[0].article_markers == "NOT_INSPECTED"
    assert rows[0].edition == "NOT_ESTABLISHED"


def test_openjustice_duplicate_variants_not_collapsed_as_independent_coverage() -> None:
    source: Mirror = "openjusticebe/be_laws_fr"
    one = _entry("1870/loi-01-01-1870-fra-artificial-variant-one-1870B30450.md")
    two = _entry("1870/loi-01-01-1870-fra-artificial-variant-two-1870B30450.md")
    old = _entry("1831/constitution-07-02-1831-fra-artificial-title-1831020701.md")
    summary, rows = parse_tree(source, MIRROR_PINS[source], two + old + one)
    assert summary["fr_paths"] == 3
    assert summary["unique_numac_language_keys"] == 2
    assert summary["duplicate_numac_language_keys"] == [{"numac": "1870B30450", "language": "fr", "paths": 2}]
    assert (summary, rows) == parse_tree(source, MIRROR_PINS[source], one + old + two)


def test_bad_path_non_regular_object_and_pin_fail_closed() -> None:
    source: Mirror = "hypered/iterata-md"
    pin = MIRROR_PINS[source]
    valid = _entry("texts/2022/A3/2022A32058.md")
    mismatch = _entry("texts/2022/A4/2022A32058.md")
    symlink = _entry("texts/2022/A3/2022A32059.md", mode="120000")
    summary, rows = parse_tree(source, pin, valid + mismatch + symlink)
    assert len(rows) == 1 and summary["unparsed_markdown_paths"] == 1
    assert summary["non_regular_entries"] == 1
    with pytest.raises(InventoryError, match="incomplete_or_oversize_tree"):
        parse_tree(source, pin, valid[:-1])
    with pytest.raises(InventoryError, match="invalid_tree_entry"):
        parse_tree(source, pin, valid + valid)
    with pytest.raises(InventoryError, match="unexpected_mirror_pin"):
        parse_tree(source, "0" * 40, valid)


def test_private_manifest_exact_lookup_preserves_all_paths_and_abstains_in_nl(tmp_path: Path) -> None:
    h: Mirror = "hypered/iterata-md"
    legalize: Mirror = "legalize-dev/legalize-be"
    o: Mirror = "openjusticebe/be_laws_fr"
    scans = {
        h: parse_tree(h, MIRROR_PINS[h], _entry("texts/1870/B3/1870B30450.md")),
        legalize: parse_tree(legalize, MIRROR_PINS[legalize], _entry("be/1870B30450.md")),
        o: parse_tree(o, MIRROR_PINS[o], (
            _entry("1870/loi-01-01-1870-fra-artificial-one-1870B30450.md")
            + _entry("1870/loi-01-01-1870-fra-artificial-two-1870B30450.md")
        )),
    }
    path = tmp_path / "leads.sqlite"
    digest = build_manifest(path, scans)
    assert not path.stat().st_mode & 0o222
    result = lookup_manifest(path, digest, numac="1870B30450", language="fr")
    assert result["status"] == "DOCUMENT_LEADS"
    leads = result["leads"]
    assert isinstance(leads, list) and len(leads) == 4
    assert all(row["article_markers"] == "NOT_INSPECTED" for row in leads)
    assert result["article"] == "NOT_INSPECTED"
    assert result["edition"] == "NOT_ESTABLISHED" and result["verified"] is False
    missing = lookup_manifest(path, digest, numac="1870B30450", language="nl")
    assert missing["status"] == "NO_DOCUMENT_LEAD" and missing["leads"] == []
    assert missing["reason"] == "french_only_mirrors"
    assert lookup_manifest(path, digest, numac="1870B30451", language="fr")["status"] == "NO_DOCUMENT_LEAD"
    assert len(list(tmp_path.iterdir())) == 1
    with pytest.raises(InventoryError, match="manifest_digest_mismatch"):
        lookup_manifest(path, "0" * 64, numac="1870B30450", language="fr")
    with pytest.raises(InventoryError, match="manifest_already_exists"):
        build_manifest(path, scans)
    same = build_manifest(tmp_path / "same.sqlite", dict(reversed(list(scans.items()))))
    assert digest == same
    assert overlap_report(scans, [("1870B30450", "nl")])["mirror_keys_missing_from_lawcodex"] == 1
