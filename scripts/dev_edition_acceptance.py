"""Protected synthetic FR/NL edition acceptance. No law acquisition, AI, or production endpoints."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

from docx import Document

from application.litigation.statutory_release import statutory_evidence
from apps.api.dossier_export_release import verify_signed_export_artifact
from apps.api.dossier_journey import DossierStore
from apps.api.signed_live_composition import legal_corpus_provider
from apps.api.supabase_config import development_target, resolve_target
from tests.fixtures.dossier_journey import dossier_bundle
from tests.fixtures.luna_languages import fixture_language

MODE = "CASEPROOF_DEV_EDITION_LANG"
WORKFLOW = "haytamAroui/caseproof/.github/workflows/dev-edition.yml@refs/heads/main"


def require(ok, code):
    if not ok:
        raise RuntimeError("DEV_EDITION_" + code)


def settings(env):
    try:
        # Pin both the explicit dispatch and the operator process through the canonical target.
        target_ok = resolve_target(env, require_explicit=True) == development_target()
    except ValueError:
        target_ok = False
    require(
        env.get("GITHUB_REPOSITORY") == "haytamAroui/caseproof"
        and env.get("GITHUB_REF") == "refs/heads/main"
        and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and env.get("GITHUB_WORKFLOW_REF") == WORKFLOW
        and bool(re.fullmatch(r"[a-f0-9]{40}", env.get("GITHUB_SHA", "")))
        and env.get(MODE) in {"fr", "nl"}
        and env.get("CASEPROOF_PHASE3_LIVE") == "YES"
        and env.get("ENFORCE_DOCUMENT_RIGHTS") == "true"
        and env.get("CASEPROOF_LUNA_DEEP_REVIEW") == "off"
        and not any(env.get(k) for k in (
            "CASEPROOF_REQUESTY_EU_KEY", "REQUESTY_API_KEY", "CASEPROOF_REVIEWED_LAW_MATTER_PINS",
            "CASEPROOF_REVIEWED_LAW_ROOT", "CASEPROOF_EDITION_CATALOG_PINS", "CASEPROOF_DEV_SCALE_LANG",
            "CASEPROOF_SYNTHETIC_HANDOFF_PUBLIC", "CASEPROOF_DOSSIER_UNREADABLE",
            "CASEPROOF_DOSSIER_EDGE_CASES", "CASEPROOF_F3_BROWSER_LIVE", "CASEPROOF_VISUAL_LIVE",
        ))
        and len(env.get("CASEPROOF_RECEIPT_HMAC_SECRET", "")) >= 32
        and bool(env.get("CASEPROOF_DEV_PUBLISHABLE_KEY")) and bool(env.get("CASEPROOF_DEV_AUTH_ADMIN_KEY"))
        and env["CASEPROOF_DEV_PUBLISHABLE_KEY"] != env["CASEPROOF_DEV_AUTH_ADMIN_KEY"]
        and not env["CASEPROOF_RECEIPT_HMAC_SECRET"].startswith(("sb_", "eyJ"))
        and env.get("CASEPROOF_RECEIPT_HMAC_SECRET") not in
        {env.get("CASEPROOF_DEV_AUTH_ADMIN_KEY"), env.get("CASEPROOF_DEV_PUBLISHABLE_KEY")}
        and env.get("CASEPROOF_SUPABASE_PROFILE") == "development"
        and target_ok,
        "PROTECTED_SYNTHETIC_CONTEXT_REQUIRED",
    )
    return env[MODE]


def prepare(parent: Path, lang: str, case: str):
    """Only our synthetic red/blue two-era fixture. No caller-supplied legal materials."""
    from tests.test_reviewed_publication_workflow import install

    case = str(UUID(case))
    require(lang in {"fr", "nl"}, "UNSUPPORTED_LANGUAGE")
    folder = parent / "synthetic-only"
    folder.mkdir(mode=0o700)
    env, *_ = install(folder, lang, dated=True, multi_era=True, case=case)
    cfg = legal_corpus_provider(env)(case)
    require(cfg and cfg.synthetic_test_dataset and len(cfg.records) == 4, "NOT_SYNTHETIC")
    olds = [r for r in cfg.records if r.version == "era-2020" and r.language == lang and r.article == "8.5"]
    require(len(olds) == 1, "OLD_FIXTURE")
    old = olds[0]
    label, when, sentinel = (
        ("Article 8.5 du Code civil", "version au 2022-01-01", "TEST: le cercle est rouge.")
        if lang == "fr" else ("Artikel 8.5 BW", "versie van kracht op 01/01/2022", "TEST: de cirkel is rood.")
    )
    require(sentinel in old.derived_text, "FIXTURE_SENTINEL")
    print("DEV_EDITION_PHASE SYNTHETIC_PACK_READY", flush=True)
    bundle = list(dossier_bundle(fixture=fixture_language(lang)))
    doc = Document()
    doc.add_paragraph(f"{label} : « {old.derived_text} » ({when}).")
    raw = io.BytesIO()
    doc.save(raw)
    bundle[0] = replace(bundle[0], content=raw.getvalue())
    return env, cfg, old, bundle


def select_and_sign(token, sessions, base, report, cfg, old, original_sha):
    from scripts.dossier_live_acceptance import json_request, request, verify_protected_signed_release
    from scripts.workspace_f6_live import fixture_export_grant

    parent = report["snapshot_hash"]
    rows = report["legal_check"]["rows"]
    require(len(rows) == 1 and rows[0]["reason"] == "edition_choice_required", "INITIAL_STATE")
    print("DEV_EDITION_PHASE PARENT_REQUIRES_SELECTION", flush=True)
    case, brief = (str(UUID(s)) for s in (report["case_id"], report["brief_id"]))
    ref = rows[0]["reference_id"]
    rid = str(uuid4())
    route = f"{base}/snapshots/{parent}/legal-edition-choices"
    choice = dict(request_id=rid, reference_id=ref, catalog_sha256=cfg.edition_catalog.sha256, edition_id="book-8-only-2020")
    owner = str(sessions["owner"].user_id)
    expected_choice = {**choice, "actor_id": owner, "parent_snapshot_hash": parent}
    for role in ("ungranted", "foreign"):
        denied, _ = request(sessions[role].access_token, "POST", route, choice)
        require(denied in (403, 404), "EDITION_REVIEWER_SCOPE")
    require(json_request(token, "GET", base + "?snapshot_hash=" + parent) == report, "UNAUTHORIZED_PARENT_CHANGE")
    selected = json_request(token, "POST", route, choice)
    child = selected["snapshot_hash"]
    require(child != parent and re.fullmatch(r"[0-9a-f]{64}", child), "CHILD_HASH")
    require(selected == {**expected_choice, "snapshot_hash": child}, "CHOICE_RECEIPT")
    require(json_request(token, "POST", route, choice) == selected, "IDEMPOTENT_REPLAY")
    frozen = json_request(token, "GET", base + "?snapshot_hash=" + child)
    row = frozen["legal_check"]["rows"][0]
    require(frozen["snapshot_hash"] == child and row["status"] == "PASS" and row["source_sha256"] == old.derived_sha256
            and row["reference_id"] == ref and row["edition_resolution"]["applicability"] == "human_review_required",
            "HISTORICAL_BINDING")
    historic = json_request(token, "GET", base + "/history/" + parent)
    require(historic["mode"] == "historical_read_only" and historic["report"] == report,
            "PARENT_NOT_PRESERVED")
    print("DEV_EDITION_PHASE CHILD_AND_PARENT_VERIFIED", flush=True)
    receipt = row["reviewed_provenance"]["publication_digests"][0]
    require(receipt in cfg.reviewed_provisions.by_record[old.key].publication_digests, "PUBLICATION_RECEIPT")
    viewer = f"{base}/snapshots/{child}/legal/{ref}/publications/{receipt}"
    meta = json_request(token, "GET", viewer + "/metadata")
    status, pdf = request(token, "GET", viewer + "/original")
    require(status == 200 and pdf.startswith(b"%PDF-") and hashlib.sha256(pdf).hexdigest() == meta["original_sha256"]
            and meta["snapshot_hash"] == child and meta["reference_id"] == ref and meta["receipt_sha256"] == receipt
            and meta["byte_length"] == len(pdf) and (meta["physical_page"], meta["printed_page"]) == (1, "T-1"),
            "PUBLICATION_READBACK")
    print("DEV_EDITION_PHASE PUBLICATION_READBACK", flush=True)
    projection = statutory_evidence(frozen)
    require(projection["dataset_scope"] == "synthetic_fixture_not_authority"
            and projection["reviewed_manifest_sha256"] == cfg.reviewed_manifest_sha256
            and [r.get("lawyer_edition_choice") for r in projection["rows"]] == [expected_choice], "MANIFEST_SCOPE")
    req = str(uuid4())
    json_request(token, "POST", base + "/reviews", {
        "snapshot_hash": child, "reference_id": ref, "request_id": req,
        "decision": "CONFIRMED_QUALIFIED", "rationale": "Synthetic test only; legal applicability not decided.",
        "reviewed_region_ids": [],
    })
    print("DEV_EDITION_PHASE CHILD_REVIEW_RECORDED", flush=True)
    run = os.environ["CASEPROOF_P3_RUN_ID"]
    admin = os.environ["CASEPROOF_DEV_AUTH_ADMIN_KEY"]
    try:
        fixture_export_grant(admin, run, owner, case, True)
        exported = json_request(token, "GET", base + "/export?snapshot_hash=" + child)
        require([d["request_id"] for d in exported["human_decisions"]] == [req], "REVIEW_RECORD")
        # Never rely on an HTTP 200, local recomputation of a release, or preview instead of real downloaded bytes.
        release = verify_protected_signed_release(token, sessions, base, exported, complete_single_finding=True)
        print("DEV_EDITION_PHASE RELEASE_DOWNLOADED", flush=True)
        rid2 = release["release_id"]
        frozen_release = json_request(token, "GET", f"{base}/releases/{rid2}")
        status, word = request(token, "GET", f"{base}/releases/{rid2}/artifacts/docx")
        require(status == 200, "DOCX_DOWNLOAD")
        signer = DossierStore(os.environ["CASEPROOF_DEV_PUBLISHABLE_KEY"],
                              hmac_secret=os.environ["CASEPROOF_RECEIPT_HMAC_SECRET"])
        verify_signed_export_artifact(
            frozen_release["manifest"], word, kind="docx", verify_receipt=signer.verify_receipt,
            expected_case_id=case, expected_brief_id=brief, expected_release_id=rid2,
            expected_snapshot_hash=child, expected_source_sha256=original_sha,
            expected_review_request_ids=[req], expected_statutory_evidence=projection,
        )
        paras = " ".join(p.text for p in Document(io.BytesIO(word)).paragraphs)
        require("book-8-only-2020" in paras and "not legal authority" in paras, "DOCX_EDITION")
        public = dict(commit=os.environ["GITHUB_SHA"], language=old.language, parent=parent, child=child,
                      reference=ref, request=rid, release=rid2, original_docx_sha256=original_sha,
                      signed_docx_sha256=hashlib.sha256(word).hexdigest(), publication_sha256=meta["original_sha256"],
                      zero_paid_ai_calls=True)
        print("DEV_EDITION_SIGNED_RESULT " + json.dumps(public, sort_keys=True), flush=True)
    finally:
        fixture_export_grant(admin, run, owner, case, False)
