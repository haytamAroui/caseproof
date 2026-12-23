"""Cross-item #298/#300 handoff, offline with one explicitly permitted *synthetic* FR input."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

from application.litigation.legal_source_registry import DEFAULT_REGISTRY, SourceRegistry
from infrastructure.legal_sources.justel import acquire

from application.litigation.reviewed_corpus_pack import (
    build_reviewed_candidate,
    canonical,
    digest,
    reopen_reviewed_candidate,
)
from tests.test_reviewed_corpus_pack import setup_case


def test_actual_acquisition_receipt_registry_to_reviewed_html_candidate(tmp_path: Path):
    lang, article, body = "fr", "8.5", "Fiction F: deux carrés ne sont pas rouges."
    bundles, plan, obj = setup_case([("book-8", lang, article, body)])
    resource = "be.civil.book8.fr.justel"
    source = next(
        r
        for r in json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))["resources"]
        if r["resource_id"] == resource
    )
    # Synthetic test only. Do not edit the registry and do not send a network request.
    source.update(
        allowed_operations=["store", "extract"],
        rights_evidence="disposable synthetic rule",
        reviewed_on="2000-01-01",
        expires_on="2099-12-31",
    )
    reg = SourceRegistry.from_json(
        json.dumps({"schema": "caseproof-public-source-registry-v1", "resources": [source]})
    )
    registered = reg.require(resource)
    text = bundles[0].original_bytes.decode()
    raw = (
        f'<html lang="fr"><head><title>Fixture</title></head><body><h2>Titre</h2>'
        f"<div>{registered.title}</div><p>Numéro: {registered.document_id}</p><p>Table des matières</p>"
        f"<main><p>{text}</p></main></body></html>"
    ).encode()
    file = tmp_path / "fixture.html"
    file.write_bytes(raw)
    receipt = acquire(
        reg,
        resource,
        tmp_path / "quarantine",
        local_file=file,
        now=datetime(2026, 1, 1, 10, 15, 0, 123456, tzinfo=UTC),
    )
    assert receipt.status == "identity_matched_pending_review" and not receipt.eligible_for_publication
    c = plan["components"][0]
    c.update(resource_id=resource, source_uri=registered.url, original_sha256=digest(raw))

    def save(data):
        v = canonical(data)
        h = digest(v)
        obj[h] = v
        return h

    for field in ("inventory_sha256", "acquisition_receipt_sha256", "rights_receipt_sha256"):
        r = json.loads(obj[c[field]])
        r["resource_id"] = resource
        if field != "inventory_sha256":
            r.update(source_uri=registered.url, original_sha256=digest(raw))
        if field == "acquisition_receipt_sha256":
            r["capture_receipt_sha256"] = save(asdict(receipt))
        c[field] = save(r)
    p = c["provisions"][0]
    span = json.loads(obj[p["review_receipt_sha256"]])
    span.update(original_sha256=digest(raw), resource_id=resource, source_uri=registered.url)
    p["review_receipt_sha256"] = save(span)
    b = replace(
        bundles[0],
        source_uri=registered.url,
        eli_uri=registered.url,
        original_bytes=raw,
        source_artifact_kind="official_static_html",
        acquired_at=receipt.acquired_at,
    )
    data = canonical(plan)
    out = build_reviewed_candidate(
        [b],
        plan_bytes=data,
        expected_plan_sha256=digest(data),
        resolve_resource=reg.require,
        read_evidence=obj.__getitem__,
    )
    m = reopen_reviewed_candidate(out, trusted_manifest_sha256=out.manifest_sha256)
    assert m["state"] == "unpublished_candidate" and m["provisions"][0]["span_basis"] == "static_html_layer"
    assert m["components"][0]["original_sha256"] == receipt.sha256
