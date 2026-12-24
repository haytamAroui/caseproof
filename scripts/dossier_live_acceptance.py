"""Real signed synthetic acceptance for the complete dossier API."""
from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4
from zipfile import ZipFile

from application.capacity_envelope import CAPACITY_POLICY, MAX_SOURCE_BYTES
from apps.api.dossier_journey import DossierStore
from apps.api.mcp_adapter_contract import call_tool
from apps.api.supabase_password_signin import PasswordCredentials, SupabasePasswordSignin
from infrastructure.parsers.dossier_docx_export import corrected_docx_preview
from scripts.dossier_live_scope import is_luna_fixture_dispatch
from scripts.m05_registry import record
from scripts.phase3_live_acceptance import direct
from scripts.rights_signed_live import approve_owned_bundle
from scripts.rights_signed_live import request as rights_request
from scripts.synthetic_reviewer_handoff import hold_fixture, receiver, selected_fixture
from scripts.verify_dev_ephemeral_auth import PROJECT_REF
from scripts.verify_dev_live_review_roundtrip import _server_start, _server_stop
from scripts.verify_dev_live_txt_journey import admin_rpc, success
from tests.fixtures.dossier_journey import EXPECTED_COUNTS, EXPECTED_IDENTITIES, confirmation, dossier_bundle
from tests.fixtures.factory import SyntheticSource


def start_acceptance_server(*, phase_trace=False):
    """Drain only allowlisted phase timings for the exact scale server process."""
    proc = _server_start(phase_trace=phase_trace)
    if not phase_trace:
        return proc, None

    from scripts.dev_scale_evidence import load_timing

    def relay_timing():
        if proc.stdout is None:
            return
        for line in proc.stdout:
            safe = load_timing(line.decode('ascii', 'replace').rstrip())
            if safe:
                print(safe, flush=True)

    trace = Thread(target=relay_timing, daemon=True)
    try:
        trace.start()
    except Exception:
        _server_stop(proc)
        raise
    return proc, trace


def stop_acceptance_server(proc, trace):
    try:
        _server_stop(proc)
    finally:
        if trace is not None:
            trace.join(timeout=2)


def approve_fixture_sources(case, sources, credentials):
    """Use only the existing registered-run owner grant and signed version policies."""
    owner, ungranted = credentials['owner'], credentials['ungranted']
    approve_owned_bundle(
        admin_key=os.environ['CASEPROOF_DEV_AUTH_ADMIN_KEY'],
        publishable=os.environ['CASEPROOF_DEV_PUBLISHABLE_KEY'],
        run=os.environ['CASEPROOF_P3_RUN_ID'],
        case=case, sources=sources,
        owner_email=owner.email, owner_password=owner.password,
        ungranted_email=ungranted.email, ungranted_password=ungranted.password,
    )


def response_limit(method, path):
    """Use explicit route bounds, not a four-megabyte truncation of valid originals.

    A signed snapshot may contain 7.5 MB, and the readback/export envelope
    additionally contains the review ledger. Keep that JSON bounded by the same
    16 MB maximum as the underlying signed export RPC.
    """
    route = urlsplit(path).path
    artifact = re.search(r'/releases/[^/]+/artifacts/(json|markdown|docx)$', route)
    if method == 'GET' and artifact:
        return int(CAPACITY_POLICY[f'max_export_{artifact[1]}_bytes'])
    if (method == 'GET' and (route.endswith('/original') or re.search(r'/pages/[0-9]+$', route))
            or route.endswith('/crop')):
        return MAX_SOURCE_BYTES
    if (route.endswith(('/dossier', '/dossier/recheck', '/dossier/export'))
            or re.search(r'/dossier/history/[a-f0-9]{64}$', route)):
        return 16_000_000
    return 4_000_000


def request(token, method, path, payload=None):
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    if method == "POST" and payload and "/dossier/" in path:
        if path.endswith("/legal-edition-choices"):
            headers["If-Match"] = "snapshot_id:" + path.rsplit("/", 2)[-2]
        if path.endswith(("/reviews", "/corrections/preview", "/corrections/commit")):
            headers["If-Match"] = "snapshot_id:" + payload["snapshot_hash"]
        if path.endswith(("/reviews", "/corrections/commit")) and "request_id" in payload:
            headers["Idempotency-Key"] = str(payload["request_id"])
    con = http.client.HTTPConnection('127.0.0.1', 8765, timeout=240)
    try:
        con.request(method, path, json.dumps(payload).encode() if payload is not None else None,
                    headers)
        res = con.getresponse()
        limit = response_limit(method, path)
        raw = res.read(limit + 1)
        if len(raw) > limit:
            raise RuntimeError('DOSSIER_RESPONSE_SIZE_LIMIT_EXCEEDED')
        return res.status, raw
    finally:
        con.close()


def json_request(token, method, path, payload=None):
    status, raw = request(token, method, path, payload)
    if status != 200:
        raise RuntimeError(f'DOSSIER_HTTP_FAILURE:{status}:{method}:{path.rsplit("/", 1)[-1]}')
    return json.loads(raw)


def read_reviewed_visual_regions(token, base, snapshot, finding):
    """Read and validate each selected frozen crop before fixture attestation."""
    from PIL import Image

    if re.fullmatch(r"[a-f0-9]{64}", snapshot) is None:
        raise RuntimeError("DOSSIER_VISUAL_SNAPSHOT_INVALID")
    reviewed = []
    for region in finding.get("visual_assessment", {}).get("regions", []):
        region_id, expected = region["region_id"], region["crop_sha256"]
        if re.fullmatch(r"[a-f0-9]{64}", region_id) is None or region_id in reviewed:
            raise RuntimeError("DOSSIER_VISUAL_REGION_INVALID")
        status, png = request(token, "GET", base + f"/snapshots/{snapshot}/regions/{region_id}/crop")
        if status != 200 or hashlib.sha256(png).hexdigest() != expected:
            raise RuntimeError("DOSSIER_VISUAL_CROP_HASH_FAILED")
        with Image.open(io.BytesIO(png)) as image:
            if image.format != "PNG":
                raise RuntimeError("DOSSIER_VISUAL_CROP_FORMAT_FAILED")
            image.verify()
        reviewed.append(region_id)
    return sorted(reviewed)


def correction_export(token, base, expected, *, decisions):
    """Reopen the known revision with current export rights and its actual decision ledger."""
    snapshot = expected["snapshot_hash"]
    if not isinstance(snapshot, str) or re.fullmatch(r"[a-f0-9]{64}", snapshot) is None:
        raise RuntimeError("CORRECTION_INVALID_EXPECTED_SNAPSHOT")
    report = json_request(token, "GET", base + "/export?snapshot_hash=" + snapshot)
    if (not isinstance(report, dict)
            or any(report.get(k) != expected[k] for k in ("case_id", "brief_id", "snapshot_hash"))
            or report.get("confirmation_id") != expected.get("confirmation_id")):
        raise RuntimeError("CORRECTION_EXPORT_WRONG_REVISION")
    rows = report.get("human_decisions")
    if (not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
            or [(row.get("request_id"), row.get("reference_id"), row.get("reviewer_id"), row.get("decision"))
                for row in rows] != decisions):
        raise RuntimeError("CORRECTION_EXPORT_WRONG_DECISIONS")
    return report


def corrected_bundle_rows(bundle, registered, reserved, derivative):
    """Owned source IDs and independently generated corrected bytes are ground truth."""
    if (len(bundle) != len(registered) or not bundle
            or reserved.get('document_id') != registered[0]['document_id']
            or reserved.get('version_id') in {row['version_id'] for row in registered}
            or reserved.get('parent_version_id') != registered[0]['version_id']
            or reserved.get('original_sha256') != hashlib.sha256(derivative).hexdigest()
            or reserved.get('byte_length') != len(derivative)):
        raise RuntimeError('CORRECTION_RESERVED_REVISION_MISMATCH')
    expected = [
        {**src.metadata(), 'document_id': row['document_id'], 'version_id': row['version_id']}
        for src, row in zip(bundle, registered, strict=True)
    ]
    expected[0].update(version_id=reserved['version_id'], sha256=reserved['original_sha256'],
                       byte_length=len(derivative))
    return expected


def verify_corrected_membership(report, expected):
    # Filename may be assigned by the revision allocator; identity, role, media
    # type, exact bytes and membership cannot change. Reject duplicate versions.
    rows = report.get('sources')
    fields = ('version_id', 'document_id', 'role', 'sha256', 'byte_length', 'media_type')
    if (not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
            or len(rows) != len(expected)
            or len({row.get('version_id') for row in rows}) != len(expected)
            or report.get('brief_id') != expected[0]['version_id']
            or {tuple(row.get(k) for k in fields) for row in rows}
            != {tuple(row[k] for k in fields) for row in expected}):
        raise RuntimeError('CORRECTION_SOURCE_MEMBERSHIP_MISMATCH')


def verify_corrected_originals(token, base, expected, *, workers=1):
    """Independent fresh signed reads of every preserved original and the new Word.

    Each request is its own real original route, with no memoization or retries.
    Wait for all started reads before proceeding to restart or cleanup.
    """
    if not 1 <= workers <= 4 or len({row['version_id'] for row in expected}) != len(expected):
        raise RuntimeError('CORRECTION_SOURCE_MEMBERSHIP_MISMATCH')

    def verify(row):
        code, raw = request(token, 'GET', base + '/sources/' + row['version_id'] + '/original')
        if code != 200 or len(raw) != row['byte_length'] or hashlib.sha256(raw).hexdigest() != row['sha256']:
            raise RuntimeError('CORRECTION_CHANGED_EVIDENCE')

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(verify, expected))


def verify_protected_signed_release(token, sessions, base, report, *, label: str | None = None,
                                    complete_single_finding: bool = False) -> dict:
    """Release a synthetic report. Existing callers explicitly acknowledge partial scope."""
    from apps.api.dossier_journey import canonical as canonical_json

    snapshot = report['snapshot_hash']
    has_decisions = 'human_decisions' in report
    decisions = report['human_decisions'] if has_decisions else []
    scope = 'partial_review'
    if complete_single_finding:
        from application.litigation.release_completeness import release_completeness
        policy = release_completeness(report)
        if not (policy['can_release_complete'] and policy['total_findings'] == policy['reviewed_findings'] == 1
                and not policy['can_release_partial']):
            raise RuntimeError('PROTECTED_RELEASE_SINGLE_FINDING_SCOPE_MISMATCH')
        scope = 'complete_review'
    expected_req_ids = [d['request_id'] for d in decisions]
    expected_review_sha = hashlib.sha256(canonical_json(decisions).encode()).hexdigest() if has_decisions else None
    release_id = str(uuid4())
    path = base + '/releases'
    command = {
        'release_id': release_id, 'snapshot_hash': snapshot, 'release_type': scope,
        'partial_acknowledged': scope == 'partial_review', 'release_acknowledged': True,
        'acknowledgement_version': 'caseproof-release-ack-v1',
    }
    initial = json_request(token, 'POST', path, command)
    if initial.get('state') != 'released':
        raise RuntimeError('PROTECTED_RELEASE_NOT_PERSISTED')
    manifest = initial['manifest']
    acknowledgement = manifest.get('release_acknowledgement')
    reviews_ok = (
        (manifest.get('review_count') == len(decisions)
         and manifest.get('review_request_ids') == expected_req_ids
         and manifest.get('review_sha256') == expected_review_sha)
        if has_decisions
        else manifest.get('review_count') == 1
    )
    if (manifest.get('snapshot_hash') != snapshot or manifest.get('brief_id') != report['brief_id']
            or not reviews_ok
            or len(manifest.get('server_receipt', '')) != 64
            or not isinstance(acknowledgement, dict)
            or acknowledgement.get('release_type') != scope
            or acknowledgement.get('actor_id') != str(sessions['owner'].user_id)
            or acknowledgement.get('release_id') != release_id
            or acknowledgement.get('snapshot_hash') != snapshot
            or manifest.get('rights_attestation', {}).get('schema') != 'caseproof-export-rights-v1'):
        raise RuntimeError('PROTECTED_RELEASE_ATTESTATION_MISMATCH')
    recovered = json_request(token, 'GET', path + '/' + release_id)
    if recovered.get('manifest') != manifest:
        raise RuntimeError('PROTECTED_RELEASE_READBACK_MISMATCH')
    artifact_path = path + f'/{release_id}/artifacts/docx'
    status, original = request(token, 'GET', artifact_path)
    expected = manifest['artifacts']['docx']
    if (status != 200 or hashlib.sha256(original).hexdigest() != expected['sha256']
            or len(original) != expected['byte_length']):
        raise RuntimeError('PROTECTED_RELEASE_DOCX_INTEGRITY_MISMATCH')
    from docx import Document

    docx = Document(io.BytesIO(original))
    if not any('scoped review annotations' in p.text for p in docx.paragraphs):
        raise RuntimeError('PROTECTED_RELEASE_DOCX_CANNOT_REOPEN')
    for role in ('ungranted', 'foreign'):
        status, _ = request(sessions[role].access_token, 'GET', artifact_path)
        if status not in (403, 404):
            raise RuntimeError('PROTECTED_RELEASE_PRIVATE_ACCESS_NOT_MASKED')
    marker = (
        'DOSSIER_CORRECTED_FINAL_SIGNED_DOCX_RELEASE_AND_HASH_VERIFIED'
        if label == 'CORRECTED_FINAL'
        else 'DOSSIER_SYNTHETIC_ONE_FINDING_SIGNED_DOCX_RELEASE_AND_HASH_VERIFIED'
        if complete_single_finding
        else 'DOSSIER_PROTECTED_SIGNED_PARTIAL_DOCX_RELEASE_AND_HASH_VERIFIED'
    )
    print(marker, flush=True)
    return {'release_id': release_id, 'artifact_sha256': expected['sha256'], 'snapshot_hash': snapshot}


def validate_reopened_artifacts(page: bytes, crop: bytes, derivative: bytes) -> None:
    """Independently decode downloaded artifacts; magic bytes alone are insufficient."""
    from docx import Document
    from PIL import Image
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(page), strict=True)
    if len(reader.pages) != 1:
        raise RuntimeError('DOSSIER_EXPORTED_PAGE_COUNT_INVALID')
    with Image.open(io.BytesIO(crop)) as image:
        image.verify()
    with Image.open(io.BytesIO(crop)) as image:
        image.load()
        if image.format != 'PNG' or min(image.size) < 1:
            raise RuntimeError('DOSSIER_CROP_DECODE_FAILED')
    document = Document(io.BytesIO(derivative))
    if not any('scoped review annotations' in paragraph.text for paragraph in document.paragraphs):
        raise RuntimeError('DOSSIER_REOPENED_DOCX_ANNOTATIONS_MISSING')


def assert_fixture_correction_rights(case, reserved, parent_version, sessions, key):
    """The protected correction inherits bounded rights; never issue a second grant."""
    scope = {'p_case': case, 'p_document': reserved['document_id'], 'p_version': reserved['version_id']}
    endpoint = '/rest/v1/rpc/caseproof_rights_current'
    status, policy = rights_request(key, endpoint, scope, bearer=sessions['owner'].access_token)
    if (
        status != 200 or not isinstance(policy, dict)
        or policy.get('policy_status') != 'present'
        or policy.get('policy_version') != 1
        or policy.get('process') is not True
        or policy.get('export') is not True
        or policy.get('useAcrossMatters') is not False
        or policy.get('effective_parent_policy_versions') != [{'version_id': parent_version, 'policy_version': 1}]
    ):
        raise RuntimeError('CORRECTION_INHERITED_RIGHTS_NOT_VERIFIED')
    for role in ('ungranted', 'foreign'):
        status, _ = rights_request(key, endpoint, scope, bearer=sessions[role].access_token)
        if status != 403:
            raise RuntimeError('CORRECTION_INHERITED_RIGHTS_ACCESS_NOT_DENIED')
    print('DOSSIER_CORRECTED_WORD_INHERITED_RIGHTS_VERIFIED', flush=True)


def fixture_correction_command(anchor, first, current, original, *, fixture=None):
    """Use the server's frozen locator rather than construct a partial reference."""
    before = anchor.get('before')
    if (
        anchor.get('snapshot_hash') != current['snapshot_hash']
        or anchor.get('reference_id') != first['reference_id']
        or anchor.get('brief_version_id') != current['brief_id']
        or anchor.get('original_sha256') != original.sha256
        or type(anchor.get('paragraph_index')) is not int
        or not isinstance(before, str)
        or before != first.get('literal')
        or before != (fixture.reference if fixture else 'Stuk 1')
    ):
        raise RuntimeError('CORRECTION_FIXTURE_ANCHOR_MISMATCH')
    command = {
        'snapshot_hash': anchor['snapshot_hash'], 'original_sha256': anchor['original_sha256'],
        'reference_id': anchor['reference_id'], 'paragraph_index': anchor['paragraph_index'],
        'before': before, 'after': before.removesuffix('1') + '99',
        'request_id': str(uuid4()),
    }
    if anchor.get('locator_identity') is not None:
        command['locator_identity'] = anchor['locator_identity']
    return command


def correction_acceptance(token, sessions, signin, credentials, case, base, current, bundle, registered, proc, *, fixture=None, scale=None, step=None):
    """Opt-in installed-schema acceptance; reserve cleanup ownership before upload."""
    mark = step if step is not None else (lambda _: None)
    first = current['findings'][0]
    mark("WORD_ANCHOR")
    anchor = json_request(
        token, 'GET', base + f"/snapshots/{current['snapshot_hash']}/references/{first['reference_id']}/correction-anchor",
    )
    mark("WORD_REVIEW")
    command = fixture_correction_command(anchor, first, current, bundle[0], fixture=fixture)
    json_request(token, 'POST', base + '/reviews', {
        'snapshot_hash': current['snapshot_hash'], 'reference_id': first['reference_id'],
        'request_id': str(uuid4()), 'decision': 'CONFIRMED_QUALIFIED',
        'rationale': 'Synthetic reviewer requests an explicit page correction',
        'reviewed_region_ids': [r['region_id'] for r in first.get('visual_assessment', {}).get('regions', [])]})
    mark("WORD_PREVIEW")
    preview = json_request(token, 'POST', base + '/corrections/preview',
                           {k: v for k, v in command.items() if k != 'request_id'})
    values = {k: v for k, v in command.items() if k != 'request_id'}
    brief = registered[0]['version_id']
    canonical = json.dumps({'case': case, 'brief': brief, **values}, sort_keys=True,
                           separators=(',', ':'), ensure_ascii=False)
    command_sha = hashlib.sha256(canonical.encode()).hexdigest()
    derivative = corrected_docx_preview(
        bundle[0].content, expected_sha256=command['original_sha256'],
        paragraph_index=command['paragraph_index'], before=command['before'], after=command['after'],
    )
    if (
        preview.get('derivative_sha256') != hashlib.sha256(derivative).hexdigest()
        or preview.get('derivative_byte_length') != len(derivative)
        or preview.get('committed') is not False
    ):
        raise RuntimeError('CORRECTION_PREVIEW_DIGEST_OR_LENGTH_MISMATCH')
    reservation = {'command_sha256': command_sha, 'snapshot_hash': command['snapshot_hash'],
        'parent_version_id': brief, 'parent_sha256': command['original_sha256'],
        'reference_id': first['reference_id'], 'sha256': hashlib.sha256(derivative).hexdigest(),
        'byte_length': len(derivative)}
    mark("WORD_RESERVE")
    status, raw = direct(token, os.environ['CASEPROOF_DEV_PUBLISHABLE_KEY'],
        '/rest/v1/rpc/caseproof_dossier_draft_reserve', 'POST',
        {'p_case': case, 'p_request': command['request_id'], 'p_action': 'reserve', 'p_data': reservation})
    if status != 200:
        raise RuntimeError('CORRECTION_RESERVATION_FAILED')
    reserved = json.loads(raw)
    expected_sources = corrected_bundle_rows(bundle, registered, reserved, derivative)
    if any(reserved.get(k) != v for k, v in {
        'case_id': case, 'actor_id': str(sessions['owner'].user_id), 'state': 'reserved',
        'request_id': command['request_id'], 'command_sha256': command_sha,
        'parent_snapshot_hash': command['snapshot_hash'], 'reference_id': first['reference_id'],
    }.items()):
        raise RuntimeError('CORRECTION_RESERVED_REVISION_MISMATCH')
    # Journal the allocator's exact owned immutable path before any possible upload;
    # no write is attempted until that path has passed the independent scope checks.
    path = '/'.join((os.environ['CASEPROOF_P3_ORG_ID'], case, reserved['document_id'],
                     reserved['version_id'], reserved['original_sha256']))
    record(os.environ['CASEPROOF_DEV_AUTH_ADMIN_KEY'], os.environ['CASEPROOF_P3_RUN_ID'], 'storage_file', path)
    for role in ('ungranted', 'foreign'):
        code, _ = request(sessions[role].access_token, 'POST', base + '/corrections/commit', command)
        if code not in (403, 404):
            raise RuntimeError('CORRECTION_UNGRANTED_COMMIT_NOT_DENIED')
    mark("WORD_COMMIT")
    committed = json_request(token, 'POST', base + '/corrections/commit', command)
    mark("WORD_REPLAY")
    replayed = json_request(token, 'POST', base + '/corrections/commit', command)
    if (committed.get('committed') is not True or replayed.get('committed') is not True
            or any(committed.get(k) != reserved[k] or replayed.get(k) != reserved[k]
                   for k in ('document_id', 'version_id', 'parent_version_id', 'parent_snapshot_hash',
                             'original_sha256', 'byte_length', 'reference_id'))):
        raise RuntimeError('CORRECTION_COMMIT_REPLAY_FAILED')
    new_base = base.replace(brief, committed['version_id'])
    mark("WORD_RIGHTS")
    assert_fixture_correction_rights(case, reserved, brief, sessions, os.environ['CASEPROOF_DEV_PUBLISHABLE_KEY'])
    mark("WORD_RECHECK")
    rechecked = json_request(token, 'POST', new_base + '/recheck')
    if (rechecked.get('case_id') != case or rechecked.get('brief_id') != committed['version_id']
            or rechecked.get('confirmation_id') is not None
            or rechecked['snapshot_hash'] == current['snapshot_hash'] or rechecked['coverage']['checked'] != 0):
        raise RuntimeError('CORRECTION_RECHECK_INHERITED_OLD_CONFIRMATION')
    verify_corrected_membership(rechecked, expected_sources)
    mark("WORD_EXPORT")
    exported = correction_export(token, new_base, rechecked, decisions=[])
    verify_corrected_membership(exported, expected_sources)
    # Every unchanged original and the independently generated Word derivative
    # retains exactly the expected bytes, verified by real fresh individual GETs.
    mark("EXHIBIT_VERIFY")
    verify_corrected_originals(token, new_base, expected_sources, workers=4 if scale is not None else 1)
    _server_stop(proc)
    # A true cold process is mandatory; preserve scale-only safe diagnostics
    # rather than silently dropping the restarted backend's timing stream.
    proc, trace = start_acceptance_server(phase_trace=scale is not None)
    try:
        fresh = signin.sign_in(credentials['owner']).access_token
        release = None
        mark("COLD_REOPEN")
        reopened = json_request(fresh, 'GET', new_base + '/export?snapshot_hash=' + rechecked['snapshot_hash'])
        if reopened != exported:
            raise RuntimeError('CORRECTION_COLD_REOPEN_CHANGED_REPORT')
        if scale is not None or is_luna_fixture_dispatch(os.environ):
            from scripts.dossier_native_consent_smoke import verify_native_consent
            from scripts.workspace_f6_live import fixture_export_grant

            # Review and sign the corrected final revision on the live server BEFORE
            # verify_native_consent(), because verify_native_consent() spins up an isolated
            # TestClient with its own ephemeral receipt_hmac_secret that writes a separate
            # snapshot to the matter.
            # Explicit fresh inventory confirmation is required after a draft correction:
            # caseproof_dossier_export_release refuses to sign an unconfirmed bundle (409).
            text, scan = registered[2], registered[3]
            reconfirm_body = confirmation(
                reopened['bundle_signature'], str(uuid4()), text['version_id'], scan['version_id'], fixture=fixture,
            )
            if scale is not None:
                from scripts.synthetic_scale_fixture import complete_bindings
                complete_bindings(reconfirm_body, registered, fixture)
            mark("FINAL_CONFIRM")
            json_request(fresh, 'POST', new_base + '/confirmation', reconfirm_body)
            mark("FINAL_REPORT")
            confirmed_final = json_request(fresh, 'GET', new_base)
            if (confirmed_final.get('case_id') != case or confirmed_final.get('brief_id') != committed['version_id']
                    or confirmed_final.get('confirmation_id') != reconfirm_body['request_id']
                    or confirmed_final.get('snapshot_hash') == reopened['snapshot_hash']
                    or not confirmed_final.get('findings')):
                raise RuntimeError('CORRECTION_FINAL_CONFIRMATION_NOT_BOUND')
            verify_corrected_membership(confirmed_final, expected_sources)
            final_first = confirmed_final['findings'][0]
            if scale is not None:
                # The corrected first reference names a missing exhibit. Never affirm its support:
                # explicitly keep it unresolved and review a different, mapped physical page.
                if final_first['identity'] != 'not_in_inventory' or final_first.get('literal') != command['after']:
                    raise RuntimeError('SCALE_MISSING_REFERENCE_INCORRECTLY_RESOLVED')
                final_first = next((f for f in reversed(confirmed_final['findings'])
                                   if f.get('technical_check') == 'checked' and f.get('version_id') is not None), None)
                if final_first is None:
                    raise RuntimeError('SCALE_FINAL_MAPPED_REFERENCE_MISSING')
            mark("FINAL_REVIEW")
            review_request = str(uuid4())
            json_request(fresh, 'POST', new_base + '/reviews', {
                'snapshot_hash': confirmed_final['snapshot_hash'],
                'reference_id': final_first['reference_id'],
                'request_id': review_request,
                'decision': 'CONFIRMED_QUALIFIED',
                'rationale': 'Synthetic reviewer verified corrected final revision prior to signed release',
                'reviewed_region_ids': [r['region_id'] for r in final_first.get('visual_assessment', {}).get('regions', [])],
            })
            mark("FINAL_EXPORT")
            final_report = correction_export(
                fresh, new_base, confirmed_final,
                decisions=[(review_request, final_first['reference_id'], str(sessions['owner'].user_id),
                            'CONFIRMED_QUALIFIED')],
            )
            verify_corrected_membership(final_report, expected_sources)
            if scale is not None:
                from scripts.synthetic_scale_fixture import check_scale_report

                check_scale_report(final_report, registered, scale)
            admin_key = os.environ['CASEPROOF_DEV_AUTH_ADMIN_KEY']
            run = os.environ['CASEPROOF_P3_RUN_ID']
            owner_id = str(sessions['owner'].user_id)
            fixture_export_grant(admin_key, run, owner_id, case, True)
            try:
                mark("SIGN_EXPORT")
                release = verify_protected_signed_release(
                    fresh, sessions, new_base, final_report, label='CORRECTED_FINAL'
                )
                if scale is not None:
                    from scripts.dev_scale_live import browser_final_release

                    mark("EXPORT_READ")
                    frozen = json_request(fresh, 'GET', new_base + '/releases/' + release['release_id'])
                    signer = DossierStore(os.environ['CASEPROOF_DEV_PUBLISHABLE_KEY'],
                                          hmac_secret=os.environ['CASEPROOF_RECEIPT_HMAC_SECRET'])
                    mark("WEB_DOWNLOAD")
                    browser_final_release(signer, final_report, frozen, hashlib.sha256(derivative).hexdigest())
            finally:
                fixture_export_grant(admin_key, run, owner_id, case, False)
            if scale is None:
                verify_native_consent(dict(os.environ), case, committed['version_id'], brief, sessions)
        mark("REVOKE")
        admin_rpc(os.environ['CASEPROOF_DEV_AUTH_ADMIN_KEY'], 'revoke', {
            'p_run': os.environ['CASEPROOF_P3_RUN_ID'], 'p_owner': str(sessions['owner'].user_id), 'p_case': case})
        for suffix in ('/recheck', '/corrections/commit'):
            code, _ = request(fresh, 'POST', new_base + suffix, None if suffix == '/recheck' else command)
            if code not in (403, 404):
                raise RuntimeError('CORRECTION_REVOKED_OPERATION_NOT_DENIED')
        if scale is not None:
            if release is None:
                raise RuntimeError('CORRECTION_FINAL_SIGNED_RELEASE_MISSING')
            for suffix in ('', '/artifacts/docx'):
                code, _ = request(fresh, 'GET', new_base + '/releases/' + release['release_id'] + suffix)
                if code not in (403, 404):
                    raise RuntimeError('CORRECTION_REVOKED_RELEASE_NOT_DENIED')
        print('DOSSIER_CORRECTION_COMMIT_REPLAY_RECHECK_COLD_REOPEN_REVOKE_PASSED', flush=True)
    finally:
        stop_acceptance_server(proc, trace)


def main():
    edition_lang = os.getenv("CASEPROOF_DEV_EDITION_LANG")
    if edition_lang is not None:
        from scripts.dev_edition_acceptance import prepare, select_and_sign, settings
        from tests.fixtures.luna_languages import fixture_language
        settings(os.environ)
    if not is_luna_fixture_dispatch(os.environ) and (os.getenv('GITHUB_REF') not in {'refs/heads/fix/m1-multisource-live-acceptance', 'refs/heads/feat/complete-dossier-journey', 'refs/heads/fix/dossier-ranges-mixed', 'refs/heads/main', 'refs/heads/feat/f1-live-acceptance', 'refs/heads/feat/f1-v31-session-recovery', 'refs/heads/feat/f2-live-acceptance', 'refs/heads/feat/f2-v31-evidence-inspection', 'refs/heads/feat/final-hardening-and-verification', 'refs/heads/feat/canonical-mcp-report-gate-20261031', 'refs/heads/feat/f1-f2-backend-contract-hardening', 'refs/pull/174/merge'} or os.getenv('GITHUB_REPOSITORY') != 'haytamAroui/caseproof'):
        raise RuntimeError('protected dossier branch required')
    key = os.environ['CASEPROOF_DEV_PUBLISHABLE_KEY']
    signin = SupabasePasswordSignin(PROJECT_REF, key)
    credentials = {r: PasswordCredentials(email=os.environ[f'CASEPROOF_P3_{r.upper()}_EMAIL'],
                                          password=os.environ[f'CASEPROOF_P3_{r.upper()}_PASSWORD'])
                   for r in ('owner', 'ungranted', 'foreign')}
    sessions = {r: signin.sign_in(c) for r, c in credentials.items()}
    token = sessions['owner'].access_token
    browser_acceptance = None
    proc = None
    scratch = ExitStack()
    try:
        proc = _server_start()
        case = success(token, 'POST', '/dev/live/matters',
                       {'org_id': os.environ['CASEPROOF_P3_ORG_ID'], 'name': 'Synthetic Belgian dossier',
                        'request_id': str(uuid4())})['case_id']
        record(os.environ['CASEPROOF_DEV_AUTH_ADMIN_KEY'], os.environ['CASEPROOF_P3_RUN_ID'], 'matter', case, 'CREATED')
        handoff_key = receiver()
        fixture = selected_fixture() if handoff_key is not None else None
        bundle = list(dossier_bundle(fixture=fixture))
        if edition_lang is not None:
            fixture = fixture_language(edition_lang)
            # Only the just-created, registered synthetic matter gets this two-era pin.
            _server_stop(proc)
            proc = None
            temp = Path(scratch.enter_context(TemporaryDirectory(prefix="caseproof-synthetic-editions-")))
            pins, edition_cfg, edition_record, bundle = prepare(temp, edition_lang, case)
            scratch.enter_context(patch.dict(os.environ, pins))
            proc = _server_start()
        unreadable = os.getenv('CASEPROOF_DOSSIER_UNREADABLE') == 'YES'
        edge_cases = os.getenv('CASEPROOF_DOSSIER_EDGE_CASES') == 'YES'
        if edge_cases:
            from docx import Document
            from pypdf import PdfReader, PdfWriter
            draft = Document(io.BytesIO(bundle[0].content))
            draft.paragraphs[1].text = 'Voir Pièce 2, PDF p. 2.'
            draft.add_paragraph('Zie Stuk 1, PDF p. 1-99.')
            out = io.BytesIO()
            draft.save(out)
            bundle[0] = SyntheticSource(bundle[0].filename, 'draft', bundle[0].media_type, out.getvalue())
            writer = PdfWriter()
            for source in bundle[2:]:
                writer.add_page(PdfReader(io.BytesIO(source.content)).pages[0])
            mixed = io.BytesIO()
            writer.write(mixed)
            bundle[3] = SyntheticSource(bundle[3].filename, 'exhibit', 'application/pdf', mixed.getvalue())
        if unreadable:
            bundle[0] = SyntheticSource('draft.docx', 'draft', bundle[0].media_type, b'Unreadable synthetic DOCX fixture')
        status, raw = direct(token, key, '/rest/v1/rpc/caseproof_dev_register_bundle', 'POST',
                             {'p_case': case, 'p_request': str(uuid4()), 'p_sources': [s.metadata() for s in bundle]})
        if status != 200:
            raise RuntimeError('DOSSIER_REGISTRATION_FAILED')
        registered = json.loads(raw)['sources']
        approve_fixture_sources(case, registered, credentials)
        print('DOSSIER_ORIGINAL_VERSIONS_EXPLICITLY_AUTHORIZED', flush=True)
        versions = {s['role']: s['version_id'] for s in registered if s['role'] != 'exhibit'}
        text, scan = registered[2], registered[3]
        base = f'/v2/matters/{case}/briefs/{versions["draft"]}/dossier'
        for source, row in zip(bundle, registered, strict=True):
            path = '/'.join((os.environ['CASEPROOF_P3_ORG_ID'], case, row['document_id'], row['version_id'], source.sha256))
            record(os.environ['CASEPROOF_DEV_AUTH_ADMIN_KEY'], os.environ['CASEPROOF_P3_RUN_ID'], 'storage_file', path)
            success(token, 'POST', f'/dev/live/matters/{case}/sources/{row["document_id"]}/{row["version_id"]}/upload',
                    {'content_base64': base64.b64encode(source.content).decode()})
        for source, row in zip(bundle, registered, strict=True):
            status, original = request(token, 'GET', base + f'/sources/{row["version_id"]}/original')
            if status != 200 or hashlib.sha256(original).hexdigest() != source.sha256:
                raise RuntimeError('DOSSIER_ORIGINAL_READBACK_HASH_FAILED')
        print('DOSSIER_FOUR_SIGNED_UPLOADS_AND_ORIGINAL_HASH_READBACKS_PASSED', flush=True)
        before = json_request(token, 'GET', base)
        if before['coverage']['fully_checked'] or before['coverage']['checked'] != 0:
            raise RuntimeError('UNCONFIRMED_DOSSIER_OVERCLAIMED')
        if unreadable:
            if before['coverage']['detected'] or before['coverage']['text_coverage_complete']:
                raise RuntimeError('UNREADABLE_DOSSIER_OVERCLAIMED')
            print('DOSSIER_LIVE_UNREADABLE_DRAFT_NEVER_FULLY_CHECKED', flush=True)
            return
        success(token, 'POST', f'/dev/live/matters/{case}/sources/{scan["document_id"]}/{scan["version_id"]}/ingest?request_id={uuid4()}')
        body = confirmation(before['bundle_signature'], str(uuid4()), text['version_id'], scan['version_id'], fixture=fixture)
        if edge_cases:
            # No printed/bundle map may pre-populate the lookup. Only the
            # physical PDF reference should cause page-2 geometry retrieval.
            body['entries'][1]['pages'] = []
        json_request(token, 'POST', base + '/confirmation', body)
        report = json_request(token, 'GET', base)
        if edition_lang is not None:
            select_and_sign(token, sessions, base, report, edition_cfg, edition_record, bundle[0].sha256)
            return
        expected_identities = EXPECTED_IDENTITIES + (['resolved'] if edge_cases else [])
        expected_counts = {'detected': 9, 'checked': 3, 'unresolved': 6} if edge_cases else EXPECTED_COUNTS
        if [f['identity'] for f in report['findings']] != expected_identities:
            raise RuntimeError('DOSSIER_SEEDED_IDENTITIES_FAILED')
        counts = {k: report['coverage'][k] for k in EXPECTED_COUNTS}
        if counts != expected_counts or report['coverage']['unprocessed_regions'] < 1 or report['coverage']['fully_checked']:
            raise RuntimeError('DOSSIER_COVERAGE_OVERCLAIMED')
        if edge_cases:
            sequence = report['findings'][-1]
            mixed_source = next(s for s in report['sources'] if s['version_id'] == scan['version_id'])
            if sequence['technical_check'] != 'unresolved' or sequence['page_mapping_reason'] != 'page_sequence_requires_review':
                raise RuntimeError('DOSSIER_RANGE_FALSE_CHECK')
            if mixed_source['image_only'] or mixed_source['image_only_pages'] != [2] or report['findings'][1]['pdf_page'] != 2:
                raise RuntimeError('DOSSIER_MIXED_PDF_PAGE_STATUS_FAILED')
            print('DOSSIER_RANGE_ABSTENTION_AND_MIXED_PAGE_2_GEOMETRY_PASSED', flush=True)
        scanned = report['findings'][1]
        if scanned['ocr_uncertainty'] != 'requires_human_confirmation' or not scanned['ocr_crop']:
            raise RuntimeError('DOSSIER_OCR_UNCERTAINTY_OR_CROP_MISSING')
        for row in (text, scan):
            status, page = request(token, 'GET', base + f'/sources/{row["version_id"]}/pages/{2 if edge_cases and row == scan else 1}')
            if status != 200 or not page.startswith(b'%PDF'):
                raise RuntimeError('DOSSIER_ORIGINAL_PAGE_FAILED')
        crop = {k: v for k, v in scanned['ocr_crop'].items() if k != 'geometry_sha256'}
        status, png = request(token, 'POST', f'/dev/live/matters/{case}/sources/{scan["document_id"]}/{scan["version_id"]}/crop', crop)
        if status != 200 or not png.startswith(bytes.fromhex('89504e47')):
            raise RuntimeError('DOSSIER_CROP_FAILED')
        region_ids = read_reviewed_visual_regions(token, base, report['snapshot_hash'], scanned)
        review = {'snapshot_hash': report['snapshot_hash'], 'reference_id': scanned['reference_id'],
                  'request_id': str(uuid4()), 'decision': 'CONFIRMED_SUPPORTED',
                  'rationale': 'Signed synthetic reviewer inspected original scan, printed label and OCR uncertainty',
                  'reviewed_region_ids': region_ids}
        if region_ids:
            missing, _ = request(token, 'POST', base + '/reviews', {
                **review, 'request_id': str(uuid4()), 'reviewed_region_ids': []})
            if missing != 409:
                raise RuntimeError('DOSSIER_UNINSPECTED_VISUAL_REVIEW_NOT_DENIED')
            print('DOSSIER_SELECTED_FROZEN_REGIONS_HASH_VERIFIED_AND_EMPTY_ATTESTATION_DENIED', flush=True)
        paragraph_path = base + '/paragraphs/inspection?ordinal=1&snapshot_hash=' + report['snapshot_hash']
        paragraph = json_request(token, 'GET', paragraph_path)
        if (
            paragraph.get('schema') != 'caseproof-paragraph-inspection-v1'
            or paragraph.get('brief_id') != versions['draft']
            or paragraph.get('snapshot_hash') != report['snapshot_hash']
            or paragraph.get('original_sha256') != bundle[0].sha256
            or paragraph.get('text') != (fixture.paragraphs[0] if fixture else 'Zie Stuk 1, PDF p. 1.')
            or paragraph.get('review_recorded') is not False
        ):
            raise RuntimeError('DOSSIER_PARAGRAPH_INSPECTION_SCOPE_MISMATCH')
        for role in ('ungranted', 'foreign'):
            status, _ = request(sessions[role].access_token, 'GET', paragraph_path)
            if status not in (403, 404):
                raise RuntimeError('DOSSIER_PARAGRAPH_INSPECTION_ACCESS_NOT_DENIED')
        json_request(token, 'POST', base + '/reviews', review)
        exported = json_request(token, 'GET', base + '/export?snapshot_hash=' + report['snapshot_hash'])
        if (len(exported['human_decisions']) != 1
                or exported['human_decisions'][0]['request_id'] != review['request_id']
                or exported['human_decisions'][0].get('reviewed_region_ids', []) != region_ids):
            raise RuntimeError('DOSSIER_DECISION_NOT_IN_EXPORT')
        mcp_store = DossierStore(key, os.environ['CASEPROOF_DEV_AUTH_ADMIN_KEY'])
        mcp_args = {'case_id': case, 'brief_id': versions['draft'], 'snapshot_hash': report['snapshot_hash']}
        # Synthetic-only host policy; never authorize customer egress from these fixtures.
        from datetime import UTC, datetime, timedelta
        from hashlib import sha256

        from application.litigation.content_release import ContentRelease

        def synthetic_release(caller):
            return ContentRelease(case, versions['draft'], report['snapshot_hash'],
                                  'protected-synthetic-acceptance', sha256(caller.encode()).hexdigest(),
                                  datetime.now(UTC) + timedelta(seconds=60))
        mcp_discovery = call_tool(store=mcp_store, bearer=token,
                                  name='caseproof_discover_references', arguments=mcp_args,
                                  release=synthetic_release(token), destination='protected-synthetic-acceptance')
        if mcp_discovery.get('isError') or mcp_discovery['structuredContent']['snapshot_hash'] != report['snapshot_hash']:
            raise RuntimeError('MCP_LIVE_SIGNED_DISCOVERY_PARITY_FAILED')
        mcp_json = call_tool(store=mcp_store, bearer=token,
                             name='caseproof_export_report', arguments={**mcp_args, 'format': 'json'},
                             release=synthetic_release(token), destination='protected-synthetic-acceptance')
        if mcp_json.get('isError') or json.loads(mcp_json['content']) != exported:
            raise RuntimeError('MCP_LIVE_SIGNED_JSON_PARITY_FAILED')
        denied_release = call_tool(store=mcp_store, bearer=token,
                                   name='caseproof_discover_references', arguments=mcp_args)
        if denied_release != {'isError': True, 'error': 'content_release_not_authorized'}:
            raise RuntimeError('MCP_LIVE_RELEASE_DENIAL_FAILED')
        print('MCP_LIVE_SIGNED_DISCOVERY_JSON_AND_RELEASE_PARITY_PASSED', flush=True)
        status, markdown = request(token, 'GET', base + '/export?format=markdown&snapshot_hash=' + report['snapshot_hash'])
        if status != 200 or b'unresolved' not in markdown or b'CONFIRMED_SUPPORTED' not in markdown:
            raise RuntimeError('DOSSIER_MARKDOWN_EXPORT_FAILED')
        mcp_markdown = call_tool(store=mcp_store, bearer=token,
                                 name='caseproof_export_report', arguments={**mcp_args, 'format': 'markdown'},
                                 release=synthetic_release(token), destination='protected-synthetic-acceptance')
        if mcp_markdown.get('isError') or mcp_markdown['content'].encode() != markdown:
            raise RuntimeError('MCP_LIVE_SIGNED_MARKDOWN_PARITY_FAILED')
        print('MCP_LIVE_SIGNED_MARKDOWN_PARITY_PASSED', flush=True)
        status, derivative = request(token, 'GET', base + '/export?format=docx')
        if status != 200:
            raise RuntimeError('DOSSIER_DOCX_EXPORT_FAILED')
        with ZipFile(io.BytesIO(derivative)) as archive:
            if b'scoped review annotations' not in archive.read('word/document.xml'):
                raise RuntimeError('DOSSIER_DOCX_ANNOTATIONS_MISSING')
        validate_reopened_artifacts(page, png, derivative)
        print('DOSSIER_DOWNLOADED_PDF_PNG_DOCX_INDEPENDENTLY_REOPENED', flush=True)
        artifacts = Path('/tmp/caseproof-dossier-demo')
        artifacts.mkdir(exist_ok=True)
        for source in bundle:
            (artifacts / source.filename).write_bytes(source.content)
        (artifacts / 'report.json').write_text(json.dumps(exported, ensure_ascii=False, indent=2), encoding='utf-8')
        (artifacts / 'report.md').write_bytes(markdown)
        (artifacts / 'scan-crop.png').write_bytes(png)
        (artifacts / 'caseproof-annotated.docx').write_bytes(derivative)
        status, original_after_export = request(token, 'GET', base + f'/sources/{versions["draft"]}/original')
        if status != 200 or hashlib.sha256(original_after_export).hexdigest() != bundle[0].sha256:
            raise RuntimeError('DOSSIER_EXPORT_CHANGED_ORIGINAL_DRAFT')
        print('DOSSIER_PAGE_CROP_REVIEW_JSON_MARKDOWN_DOCX_PASSED', flush=True)
        _server_stop(proc)
        proc = _server_start()
        token = signin.sign_in(credentials['owner']).access_token
        reopened = json_request(token, 'GET', base + '/export?snapshot_hash=' + report['snapshot_hash'])
        if reopened != exported:
            raise RuntimeError('DOSSIER_COLD_RESTART_CHANGED_SOURCES_FINDINGS_OR_DECISIONS')
        if json_request(token, 'GET', paragraph_path) != paragraph:
            raise RuntimeError('DOSSIER_COLD_RESTART_CHANGED_PARAGRAPH_INSPECTION')
        print('DOSSIER_COLD_RESTART_FRESH_SIGNIN_IDENTICAL_REPORT_PASSED', flush=True)
        if (is_luna_fixture_dispatch(os.environ)
                and os.getenv('CASEPROOF_DOSSIER_CORRECTION') == 'YES'):
            from scripts.workspace_f6_live import fixture_export_grant

            admin_key = os.environ['CASEPROOF_DEV_AUTH_ADMIN_KEY']
            run = os.environ['CASEPROOF_P3_RUN_ID']
            owner_id = str(sessions['owner'].user_id)
            fixture_export_grant(admin_key, run, owner_id, case, True)
            try:
                if handoff_key is not None:
                    hold_fixture(handoff_key, case=case, brief=versions['draft'], report=report,
                                 user=sessions['owner'], credentials=credentials['owner'],
                                 rows=[{'version_id': row['version_id'], 'sha256': src.sha256}
                                       for row, src in zip(registered, bundle, strict=True)])
                verify_protected_signed_release(token, sessions, base, report)
            finally:
                fixture_export_grant(admin_key, run, owner_id, case, False)
        if os.getenv('CASEPROOF_F1_BROWSER_LIVE') == 'YES':
            from scripts.workspace_browser_live import WorkspaceBrowserAcceptance
            browser_acceptance = WorkspaceBrowserAcceptance(case, report['snapshot_hash'])
            try:
                browser_acceptance.exercise()
            except Exception:
                raise RuntimeError('F1_BROWSER_ACCEPTANCE_FAILED') from None
        # Same source set, new human mapping revision: old decision must be stale.
        body['request_id'] = str(uuid4())
        json_request(token, 'POST', base + '/confirmation', body)
        stale, _ = request(token, 'POST', base + '/reviews', review)
        old_export, _ = request(token, 'GET', base + '/export?snapshot_hash=' + report['snapshot_hash'])
        stale_paragraph, _ = request(token, 'GET', paragraph_path)
        if stale_paragraph not in (403, 404, 409, 412):
            raise RuntimeError('DOSSIER_STALE_PARAGRAPH_INSPECTION_NOT_INVALIDATED')
        if old_export not in (403, 404, 409):
            raise RuntimeError('DOSSIER_STALE_EXPORT_NOT_INVALIDATED')
        current = json_request(token, 'GET', base + '/export')
        if stale != 412 or current['human_decisions'] or current['snapshot_hash'] == review['snapshot_hash']:
            raise RuntimeError('DOSSIER_STALE_REVIEW_NOT_INVALIDATED')
        print('DOSSIER_CHANGED_CONFIRMATION_INVALIDATES_OLD_REVIEW_PASSED', flush=True)
        if os.getenv('CASEPROOF_PR174_BROWSER_LIVE') == 'YES':
            old = report['snapshot_hash']
            historical = json_request(token, 'GET', base + '/history/' + old)
            if (historical.get('mode') != 'historical_read_only'
                    or historical.get('currentness') != 'not_asserted'
                    or historical.get('report', {}).get('snapshot_hash') != old):
                raise RuntimeError('PR174_HISTORICAL_REPORT_STATUS_UNTRUSTWORTHY')
            for registered_source, original_source in zip(registered, bundle, strict=True):
                status, raw = request(token, 'GET', base + '/history/' + old +
                                      '/sources/' + registered_source['version_id'] + '/original')
                if status != 200 or hashlib.sha256(raw).hexdigest() != original_source.sha256:
                    raise RuntimeError('PR174_HISTORICAL_SOURCE_VERSION_OR_HASH_MISMATCH')
            original_finding = report['findings'][0]
            stale_command = {
                'snapshot_hash': old,
                'original_sha256': bundle[0].sha256,
                'reference_id': original_finding['reference_id'],
                'paragraph_index': 0,
                'before': 'PDF p. 1',
                'after': 'PDF p. 99',
            }
            stale_preview, _ = request(token, 'POST', base + '/corrections/preview', stale_command)
            stale_commit, _ = request(token, 'POST', base + '/corrections/commit',
                                      {**stale_command, 'request_id': str(uuid4())})
            if stale_preview != 412 or stale_commit != 412:
                raise RuntimeError('PR174_HISTORICAL_CORRECTION_WRITE_NOT_FENCED')
            if browser_acceptance is None:
                raise RuntimeError('PR174_GENUINE_BROWSER_REQUIRED')
            browser_acceptance.historical(versions['draft'], bundle[2].sha256)
            print('PR174_HISTORICAL_SOURCE_BYTES_ALL_REOPENED_STALE_WRITES_DENIED', flush=True)
        if os.getenv('CASEPROOF_DOSSIER_CORRECTION') == 'YES':
            correction_acceptance(token, sessions, signin, credentials, case, base, current, bundle, registered, proc, fixture=fixture)
            return

        for role in ('ungranted', 'foreign'):
            denied_token = sessions[role].access_token
            for suffix in ('', '/export', f'/sources/{scan["version_id"]}/original', f'/sources/{scan["version_id"]}/pages/1'):
                status, _ = request(denied_token, 'GET', base + suffix)
                if status not in (403, 404):
                    raise RuntimeError('DOSSIER_UNGRANTED_ACCESS_NOT_DENIED')
            status, _ = request(denied_token, 'POST', base + '/confirmation', body)
            if status not in (403, 404):
                raise RuntimeError('DOSSIER_UNGRANTED_CONFIRMATION_NOT_DENIED')
            mcp_denied = call_tool(store=mcp_store, bearer=denied_token,
                                   name='caseproof_discover_references', arguments=mcp_args,
                                   release=synthetic_release(denied_token), destination='protected-synthetic-acceptance')
            if mcp_denied != {'isError': True, 'error': 'access_rejected'}:
                raise RuntimeError('MCP_LIVE_UNGRANTED_ACCESS_NOT_DENIED')
        admin_rpc(os.environ['CASEPROOF_DEV_AUTH_ADMIN_KEY'], 'revoke',
                  {'p_run': os.environ['CASEPROOF_P3_RUN_ID'], 'p_owner': str(sessions['owner'].user_id), 'p_case': case})
        for suffix in ('', '/export', f'/sources/{scan["version_id"]}/original', f'/sources/{scan["version_id"]}/pages/1'):
            status, _ = request(token, 'GET', base + suffix)
            if status not in (403, 404):
                raise RuntimeError('DOSSIER_REVOKED_ACCESS_NOT_DENIED')
        status, _ = request(token, 'GET', paragraph_path)
        if status not in (403, 404):
            raise RuntimeError('DOSSIER_REVOKED_PARAGRAPH_INSPECTION_NOT_DENIED')
        status, _ = request(token, 'POST', f'/dev/live/matters/{case}/sources/{scan["document_id"]}/{scan["version_id"]}/crop', crop)
        if status not in (403, 404):
            raise RuntimeError('DOSSIER_REVOKED_CROP_NOT_DENIED')
        mcp_revoked = call_tool(store=mcp_store, bearer=token,
                                name='caseproof_discover_references', arguments=mcp_args,
                                release=synthetic_release(token), destination='protected-synthetic-acceptance')
        if mcp_revoked != {'isError': True, 'error': 'access_rejected'}:
            raise RuntimeError('MCP_LIVE_REVOKED_ACCESS_NOT_DENIED')
        if browser_acceptance is not None:
            try:
                browser_acceptance.revoked()
            except Exception:
                raise RuntimeError('F1_BROWSER_REVOCATION_FAILED') from None
        print('MCP_LIVE_UNGRANTED_FOREIGN_REVOKED_DENIAL_PASSED', flush=True)
        print('DOSSIER_UNGRANTED_FOREIGN_REVOKED_ACCESS_DENIED', flush=True)
        print('DOSSIER_ACCEPTANCE_JSON:' + json.dumps({'commit': os.getenv('GITHUB_SHA'), **counts,
              'unprocessed_regions': report['coverage']['unprocessed_regions'],
              'fully_checked': False, 'source_count': len(registered), 'human_decisions_reopened': 1,
              'source_hashes': [s.sha256 for s in bundle], 'cleanup': 'required_by_finally_wrapper'}, sort_keys=True), flush=True)
    finally:
        if browser_acceptance is not None:
            browser_acceptance.close()
        _server_stop(proc)
        scratch.close()


if __name__ == '__main__':
    main()
