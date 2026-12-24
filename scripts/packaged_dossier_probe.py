"""Synthetic-only AI-enabled browser-only acceptance journey over HTTPS (PR #285)."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import secrets
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

from docx import Document
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Request, sync_playwright
from reportlab.pdfgen.canvas import Canvas

from apps.api.access_control import InvalidBearer
from apps.api.requesty_legal_review import DOSSIER_REQUESTY_DESTINATION
from apps.api.review_content_grants import REVIEW_CONSENT_TERMS
from apps.api.supabase_auth_verifier import SupabaseAuthUserVerifier
from scripts.browser_check_capture import capture_checks
from scripts.browser_review_metrics import disposition, exhibit_pages, independent_reports
from scripts.local_signed_original_acceptance import LocalStackEndpoint, _json_post, _session, _user

_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _write_synthetic_files(target_dir: Path) -> dict[str, Path]:
    doc = Document()
    doc.add_paragraph(
        "Voir Pièce 1, PDF p. 1 : le montant de l'offre s'élève à 10 000 EUR sans preuve de paiement."
    )
    doc.add_paragraph(
        "Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. » "
        "Donc la demande est fondée sans preuve."
    )
    doc.add_paragraph(
        "La partie adverse a reconnu sa responsabilité intégrale lors de la réunion du 15 avril."
    )
    doc.add_paragraph("En vertu de l’article 7.1 du contrat cadre, le paiement est dû.")
    doc.add_paragraph("Krachtens artikel 7.1 van de raamovereenkomst is betaling vereist.")
    draft_path = target_dir / "draft.docx"
    doc.save(str(draft_path))

    inventory_path = target_dir / "inventory.txt"
    inventory_path.write_text("Pièce 1 - Offre de prix\nPièce 2 - Facture\n", encoding="utf-8")

    exhibit_texts = {
        1: "CaseProof synthetic exhibit 1 - Offre de prix de 10 000 EUR sans preuve de paiement.",
        2: "CaseProof synthetic exhibit 2 - Facture de 10 000 EUR emise le 12 mars.",
    }
    paths = {"draft": draft_path, "inventory": inventory_path}
    for idx in (1, 2):
        pdf_path = target_dir / f"exhibit{idx}.pdf"
        out = io.BytesIO()
        pdf = Canvas(out)
        pdf.drawString(72, 720, exhibit_texts[idx])
        pdf.showPage()
        pdf.save()
        pdf_path.write_bytes(out.getvalue())
        paths[f"exhibit{idx}"] = pdf_path
    return paths


def _record_all_source_rights_in_ui(page: Page, filenames: tuple[str, ...]) -> None:
    for filename in filenames:
        toggle = page.locator("button.source-rights-toggle", has_text="Manage processing rights").filter(
            has=page.locator(f'xpath=self::button[contains(@aria-label, "{filename}")]')
        )
        if toggle.count() == 0:
            toggle = page.locator(f'button.source-rights-toggle[aria-label$=": {filename}"]')
        toggle.first.click()
        panel = page.locator("section.source-rights-panel").filter(has_text=filename).first
        panel.locator('input[name="authorization_reference"]').fill("Synthetic fixture mandate")
        panel.get_by_label("Process (verify, extract text & OCR)").check()
        panel.get_by_label("Export within this matter").check()
        panel.get_by_role("button", name="Record processing rights (version 1)").click()
        panel.get_by_text("Processing rights saved and confirmed as version 1", exact=False).wait_for(
            timeout=30_000
        )


def _confirm_inventory_in_ui(page: Page) -> None:
    for num, filename in (("1", "exhibit1.pdf"), ("2", "exhibit2.pdf")):
        edit_btn = page.get_by_role("button", name=re.compile(rf"^(Edit|Editing) piece {num}$"))
        edit_btn.first.click()
        editor = page.locator(f'fieldset.inventory-editor-card[data-exhibit-key="piece:{num}"]').first
        editor.wait_for(timeout=30_000)
        editor.get_by_label("Preserved exhibit").select_option(label=filename)
        editor.locator('input[name="page-label"]').fill("1")
        editor.locator('input[name="pdf-page"]').fill("1")
        editor.locator('input[name="mapping-rationale"]').fill("Synthetic page mapping")
        editor.get_by_role("button", name="Add inspected mapping").click()
    page.get_by_label("I reviewed the inventory and declare it complete", exact=False).check()
    page.get_by_role("button", name="Save inventory confirmation").click()
    page.get_by_text("Inventory confirmation saved and freshly read back.", exact=False).wait_for(
        timeout=30_000
    )


def _select_report_tab(page: Page, pattern: str) -> None:
    tab = page.get_by_role("tab", name=re.compile(pattern, re.I)).first
    tab.wait_for(timeout=30_000)
    if tab.get_attribute("aria-selected") != "true":
        tab.click()


def _open_matter_catalog(page: Page) -> None:
    """Use the sole contextual navigation, including its collapsed mobile state."""
    journey = page.get_by_role("navigation", name="Matter workflow")
    journey.wait_for(timeout=30_000)
    matter_link = journey.get_by_role("link", name="Matter", exact=True)
    if not matter_link.is_visible():
        journey.locator("button.cockpit-journey-toggle").click()
    matter_link.click()
    page.wait_for_url(re.compile(r"/workspace/?$"), timeout=30_000)


def _review_exhibit_and_legal_in_ui(page: Page, *, rationale_suffix: str) -> None:
    _select_report_tab(page, r"^Verification\b")
    # 1. Inspect exhibit PDF page via pdfjs-dist and record human decision.
    review_section = page.locator('#inspection section.review-panel[aria-label="Human review"]').first
    review_section.wait_for(timeout=30_000)
    # Wait until SourceViewer invokes onInspected() and enables the disposition radios.
    qualified_radio = review_section.get_by_role("radio", name="Qualify the support")
    qualified_radio.wait_for(timeout=30_000)
    page.wait_for_function(
        """() => {
          const panel = document.querySelector('#inspection section.review-panel');
          if (!panel) return false;
          const radio = panel.querySelector('input[type="radio"][value="CONFIRMED_QUALIFIED"]');
          const fieldset = radio?.closest('fieldset');
          return Boolean(radio && !radio.disabled && (!fieldset || !fieldset.disabled));
        }""",
        timeout=30_000,
    )
    region_boxes = review_section.locator('fieldset input[type="checkbox"]')
    count = region_boxes.count()
    for idx in range(count):
        box = region_boxes.nth(idx)
        # Wait for SourceViewer to enable visual region checkboxes.
        box.wait_for(state="visible", timeout=30_000)
        page.wait_for_function(
            """(i) => {
              const panel = document.querySelector('#inspection section.review-panel');
              const boxes = panel?.querySelectorAll('fieldset input[type="checkbox"]');
              return Boolean(boxes && boxes[i] && !boxes[i].disabled);
            }""",
            arg=idx,
            timeout=30_000,
        )
        if not box.is_checked():
            box.check()
    qualified_radio.check()
    review_section.get_by_label("Rationale", exact=False).fill(
        f"Reviewed exhibit passage {rationale_suffix}"
    )
    review_section.get_by_role("button", name="Save human decision").click()
    review_section.get_by_text(
        "Decision saved and confirmed from the current signed ledger.", exact=False
    ).wait_for(timeout=30_000)

    # 2. Expand Article 8.5 legal finding, inspect, and confirm contradiction.
    _select_report_tab(page, r"^Legal sources\b")
    legal_section = page.locator('section[aria-labelledby="dossier-legal-heading"]').first
    legal_details = legal_section.locator("details").filter(has_text="Article 8.5").first
    if not legal_details.evaluate("(node) => node.open"):
        legal_details.locator("summary").first.click()
    legal_details.get_by_role("button", name="Review this legal finding").click()
    legal_details.get_by_label(
        "I inspected the frozen citation and its evidence or stated limitation."
    ).check()
    legal_review = legal_details.locator('section.review-panel[aria-label="Human review"]').first
    legal_review.get_by_role("radio", name="Confirm contradiction").check()
    legal_review.get_by_label("Rationale", exact=False).fill(
        f"Fabricated Art. 8.5 quote rejected despite AI disagreement {rationale_suffix}"
    )
    legal_review.get_by_role("button", name="Save human decision").click()
    legal_review.get_by_text(
        "Decision saved and confirmed from the current signed ledger.", exact=False
    ).wait_for(timeout=30_000)
    _select_report_tab(page, r"^Verification\b")


def _sign_in_browser(page: Page, origin: str, email: str, password: str) -> str:
    """Return the synthetic UI session actually used for the authenticated catalog.

    A response body is not guaranteed to remain readable across a document
    transition. Wait for the app to consume its own login, and observe only
    the authorization header of its successful same-origin catalog request.
    Never issue a second login, persist the credential, or print headers.
    """
    page.goto(origin + "/workspace/")
    page.get_by_label("Email address").fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    with page.expect_response(
        lambda res: res.url == origin + "/v2/workspace/matters" and res.request.method == "GET"
    ) as catalog:
        with page.expect_response(
            lambda res: res.url == origin + "/v2/workspace/session" and res.request.method == "POST"
        ) as login:
            page.get_by_role("button", name="Sign in", exact=True).click()
        if login.value.status != 200:
            raise RuntimeError(f"Packaged login failed ({login.value.status})")
    if catalog.value.status != 200:
        raise RuntimeError(f"Packaged authenticated catalog failed ({catalog.value.status})")
    authorization = catalog.value.request.header_value("authorization") or ""
    scheme, _, bearer = authorization.partition(" ")
    if scheme.casefold() != "bearer" or not bearer or any(c.isspace() for c in bearer):
        raise RuntimeError("Packaged catalog did not use a valid bearer header")
    page.get_by_text("Permitted matters").first.wait_for(timeout=30_000)
    return bearer


def _selected_disposition(
    page: Page, *, origin: str, case: str, brief: str, snapshot: str,
    source_kind: str, click: Callable[[], None],
) -> str:
    """Observe the actual one-shot browser POST, not a capability GET or a replay.

    Chromium can discard a response body on document transition. Read this one
    response while it is paused at delivery, then continue it unchanged. Keep only
    the verdict; no response payloads, headers or source excerpts enter logs.
    """
    base = f"{origin}/v2/matters/{case}/briefs/{brief}/dossier/snapshots/{snapshot}/deep-review"
    selected: list[str] = []
    observed: list[str | None] = []

    def observe_consent(request: Request) -> None:
        if request.method == "POST" and request.url == base + "/consent":
            body = request.post_data_json
            item = body.get("queue_item_id") if isinstance(body, dict) else None
            if isinstance(item, str) and re.fullmatch(r"lclaim-[0-9a-f]{32}", item):
                selected.append(item)

    def targets_selection(method: str, url: str) -> bool:
        return (method == "POST" and len(selected) == 1
                and url == f"{base}/claims/{selected[0]}/model-advisory")

    cdp = page.context.new_cdp_session(page)

    def inspect(event: dict[str, Any]) -> None:
        request = event["request"]
        rid = {"requestId": event["requestId"]}
        try:
            if not targets_selection(request["method"], request["url"]):
                return
            result = None
            if event.get("responseStatusCode") == 200:
                data = cdp.send("Fetch.getResponseBody", rid)
                raw = base64.b64decode(data["body"]) if data["base64Encoded"] else data["body"]
                envelope = json.loads(raw)
                if (envelope.get("schema") == "caseproof-selected-claim-advisory-v1"
                        and envelope.get("case_id") == case and envelope.get("brief_id") == brief
                        and envelope.get("snapshot_hash") == snapshot
                        and envelope.get("source_kind") == source_kind
                        and envelope.get("queue_item_id") == selected[0]
                        and envelope.get("tier1_override_permitted") is False):
                    value = disposition(envelope)
                    if value in ("possible_overstatement", "possibly_unsupported", "no_issue_suggested"):
                        result = value
            observed.append(result)
        except (ValueError, KeyError, TypeError, AttributeError, PlaywrightError):
            observed.append(None)
        finally:
            cdp.send("Fetch.continueRequest", rid)

    page.on("request", observe_consent)
    try:
        cdp.on("Fetch.requestPaused", inspect)
        cdp.send("Fetch.enable", {"patterns": [
            {"urlPattern": base + "/claims/*/model-advisory", "requestStage": "Response"},
        ]})
        with page.expect_response(lambda r: targets_selection(r.request.method, r.url)):
            click()
        if len(observed) != 1 or observed[0] is None:
            raise RuntimeError("Selected advisory was not an evaluated, revision-bound response")
        return observed[0]
    finally:
        page.remove_listener("request", observe_consent)
        cdp.detach()


def exercise(
    endpoint: LocalStackEndpoint,
    origin: str,
    ref: str,
    *,
    direct_write_probe: Callable[[dict[str, object]], int] | None = None,
    register_corpus: Callable[[str], None] | None = None,
    register_ai_classification: Callable[[str, str | None], None] | None = None,
    stub_state: Callable[[], dict[str, object]] | None = None,
    set_stub_fail_next: Callable[[int], None] | None = None,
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
        code, raw = endpoint.request(
            "POST",
            "/rest/v1/rpc/caseproof_" + name,
            admin=True,
            payload=json.dumps({"p_run": run, **data}).encode(),
        )
        if code != 200 or raw.strip() == b"false":
            raise RuntimeError(f"Synthetic fixture {name} failed ({code})")

    def record(kind: str, resource: str) -> None:
        admin(
            "m05_registry",
            p_action="record",
            p_kind=kind,
            p_resource=resource,
            p_state="CREATED",
            p_cutoff=None,
        )

    record("run", run)
    record("auth_user", "owner:" + owner)
    guest = _user(endpoint, "g-" + email, password)
    foreign = _user(endpoint, "f-" + email, password)
    _json_post(
        endpoint,
        "/rest/v1/rpc/caseproof_dev_journey_setup",
        {"p_run": run, "p_owner": owner, "p_guest": guest, "p_foreign": foreign},
        admin=True,
    )

    with tempfile.TemporaryDirectory(prefix="cpfiles") as files_tmp, sync_playwright() as runtime:
        paths = _write_synthetic_files(Path(files_tmp))
        browser = runtime.chromium.launch()
        context = browser.new_context(
            ignore_https_errors=True,
            locale="en-US",
            accept_downloads=True,
        )
        page = context.new_page()

        # 1. Browser login.
        bearer = _sign_in_browser(page, origin, email, password)
        print("Packaged browser authenticated", flush=True)

        # 2. Browser create matter.
        page.get_by_role("link", name="Create a private matter").click()
        org_select = page.get_by_label("Organization")
        org_select.wait_for(timeout=30_000)
        first_org_value = org_select.locator("option").nth(1).get_attribute("value") or ""
        assert first_org_value, "Expected at least one permitted organization"
        org_select.select_option(value=first_org_value)
        page.get_by_label("Matter title").fill("Synthetic AI Browser Dossier")
        page.get_by_role("button", name="Create matter").click()
        page.wait_for_url(re.compile(r"/workspace/matters/[0-9a-f-]{36}/sources"), timeout=30_000)
        case_match = _UUID_RE.search(page.url)
        assert case_match is not None, f"Could not parse case_id from {page.url}"
        case = case_match.group(0)
        record("matter", case)
        admin("rights_fixture_grant", p_case=case, p_owner=owner)
        admin("f6_fixture_export_grant", p_owner=owner, p_case=case, p_enable=True)
        if register_corpus is not None:
            register_corpus(case)
        if register_ai_classification is not None:
            register_ai_classification(case, "synthetic_demo")
        print("Matter created via browser UI", flush=True)

        # 3. Browser upload -> record processing & export rights on all 4 sources in UI -> verify readback.
        page.locator('input[name="file-0"]').set_input_files(str(paths["draft"]))
        page.locator('input[name="file-1"]').set_input_files(str(paths["inventory"]))
        page.locator('input[name="exhibits"]').set_input_files(
            [str(paths["exhibit1"]), str(paths["exhibit2"])]
        )
        page.get_by_role("button", name="Preserve or reconcile originals").click()
        # Wait for registered sources (either immediate readback complete or rights-gated reservation).
        page.locator("button.source-rights-toggle").first.wait_for(timeout=60_000)
        assert page.get_by_role("button", name="Sign in", exact=True).count() == 0
        _record_all_source_rights_in_ui(
            page, ("draft.docx", "inventory.txt", "exhibit1.pdf", "exhibit2.pdf")
        )
        readback_banner = page.get_by_text(
            "All originals passed fresh authorized hash readback.", exact=False
        )
        if readback_banner.count() == 0:
            page.get_by_role("button", name="Preserve or reconcile originals").click()
        readback_banner.wait_for(timeout=90_000)
        print("DOCX, inventory, PDFs uploaded and rights recorded via browser UI", flush=True)

        # 4. Browser inventory confirmation + explicit AI consent disclosure + Verify dossier.
        page.get_by_role("link", name="Review inventory and page mappings").click()
        page.get_by_role("heading", name="Confirm inventory").wait_for(timeout=30_000)
        _confirm_inventory_in_ui(page)
        if stub_state is not None:
            assert stub_state()["total_calls"] == 0, "Unexpected AI call before consent"
        page.get_by_text(
            "By choosing Verify dossier, you allow CaseProof to send the main text", exact=False
        ).wait_for(timeout=30_000)
        posted = capture_checks(page, origin=origin, case=case, click=page.get_by_role("button", name="Verify dossier").click)
        page.wait_for_url(re.compile(r"/workspace/matters/.+/briefs/.+\?snapshot=[0-9a-f]{64}"), timeout=90_000)
        initial_url = page.url
        initial_brief = re.search(r"/briefs/([0-9a-f-]{36})", initial_url).group(1)  # type: ignore[union-attr]
        initial_snapshot = re.search(r"snapshot=([0-9a-f]{64})", initial_url).group(1)  # type: ignore[union-attr]

        # 5. Verify deterministic findings + Luna Pass 1 & Pass 2 extraction.
        _select_report_tab(page, r"^Legal sources\b")
        legal_section = page.locator('section[aria-labelledby="dossier-legal-heading"]').first
        legal_section.get_by_text("Article 8.5", exact=False).first.wait_for(timeout=30_000)
        assert legal_section.locator("summary").filter(has_text="7.1").count() == 0
        _select_report_tab(page, r"^AI review\b")
        deep_section = page.locator('section[aria-label="Passages to review"]').first
        deep_section.wait_for(timeout=60_000)
        deep_section.get_by_text("Pass 2 omission candidates", exact=False).wait_for(timeout=60_000)
        deep_section.get_by_text(
            "Engine rejection cannot be cleared or downgraded by any AI opinion.", exact=False
        ).wait_for(timeout=30_000)
        deep_section.locator("li p").get_by_text("Pass 2 omission", exact=False).first.wait_for(
            timeout=30_000
        )
        if stub_state is not None:
            st = stub_state()
            assert st["luna_pass1_calls"] == 1 and st["luna_pass2_calls"] == 1, f"Unexpected Luna calls: {st}"
            assert st["decision1_calls"] == 0, f"Unexpected automatic Decision-1 call: {st}"
        print("Deterministic checks + Luna Pass 1 & Pass 2 verified via browser UI", flush=True)

        # 6. Separate per-selection Decision-1 consent on Art. 8.5 (disagreement banner) & exhibit 1.
        art_item = deep_section.locator("li").filter(has_text="Article 8.5").first
        legal_result = _selected_disposition(
            page, origin=origin, case=case, brief=initial_brief, snapshot=initial_snapshot,
            source_kind="law", click=art_item.get_by_role("button", name="Examine link to source").click,
        )
        assert legal_result == "no_issue_suggested"
        art_item.get_by_text(
            "Conflict: Decision-1 flagged no issue, but the engine rejection remains authoritative and unchanged.",
            exact=False,
        ).wait_for(timeout=30_000)
        art_item.get_by_text("FAIL", exact=False).first.wait_for(state="visible")
        snapshot_resp = context.request.get(
            f"{origin}/v2/matters/{case}/briefs/{initial_brief}/dossier?snapshot_hash={initial_snapshot}",
            headers={"Authorization": f"Bearer {bearer}"},
        )
        assert snapshot_resp.ok, f"Snapshot readback failed ({snapshot_resp.status})"
        report = independent_reports([posted, ("GET", snapshot_resp.url, snapshot_resp.json())], case, initial_brief, initial_snapshot)
        rows = report["legal_check"]["rows"]
        assert any(row["article"] == "8.5" and row["status"] == "FAIL" for row in rows)
        assert not any("7.1" in row["citation"] for row in rows)
        pages = exhibit_pages(report)
        assert any(page == 1 for page, _ in pages)
        print(f"Snapshot exhibits={len(pages)} mapped={sum(p is not None for p, _ in pages)} "
              f"requested={sum(label is not None for _, label in pages)} legal_disposition={legal_result}", flush=True)

        exhibit_item = deep_section.locator("li").filter(has_text="Pièce 1").first
        assert _selected_disposition(
            page, origin=origin, case=case, brief=initial_brief, snapshot=initial_snapshot,
            source_kind="exhibit", click=exhibit_item.get_by_role("button", name="Examine link to source").click,
        ) == "possibly_unsupported"
        exhibit_item.get_by_text(
            "The source may not establish this claim", exact=False
        ).wait_for(timeout=30_000)
        if stub_state is not None:
            st = stub_state()
            assert st["decision1_calls"] == 2 and st["total_calls"] == 4, f"Unexpected AI totals: {st}"
        print("Decision-1 per-selection consent + AI-vs-engine disagreement banner verified", flush=True)

        # 7. Browser human review on initial revision (exhibit + legal).
        _review_exhibit_and_legal_in_ui(page, rationale_suffix="(initial)")
        print("Human review recorded on initial revision via browser UI", flush=True)

        # 8. Browser Word correction (Pièce 1 -> Pièce 2) via write-authorizer draft_activate + recheck.
        correction = page.locator('section.correction-card[aria-label="Correction preview and recheck"]').first
        correction.wait_for(timeout=30_000)
        correction.get_by_role("button", name="Refresh saved human review receipt").click()
        before_text = correction.get_by_label("Exact original text", exact=False).input_value()
        replacement_text = before_text.replace("1", "2", 1)
        assert replacement_text != before_text, f"Unexpected correction target text: {before_text!r}"
        correction.get_by_label("Replacement text", exact=False).fill(replacement_text)
        preview_btn = correction.get_by_role("button", name="Validate exact preview")
        page.wait_for_function(
            """() => {
              const card = document.querySelector('section.correction-card');
              const btn = Array.from(card?.querySelectorAll('button') ?? []).find(
                (b) => b.textContent?.trim() === 'Validate exact preview'
              );
              return Boolean(btn && !btn.disabled);
            }""",
            timeout=30_000,
        )
        preview_btn.click()
        correction.get_by_text("Verified bounded text diff and derivative digest only.", exact=False).wait_for(
            timeout=30_000
        )
        commit_btn = correction.get_by_role("button", name="Explicitly commit and activate new draft")
        page.wait_for_function(
            """() => {
              const card = document.querySelector('section.correction-card');
              const btn = Array.from(card?.querySelectorAll('button') ?? []).find(
                (b) => b.textContent?.trim() === 'Explicitly commit and activate new draft'
              );
              return Boolean(btn && !btn.disabled);
            }""",
            timeout=30_000,
        )
        commit_btn.click()
        correction.get_by_text("New draft activated.", exact=False).wait_for(timeout=60_000)
        correction.get_by_role("button", name="Recheck activated draft").click()
        correction.get_by_role("button", name="Open rechecked report").wait_for(timeout=90_000)
        correction.get_by_role("button", name="Open rechecked report").click()
        page.wait_for_url(re.compile(r"/workspace/matters/.+/briefs/.+\?snapshot=[0-9a-f]{64}"), timeout=30_000)
        corrected_brief = re.search(r"/briefs/([0-9a-f-]{36})", page.url).group(1)  # type: ignore[union-attr]
        assert corrected_brief != initial_brief, "Expected a new draft version ID after correction"

        # Verify old AI opinions invalidated & ZERO automatic AI calls fired.
        _select_report_tab(page, r"^AI review\b")
        page.get_by_text(
            "no recorded authorization covers this revision", exact=False
        ).wait_for(timeout=30_000)
        if stub_state is not None:
            assert stub_state()["total_calls"] == 4, (
                f"Automatic AI call occurred after correction/recheck: {stub_state()}"
            )
        print("Word correction invalidated AI opinions with zero automatic calls", flush=True)

        # 9. Browser reconfirm inventory + non-silent provider error check (zero auto-retries).
        page.locator("details.header-actions-menu summary").click()
        page.get_by_role("link", name="Reconfirm inventory and page mappings").click()
        page.get_by_role("heading", name="Confirm inventory").wait_for(timeout=30_000)
        _confirm_inventory_in_ui(page)
        if set_stub_fail_next is not None:
            set_stub_fail_next(1)
        page.get_by_role("button", name="Verify dossier").click()
        page.wait_for_url(re.compile(r"/workspace/matters/.+/briefs/.+\?snapshot=[0-9a-f]{64}"), timeout=90_000)
        _select_report_tab(page, r"^AI review\b")
        page.get_by_text(
            "could not finish due to a provider error", exact=False
        ).wait_for(timeout=30_000)
        if stub_state is not None:
            st = stub_state()
            assert st["total_calls"] == 5 and st["error_calls"] == 1, (
                f"Expected exactly 1 failed AI attempt (zero retries), got {st}"
            )
        print("Provider outage rendered visibly with zero automatic retries", flush=True)

        # Review corrected revision findings (Pièce 2 + Art. 8.5) and capture final snapshot/brief.
        _review_exhibit_and_legal_in_ui(page, rationale_suffix="(corrected)")
        snapshot = re.search(r"snapshot=([0-9a-f]{64})", page.url).group(1)  # type: ignore[union-attr]
        brief = re.search(r"/briefs/([0-9a-f-]{36})", page.url).group(1)  # type: ignore[union-attr]
        base = f"/v2/matters/{case}/briefs/{brief}/dossier"

        # 10. Browser ExportsScreen release -> download DOCX -> verify SHA-256 -> reopen OOXML & historical.
        page.locator("details.header-actions-menu summary").click()
        page.get_by_role("link", name="Reviewed exports and historical downloads").click()
        page.get_by_role("heading", name="Preview release scope").wait_for(timeout=30_000)
        page.get_by_role("button", name="Review release details").click()
        with page.expect_response(
            lambda r: r.url == origin + base + "/releases" and r.request.method == "POST"
        ) as release_resp:
            page.get_by_role("button", name="Acknowledge and create release").click()
        if release_resp.value.status != 200:
            raise RuntimeError(f"Browser export release failed ({release_resp.value.status})")
        # A release has an authoritative GET. Reopen the exact ID sent by the UI,
        # not "latest"; a document switch cannot discard the stored receipt.
        submitted = release_resp.value.request.post_data_json
        release_id = str(submitted["release_id"])
        assert _UUID_RE.fullmatch(release_id) and submitted["snapshot_hash"] == snapshot
        read = context.request.get(
            f"{origin}{base}/releases/{release_id}", headers={"Authorization": f"Bearer {bearer}"},
            max_redirects=0,
        )
        assert read.status == 200, f"Browser release readback failed ({read.status})"
        receipt = read.json()
        assert receipt["release_id"] == release_id and receipt["snapshot_hash"] == snapshot
        assert receipt["state"] == "released" and len(receipt["manifest"]["server_receipt"]) == 64
        expected_docx_sha = str(receipt["manifest"]["artifacts"]["docx"]["sha256"])

        download_btn = page.get_by_role("button", name="Verify SHA-256 and download DOCX")
        select_btn = page.get_by_role("button", name=f"Select release {release_id[:8]}")
        download_btn.or_(select_btn).first.wait_for(timeout=30_000)
        if download_btn.count() == 0:
            select_btn.click()
        download_btn.wait_for(timeout=30_000)
        with page.expect_download() as dl_info:
            download_btn.click()
        downloaded_path = dl_info.value.path()
        assert downloaded_path is not None
        docx_bytes = Path(downloaded_path).read_bytes()
        actual_docx_sha = hashlib.sha256(docx_bytes).hexdigest()
        assert actual_docx_sha == expected_docx_sha, (
            f"Downloaded DOCX SHA-256 mismatch: {actual_docx_sha} != {expected_docx_sha}"
        )
        reopened_doc = Document(io.BytesIO(docx_bytes))
        exported_text = "\n".join(p.text for p in reopened_doc.paragraphs)
        assert "Pièce 2" in exported_text, "Corrected reference missing from exported DOCX"
        print("Browser-downloaded DOCX verified against manifest SHA-256 and reopened", flush=True)

        # Navigate via in-app catalog links (memory-only session clears on full reload).
        _open_matter_catalog(page)
        page.locator(f'li[data-case-id="{case}"] a.matter-table-row').click()
        page.locator("a.report-table-row").filter(has_text=initial_snapshot).first.click()
        page.get_by_text("Historical report · read-only", exact=False).wait_for(timeout=30_000)
        print("Historical read-only report reopened via browser UI", flush=True)

        # 10b. Verify per-dossier confidentiality isolation & live reclassification on the same stack.
        if register_ai_classification is not None:
            _open_matter_catalog(page)
            page.get_by_role("link", name="Create a private matter").click()
            conf_org = page.get_by_label("Organization")
            conf_org.wait_for(timeout=30_000)
            conf_org.select_option(value=first_org_value)
            page.get_by_label("Matter title").fill("Confidential Client Dossier (AI Blocked)")
            page.get_by_role("button", name="Create matter").click()
            page.wait_for_url(re.compile(r"/workspace/matters/[0-9a-f-]{36}/sources"), timeout=30_000)
            conf_match = _UUID_RE.search(page.url)
            assert conf_match is not None, f"Could not parse confidential case_id from {page.url}"
            conf_case = conf_match.group(0)
            record("matter", conf_case)
            admin("rights_fixture_grant", p_case=conf_case, p_owner=owner)
            admin("f6_fixture_export_grant", p_owner=owner, p_case=conf_case, p_enable=True)
            # Deliberately omit conf_case from the server AI classification map (fails closed to confidential_client).
            page.locator('input[name="file-0"]').set_input_files(str(paths["draft"]))
            page.locator('input[name="file-1"]').set_input_files(str(paths["inventory"]))
            page.locator('input[name="exhibits"]').set_input_files(
                [str(paths["exhibit1"]), str(paths["exhibit2"])]
            )
            page.get_by_role("button", name="Preserve or reconcile originals").click()
            page.locator("button.source-rights-toggle").first.wait_for(timeout=60_000)
            _record_all_source_rights_in_ui(
                page, ("draft.docx", "inventory.txt", "exhibit1.pdf", "exhibit2.pdf")
            )
            conf_readback = page.get_by_text(
                "All originals passed fresh authorized hash readback.", exact=False
            )
            if conf_readback.count() == 0:
                page.get_by_role("button", name="Preserve or reconcile originals").click()
            conf_readback.wait_for(timeout=90_000)
            page.get_by_role("link", name="Review inventory and page mappings").click()
            page.get_by_role("heading", name="Confirm inventory").wait_for(timeout=30_000)
            _confirm_inventory_in_ui(page)
            page.wait_for_timeout(300)
            assert page.get_by_text(
                "By choosing Verify dossier, you allow CaseProof to send the main text", exact=False
            ).count() == 0, "Unexpected AI consent disclosure on confidential dossier"
            assert page.get_by_role("button", name="Verify dossier").count() == 0, (
                "Unexpected AI Verify dossier button on confidential dossier"
            )
            page.get_by_role("button", name="Run explicit check").click()
            page.wait_for_url(re.compile(r"/workspace/matters/.+/briefs/.+\?snapshot=[0-9a-f]{64}"), timeout=90_000)
            conf_brief = re.search(r"/briefs/([0-9a-f-]{36})", page.url).group(1)  # type: ignore[union-attr]
            conf_snap = re.search(r"snapshot=([0-9a-f]{64})", page.url).group(1)  # type: ignore[union-attr]
            _select_report_tab(page, r"^Legal sources\b")
            page.locator('section[aria-labelledby="dossier-legal-heading"]').first.wait_for(timeout=30_000)
            assert page.get_by_role("button", name="Sign in", exact=True).count() == 0
            conf_base = f"/v2/matters/{conf_case}/briefs/{conf_brief}/dossier"
            conf_headers = {"Authorization": "Bearer " + bearer, "Origin": origin}
            conf_if_match = {**conf_headers, "If-Match": f"snapshot_id:{conf_snap}"}
            assert page.request.fetch(
                origin + conf_base + "/deep-review/consent-policy", method="GET",
                headers=conf_headers, timeout=30000, max_redirects=0,
            ).status == 404
            assert page.request.fetch(
                origin + conf_base + f"/snapshots/{conf_snap}/deep-review/consent", method="POST",
                headers=conf_if_match,
                data={
                    "terms_version": REVIEW_CONSENT_TERMS,
                    "destination": DOSSIER_REQUESTY_DESTINATION,
                    "queue_item_id": None,
                },
                timeout=30000, max_redirects=0,
            ).status == 404
            assert page.request.fetch(
                origin + conf_base + f"/snapshots/{conf_snap}/deep-review/luna-queue", method="POST",
                headers=conf_if_match, data={"enable_pass2": True},
                timeout=30000, max_redirects=0,
            ).status == 404
            if stub_state is not None:
                assert stub_state()["total_calls"] == 5, (
                    f"Unexpected AI call on confidential dossier: {stub_state()}"
                )
            # Reclassify the previously approved synthetic matter to confidential_client live.
            register_ai_classification(case, "confidential_client")
            assert page.request.fetch(
                origin + base + "/deep-review/consent-policy", method="GET",
                headers=conf_headers, timeout=30000, max_redirects=0,
            ).status == 404
            assert page.request.fetch(
                origin + base + f"/snapshots/{snapshot}/deep-review/luna-queue", method="POST",
                headers={**conf_headers, "If-Match": f"snapshot_id:{snapshot}"},
                data={"enable_pass2": True}, timeout=30000, max_redirects=0,
            ).status == 404
            if stub_state is not None:
                assert stub_state()["total_calls"] == 5, (
                    f"Unexpected AI call after reclassification: {stub_state()}"
                )
            print("Per-dossier AI confidentiality isolation and live reclassification verified", flush=True)

        # 11. Negative security, idempotency, conflict, and revocation checks.
        def api(path: str, body: dict[str, Any] | None = None, *, binary: bool = False) -> Any:
            headers = {"Authorization": "Bearer " + bearer, "Origin": origin}
            result = page.request.fetch(
                origin + path,
                method="POST" if body is not None else "GET",
                headers=headers,
                data=body,
                timeout=120000,
                max_redirects=0,
            )
            if not result.ok:
                stage = path.split("?")[0].split("/")[-1]
                raise RuntimeError(f"Packaged operation {stage} failed ({result.status})")
            return result.body() if binary else result.json()

        preview = api(base + "/releases/preview?snapshot_hash=" + snapshot)
        partial = not preview["release_ready"]
        replay_body = {
            "release_id": release_id,
            "snapshot_hash": snapshot,
            "release_acknowledged": True,
            "acknowledgement_version": preview["acknowledgement_version"],
            "release_type": "partial_review" if partial else "complete_review",
            "partial_acknowledged": partial,
        }
        assert api(base + "/releases", replay_body)["manifest"] == receipt["manifest"]
        conflict_res = page.request.fetch(
            origin + base + "/releases",
            method="POST",
            headers={"Authorization": "Bearer " + bearer, "Origin": origin},
            data={
                **replay_body,
                "release_type": "complete_review" if partial else "partial_review",
                "partial_acknowledged": not partial,
            },
            timeout=60000,
            max_redirects=0,
        )
        assert conflict_res.status == 409, f"Expected 409 on conflicting release retry, got {conflict_res.status}"

        release_path = base + "/releases/" + release_id
        artifact_json = api(release_path + "/artifacts/json", binary=True)
        artifact_md = api(release_path + "/artifacts/markdown", binary=True)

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
                        "docx": base64.b64encode(docx_bytes).decode("ascii"),
                        "json": base64.b64encode(artifact_json).decode("ascii"),
                        "markdown": base64.b64encode(artifact_md).decode("ascii"),
                    },
                },
            })
            assert revoked_wa == 403, f"Expected 403 from write-authorizer after revoke, got {revoked_wa}"
        print("Negative authz, idempotency, conflict, and revocation checks verified", flush=True)
        browser.close()
