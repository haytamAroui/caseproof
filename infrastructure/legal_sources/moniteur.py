"""Moniteur evidence ingestion from a caller-selected local file, no network."""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from application.litigation.publication_evidence import (
    EditionRightsRegistry,
    EvidenceError,
    IssueIdentity,
    Operation,
    PublicationArtifact,
    Representation,
)

MAX_ORIGINAL_BYTES = 40 * 1024 * 1024


def import_publication_pdf(
    source: Path, *, import_root: Path, issue: IssueIdentity, expected_digest: str,
    representation: Representation, rights: EditionRightsRegistry, scope: str, now: datetime,
    inspect_page_count: Callable[[bytes], int], put_by_digest: Callable[[str, bytes], None],
    parent_sha256: str | None = None,
) -> PublicationArtifact:
    """Pass bounded bytes to the caller's isolated PDF worker and existing private store."""
    rights.require(expected_digest, scope, Operation.ACQUIRE, now=now)
    root = import_root.resolve(strict=True)
    file = (root / source).resolve(strict=True)
    if source.is_absolute() or not file.is_relative_to(root) or not file.is_file():
        raise EvidenceError("publication file is outside the import root")
    with file.open("rb") as stream:
        raw = stream.read(MAX_ORIGINAL_BYTES + 1)
    if len(raw) > MAX_ORIGINAL_BYTES or not raw.startswith(b"%PDF-"):
        raise EvidenceError("publication is not a bounded PDF")
    if hashlib.sha256(raw).hexdigest() != expected_digest:
        raise EvidenceError("publication bytes differ from the expected receipt")
    rights.require(expected_digest, scope, Operation.EXTRACT, now=now)
    rights.require(expected_digest, scope, Operation.STORE, now=now)
    pages = inspect_page_count(raw)
    artifact = PublicationArtifact(expected_digest, representation, issue, pages, parent_sha256)
    put_by_digest(expected_digest, raw)
    return artifact
