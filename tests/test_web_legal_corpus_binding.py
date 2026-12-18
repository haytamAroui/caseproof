"""The Web review's per-matter corpus binding: environment, provider, signed routes.

Narrowest supported way to give ONE fictional matter a pinned local pack:
CASEPROOF_LEGAL_CORPUS_BY_CASE maps a case id to a corpus directory, the app
composes that provider into the checker, and the signed routes read it per
matter. There is no default and no network lookup, so a matter that is not
listed stays truthfully unchecked.

Corpus text here is SYNTHETIC and comes from the existing adversarial fixtures
(tests/test_legal_reference_adversarial.py); no Belgian legal content is added
to the repository.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from application.litigation.legal_references import (
    check_legal_references,
    load_corpus_config,
)
from apps.api.access_control import AccessRejected
from apps.api.offline_docx_check import parse_docx
from apps.api.signed_live_composition import legal_corpus_provider
from apps.api.signed_workbench_routes import create_signed_workbench_router
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_legal_reference_adversarial import ARTICLE, corpus

# The FX article plus one further sentence: the strict engine refuses a quotation
# that starts at the declared body start without attestation, and refuses a partial
# excerpt, so a faithful quotation of this second sentence is the honest PASS case.
SECOND = "La preuve contraire est réservée."
DERIVED = "Art. 8.5. Règle générale - preuve certaine " + ARTICLE + " " + SECOND
PAGE = "Art. 8.4. Autre. Texte voisin.\n" + DERIVED + "\nArt. 8.6. Suite."

CASE = "11111111-1111-4111-8111-111111111111"
OTHER_CASE = "22222222-2222-4222-8222-222222222222"
SNAP = "a" * 64
H = {"Authorization": "Bearer synthetic"}
BASE = f"/v2/matters/{CASE}/briefs/v"


def pack(tmp_path: Path, name: str) -> Path:
    """A synthetic pack from the FX fixtures, in its own directory."""
    (tmp_path / name).mkdir(parents=True, exist_ok=True)
    return corpus(tmp_path / name, derived=DERIVED, page=PAGE)


def provider_for(*, case: str | None, directory: Path):
    mapping = {case: str(directory)} if case else {}
    return legal_corpus_provider(
        {"CASEPROOF_LEGAL_CORPUS_BY_CASE": json.dumps(mapping)}
    )


def _client(tmp_path: Path, paragraphs: list[str], provider):
    path = tmp_path / "p.docx"
    path.write_bytes(docx_without_custom_xml(paragraphs))
    text = parse_docx(path.read_bytes())["text"]
    config = provider(CASE)
    legal = (
        check_legal_references(
            text,
            config.records,
            config.act_aliases,
            chosen_versions=config.chosen_versions,
            strict=True,
            v3=True,
        )
        if config is not None
        else ()
    )
    run = SimpleNamespace(
        snapshot_hash=SNAP,
        representation_sha256=hashlib.sha256(text.encode()).hexdigest(),
        corpus_pack_sha256=config.pack_sha256 if config is not None else None,
        legal_observations=tuple(legal),
        suitability_observations=(),
    )
    checker = SimpleNamespace(
        check=lambda **_: run,
        legal_corpus_for=provider,
        _verified=lambda _b: None,
        _scope=lambda _s, _c: SimpleNamespace(case_id=CASE),
    )
    wb = SimpleNamespace(
        checker=checker,
        workspace=None,
        store=SimpleNamespace(
            load_bundle=lambda **_: SimpleNamespace(
                representation=SimpleNamespace(text=text)
            )
        ),
    )
    app = FastAPI()

    @app.exception_handler(AccessRejected)
    async def denied(request: Request, exc: AccessRejected) -> JSONResponse:
        return JSONResponse({"error": exc.code.value}, status_code=exc.http_status)

    app.include_router(create_signed_workbench_router(lambda _b: wb))
    return TestClient(app), config


def test_binding_has_no_default_and_reuses_one_pack_per_directory(tmp_path):
    directory = pack(tmp_path, "v1")
    provider = provider_for(case=CASE, directory=directory)
    assert provider(OTHER_CASE) is None
    first = provider(CASE)
    assert first is not None and provider(CASE) is first
    # Two matters may name the same directory: the pack is loaded once.
    both = legal_corpus_provider(
        {
            "CASEPROOF_LEGAL_CORPUS_BY_CASE": json.dumps(
                {CASE: str(directory), OTHER_CASE: str(directory)}
            )
        }
    )
    assert both(CASE) is both(OTHER_CASE)


def test_a_malformed_binding_refuses_to_start_rather_than_guess(tmp_path):
    for raw in ('{"not json"', "[]", '{"case": 3}'):
        with pytest.raises(ValueError):
            legal_corpus_provider({"CASEPROOF_LEGAL_CORPUS_BY_CASE": raw})


def test_faithful_quotation_passes_with_the_pack_provenance(tmp_path):
    directory = pack(tmp_path, "v1")
    client, config = _client(
        tmp_path, [f"Article 8.5 du Code civil : « {SECOND} »."],
        provider_for(case=CASE, directory=directory),
    )
    body = client.get(f"{BASE}/legal-references", headers=H).json()
    assert body["corpus"] == "configured"
    assert body["corpus_articles"] == len(config.records)
    assert body["corpus_pack_sha256"] == config.pack_sha256
    assert body["corpus_failures"] == []
    row = body["references"][0]
    assert row["status"] == "PASS"
    assert row["reason"] == "quotation_found_verbatim_in_corpus_article"
    assert row["corpus_version"] == "v1"
    assert row["corpus_source_uri"] == "urn:synthetic:capture"
    assert row["corpus_text_sha256"] == config.records[0].derived_sha256
    assert row["claim_support"] == "not_assessed"


def test_altered_quotation_fails_against_the_chosen_pack(tmp_path):
    directory = pack(tmp_path, "v1")
    altered = "La preuve est toujours inutile."
    client, _ = _client(
        tmp_path, [f"Article 8.5 du Code civil : « {altered} »."],
        provider_for(case=CASE, directory=directory),
    )
    row = client.get(f"{BASE}/legal-references", headers=H).json()["references"][0]
    assert row["status"] == "FAIL"
    assert row["reason"] == "quotation_absent_from_corpus_article_text"
    assert row["corpus_version"] == "v1"


def test_a_requested_edition_absent_from_the_pack_stays_undetermined(tmp_path):
    directory = pack(tmp_path, "v2")
    # The owner asks for an edition this pinned pack does not contain.
    (directory / "act-aliases.toml").write_text(
        '[act_aliases]\n"C.civ." = "be-civ"\n[chosen_versions]\n"be-civ" = "v2"\n'
    )
    client, _ = _client(
        tmp_path, [f"Article 8.5 du Code civil : « {SECOND} »."],
        provider_for(case=CASE, directory=directory),
    )
    row = client.get(f"{BASE}/legal-references", headers=H).json()["references"][0]
    assert row["status"] == "UNDETERMINED"
    assert row["reason"] == "requested_version_absent_from_chosen_corpus"


def test_an_unlisted_matter_reports_no_corpus_and_refuses_the_pack(tmp_path):
    directory = pack(tmp_path, "v1")
    client, _ = _client(
        tmp_path, [f"Article 8.5 du Code civil : « {SECOND} »."],
        provider_for(case=None, directory=directory),
    )
    body = client.get(f"{BASE}/legal-references", headers=H).json()
    assert body["corpus"] == "not_configured"
    assert body["corpus_articles"] == 0
    assert body["corpus_pack_sha256"] is None
    assert body["references"] == []
    assert body["coverage"]["detected"] == 0
    refused = client.get(
        f"/dev/signed/matters/{CASE}/briefs/v/offline-legal-pack", headers=H
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == "chosen_corpus_unavailable"
