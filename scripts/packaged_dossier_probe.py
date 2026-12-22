"""Synthetic-only packaged acceptance journey over the public HTTPS boundary."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import secrets
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from docx import Document
from playwright.sync_api import sync_playwright
from reportlab.pdfgen.canvas import Canvas

from apps.api.access_control import InvalidBearer
from apps.api.supabase_auth_verifier import SupabaseAuthUserVerifier
from scripts.local_signed_original_acceptance import LocalStackEndpoint, _json_post, _session, _user


def bundle() -> dict[str, Any]:
    files = []

    def add(role: str, filename: str, media: str, data: bytes) -> None:
        files.append(dict(role=role, filename=filename, media_type=media,
                          sha256=hashlib.sha256(data).hexdigest(), byte_length=len(data),
                          content_base64=base64.b64encode(data).decode()))

    doc = Document()
    doc.add_paragraph("Voir Pièce 1, PDF p. 1.")
    out = io.BytesIO()
    doc.save(out)
    add("draft", "draft.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        out.getvalue())
    add("inventory", "inventory.txt", "text/plain", "Pièce 1 - Offre\nPièce 2 - Facture".encode())
    for i in (1, 2):
        out = io.BytesIO()
        pdf = Canvas(out)
        pdf.drawString(72, 720, f"CaseProof synthetic exhibit {i}")
        pdf.showPage()
        pdf.save()
        add("exhibit", f"exhibit{i}.pdf", "application/pdf", out.getvalue())
    return {"request_id": str(uuid4()), "files": files}


def exercise(
    endpoint: LocalStackEndpoint,
    origin: str,
    ref: str,
    *,
    direct_write_probe: Callable[[dict[str, object]], int] | None = None,
) -> None:
    run = str(uuid4())
    password = secrets.token_urlsafe(32)
    email = f"cp-{run}@example.invalid"
    owner = _user(endpoint, email, password)
    token = _session(endpoint, email, password, owner)

    class NoLookup:
        def get_verified_user(self, jwt: str) -> dict[str, object]:
            raise AssertionError("Unexpected lookup for local issuer")

    try:
        SupabaseAuthUserVerifier(ref, NoLookup()).verify_bearer(token)
    except InvalidBearer as exc:
        assert "issuer" in str(exc)
    else:
        raise AssertionError("Wrong issuer accepted")
    print("Wrong issuer rejected", flush=True)

    def admin(name: str, **data: Any) -> None:
        code, raw = endpoint.request("POST", "/rest/v1/rpc/caseproof_" + name, admin=True,
                                     payload=json.dumps({"p_run": run, **data}).encode())
        if code != 200 or raw.strip() == b"false":
            raise RuntimeError(f"Synthetic fixture {name} failed ({code})")

    def record(kind: str, resource: str) -> None:
        admin("m05_registry", p_action="record", p_kind=kind, p_resource=resource,
              p_state="CREATED", p_cutoff=None)

    record("run", run)
    record("auth_user", "owner:" + owner)
    guest = _user(endpoint, "g-" + email, password)
    foreign = _user(endpoint, "f-" + email, password)
    org = _json_post(endpoint, "/rest/v1/rpc/caseproof_dev_journey_setup", {
        "p_run": run, "p_owner": owner, "p_guest": guest, "p_foreign": foreign,
    }, admin=True)["org_id"]
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch()
        page = browser.new_page(ignore_https_errors=True, locale="en-US")
        page.goto(origin + "/workspace/")
        page.get_by_label("Email address").fill(email)
        page.get_by_label("Password", exact=True).fill(password)
        with page.expect_response(origin + "/v2/workspace/session") as response:
            page.get_by_role("button", name="Sign in", exact=True).click()
        if response.value.status != 200:
            raise RuntimeError(f"Packaged login failed ({response.value.status})")
        bearer = response.value.json()["access_token"]
        page.get_by_text("Permitted matters").first.wait_for()
        print("Packaged browser authenticated", flush=True)

        def api(path: str, body: dict[str, Any] | None = None, *, snapshot: str = "",
                binary: bool = False) -> Any:
            headers = {"Authorization": "Bearer " + bearer, "Origin": origin}
            if snapshot:
                headers["If-Match"] = "snapshot_id:" + snapshot
                if body and "request_id" in body:
                    headers["Idempotency-Key"] = body["request_id"]
            result = page.request.fetch(origin + path, method="POST" if body is not None else "GET",
                                        headers=headers, data=body, timeout=120000, max_redirects=0)
            if not result.ok:
                stage = path.split("?")[0].split("/")[-1]
                raise RuntimeError(f"Packaged operation {stage} failed ({result.status})")
            return result.body() if binary else result.json()

        intake = "/v2/workspace/intake/matters"
        case = api(intake, {"org_id": org, "request_id": str(uuid4()), "name": "Synthetic dossier"})["case_id"]
        intake += "/" + case
        record("matter", case)
        admin("rights_fixture_grant", p_case=case, p_owner=owner)
        admin("f6_fixture_export_grant", p_owner=owner, p_case=case, p_enable=True)
        cmd = bundle()
        reserved = api(intake + "/reservations", cmd)
        for row in reserved["sources"]:
            path = f"/v2/matters/{case}/sources/{row['document_id']}/versions/{row['version_id']}/rights"
            version = api(path)["recorded"]["policy_version"]
            api(path, {"expected_version": version, "request_id": str(uuid4()),
                       "authorization_reference": "Synthetic fixture only", "process": True, "export": True})
        state = api(intake + "/sources", cmd)
        assert state["readback_complete"] and len(state["sources"]) == 4
        print("DOCX and PDF originals verified", flush=True)
        original_brief = state["brief_id"]
        for revision in range(2):
            brief = state["brief_id"]
            base = f"/v2/matters/{case}/briefs/{brief}/dossier"
            exhibits = sorted((s for s in state["sources"] if s["role"] == "exhibit"),
                              key=lambda row: row["filename"])
            entries = [{"label": "piece", "number": str(i), "source_version_id": row["version_id"],
                        "pages": [{"space": "printed", "label": "1", "pdf_page": 1,
                                   "rationale": "Synthetic page mapping"}]}
                       for i, row in enumerate(exhibits, 1)]
            api(base + "/confirmation", {"request_id": str(uuid4()), "inventory_complete": True,
                                         "entries": entries, "bundle_signature": state["bundle_signature"]})
            report = api(base)
            snapshot = report["snapshot_hash"]
            assert report["findings"]
            assert report["findings"][0]["pdf_page"] == 1
            assert report["coverage"]["visual_pages_attempted"] == 1
            assert report["coverage"]["visual_pages_completed"] == 1
            print("Verified physical page and remote visual inspection", flush=True)
            for finding in report["findings"]:
                rid = finding["reference_id"]
                regions = finding.get("visual_assessment", {}).get("regions", [])
                api(base + "/reviews", {
                    "snapshot_hash": snapshot, "reference_id": rid, "request_id": str(uuid4()),
                    "decision": "CONFIRMED_QUALIFIED", "rationale": "Synthetic reviewer qualification",
                    "reviewed_region_ids": [r["region_id"] for r in regions],
                }, snapshot=snapshot)
            if not revision:
                rid = report["findings"][0]["reference_id"]
                anchor = api(f"{base}/snapshots/{snapshot}/references/{rid}/correction-anchor")
                anchor.pop("brief_version_id")
                anchor["after"] = anchor["before"].replace("1", "2", 1)
                assert anchor["after"] != anchor["before"]
                preview_change = api(base + "/corrections/preview", anchor, snapshot=snapshot)
                assert preview_change["committed"] is False
                change = api(base + "/corrections/commit", {**anchor, "request_id": str(uuid4())},
                             snapshot=snapshot)
                state = api(intake)
                assert change["committed"] and state["brief_id"] != original_brief
                print("Correction persisted", flush=True)

        preview = api(base + "/releases/preview?snapshot_hash=" + snapshot)
        assert preview["can_release"] and preview["review_count"] > 0
        partial = not preview["release_ready"]
        release_id = str(uuid4())
        receipt = api(base + "/releases", {
            "release_id": release_id, "snapshot_hash": snapshot, "release_acknowledged": True,
            "acknowledgement_version": preview["acknowledgement_version"],
            "release_type": "partial_review" if partial else "complete_review",
            "partial_acknowledged": partial,
        })
        assert receipt["state"] == "released" and len(receipt["manifest"]["server_receipt"]) == 64
        path = base + "/releases/" + release_id
        assert api(path)["manifest"] == receipt["manifest"]
        artifact = api(path + "/artifacts/docx", binary=True)
        artifact_json = api(path + "/artifacts/json", binary=True)
        artifact_md = api(path + "/artifacts/markdown", binary=True)
        Document(io.BytesIO(artifact))
        historical = api(base + "/history/" + snapshot)
        assert historical["mode"] == "historical_read_only"
        assert historical["report"]["snapshot_hash"] == snapshot
        assert api(path + "/artifacts/docx", binary=True) == artifact
        print("Rechecked and reopened", "partial" if partial else "complete", "release", flush=True)

        # Idempotent retry of the same release_id succeeds; conflicting scope fails 409.
        replay_body = {
            "release_id": release_id, "snapshot_hash": snapshot, "release_acknowledged": True,
            "acknowledgement_version": preview["acknowledgement_version"],
            "release_type": "partial_review" if partial else "complete_review",
            "partial_acknowledged": partial,
        }
        assert api(base + "/releases", replay_body)["manifest"] == receipt["manifest"]
        conflict_res = page.request.fetch(
            origin + base + "/releases",
            method="POST",
            headers={"Authorization": "Bearer " + bearer, "Origin": origin},
            data={**replay_body, "release_type": "complete_review" if partial else "partial_review",
                  "partial_acknowledged": not partial},
            timeout=60000,
            max_redirects=0,
        )
        assert conflict_res.status == 409, f"Expected 409 on conflicting release retry, got {conflict_res.status}"

        def login_packaged(user_email: str) -> str:
            res = page.request.post(
                origin + "/v2/workspace/session",
                headers={"Origin": origin, "Sec-Fetch-Site": "same-origin"},
                data={"email": user_email, "password": password},
                timeout=30000,
                max_redirects=0,
            )
            if not res.ok:
                raise RuntimeError(f"Packaged secondary login failed ({res.status})")
            return str(res.json()["access_token"])

        guest_token = login_packaged("g-" + email)
        foreign_token = login_packaged("f-" + email)

        # Unauthorized foreign & guest users are denied on export release via HTTP and write-authorizer.
        for other_label, other_token in (("foreign", foreign_token), ("guest", guest_token)):
            denied = page.request.fetch(
                origin + base + "/releases",
                method="POST",
                headers={"Authorization": "Bearer " + other_token, "Origin": origin},
                data={**replay_body, "release_id": str(uuid4())},
                timeout=60000,
                max_redirects=0,
            )
            assert denied.status == 404, f"Expected masked 404 for {other_label} release, got {denied.status}"
            if direct_write_probe is not None:
                status = direct_write_probe({
                    "path": "/v1/writes/draft-activate",
                    "bearer": other_token,
                    "body": {
                        "case_id": case,
                        "request_id": str(uuid4()),
                        "command_sha256": "1" * 64,
                        "original_sha256": "2" * 64,
                        "byte_length": 100,
                    },
                })
                assert status == 403, f"Expected 403 from write-authorizer for {other_label}, got {status}"

        # Revoke owner's export:request grant and prove immediate denial on the same still-valid JWT.
        admin("f6_fixture_export_grant", p_owner=owner, p_case=case, p_enable=False)
        revoked_res = page.request.fetch(
            origin + base + "/releases",
            method="POST",
            headers={"Authorization": "Bearer " + bearer, "Origin": origin},
            data={**replay_body, "release_id": str(uuid4())},
            timeout=60000,
            max_redirects=0,
        )
        assert revoked_res.status == 404, f"Expected masked 404 after export revoke, got {revoked_res.status}"
        if direct_write_probe is not None:
            revoked_wa = direct_write_probe({
                "path": "/v1/writes/export-release",
                "bearer": bearer,
                "body": {
                    "case_id": case,
                    "release_id": release_id,
                    "manifest": receipt["manifest"],
                    "human_decisions": [{"probe": i} for i in range(receipt["manifest"]["review_count"])],
                    "contents": {
                        "docx": base64.b64encode(artifact).decode("ascii"),
                        "json": base64.b64encode(artifact_json).decode("ascii"),
                        "markdown": base64.b64encode(artifact_md).decode("ascii"),
                    },
                },
            })
            assert revoked_wa == 403, f"Expected 403 from write-authorizer after revoke, got {revoked_wa}"
        print("Negative authz, idempotency, conflict, and revocation checks verified", flush=True)
        browser.close()
