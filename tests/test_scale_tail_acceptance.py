"""Independent acceptance-driver invariants; no live services or credentials."""
from __future__ import annotations

import json
from collections import Counter
from hashlib import sha256
from threading import Lock
from time import sleep
from types import SimpleNamespace
from uuid import uuid4

import pytest

from scripts import dossier_live_acceptance as live
from tests.fixtures.factory import SyntheticSource

BASE = "/v2/matters/case/briefs/brief/dossier"


@pytest.mark.parametrize(("method", "suffix", "limit"), [
    ("GET", "/sources/source/original", 52_428_800),
    ("GET", "/history/" + "a" * 64 + "/sources/x/original", 52_428_800),
    ("GET", "/sources/source/pages/1", 52_428_800),
    ("GET", "/releases/release/artifacts/docx", 5_242_880),
    ("GET", "/releases/release/artifacts/json", 2_000_000),
    ("GET", "/releases/release/artifacts/markdown", 2_000_000),
    ("GET", "?snapshot_hash=" + "a"*64, 16_000_000),
    ("GET", "/export?snapshot_hash=" + "a"*64, 16_000_000),
    ("GET", "/history/" + "a" * 64, 16_000_000),
    ("POST", "/recheck", 16_000_000),
    ("POST", "/reviews", 4_000_000),
])
def test_route_specific_response_limits(method, suffix, limit):
    assert live.response_limit(method, BASE + suffix) == limit


@pytest.mark.parametrize("size", [4_000_010, 5_242_880, 5_242_881])
def test_large_admitted_artifact_is_not_truncated_and_overflow_is_refused(monkeypatch, size):
    seen = []
    raw = b"x" * size
    class Connection:
        def __init__(self, host, port, *, timeout):
            assert (host, port, timeout) == ("127.0.0.1", 8765, 240)

        def request(self, method, path, payload, headers):
            assert method == "GET" and headers['Authorization'] == 'Bearer synthetic'

        def getresponse(self):
            def read(n):
                seen.append(n)
                return raw[:n]
            return SimpleNamespace(status=200, read=read)

        def close(self):
            seen.append("closed")

    monkeypatch.setattr(live.http.client, "HTTPConnection", Connection)
    if size > 5_242_880:
        with pytest.raises(RuntimeError, match="RESPONSE_SIZE_LIMIT_EXCEEDED"):
            live.request("synthetic", "GET", BASE + "/releases/release/artifacts/docx")
    else:
        assert live.request("synthetic", "GET", BASE + "/releases/release/artifacts/docx") == (200, raw)
    assert seen == [5_242_881, "closed"]


def _sources():
    bundle = [SyntheticSource("draft.docx", "draft", "application/docx", b"old"),
              SyntheticSource("inventory.txt", "inventory", "text/plain", b"inventory")]
    bundle.extend(SyntheticSource(f"{i}.pdf", "exhibit", "application/pdf", str(i).encode()) for i in range(50))
    registered = [dict(src.metadata(), document_id=str(uuid4()), version_id=str(uuid4())) for src in bundle]
    derivative = b"new Word bytes"
    reserved = dict(document_id=registered[0]['document_id'], version_id=str(uuid4()),
                    parent_version_id=registered[0]['version_id'], original_sha256=sha256(derivative).hexdigest(),
                    byte_length=len(derivative))
    return bundle, registered, reserved, derivative


@pytest.mark.parametrize("change", ["missing", "duplicate", "wrong-draft", "wrong-doc", "sha256", "role", "byte_length", "media_type"])
def test_corrected_membership_requires_all_52_exact_source_bindings(change):
    bundle, registered, reserved, derivative = _sources()
    expected = live.corrected_bundle_rows(bundle, registered, reserved, derivative)
    report = dict(brief_id=reserved['version_id'], sources=[dict(row) for row in reversed(expected)])
    live.verify_corrected_membership(report, expected)
    if change == 'missing':
        report['sources'].pop()
    elif change == 'duplicate':
        report['sources'][-1] = report['sources'][-2]
    elif change == 'wrong-draft':
        report['sources'][-1]['version_id'] = registered[0]['version_id']
    elif change == 'wrong-doc':
        report['sources'][0]['document_id'] = str(uuid4())
    else:
        report['sources'][0][change] = "wrong"
    with pytest.raises(RuntimeError, match="SOURCE_MEMBERSHIP_MISMATCH"):
        live.verify_corrected_membership(report, expected)


@pytest.mark.parametrize("alter", [None, "wrong-length", "wrong-content", "403"])
def test_original_readbacks_stay_independent_hash_bound_and_limited_to_four(monkeypatch, alter):
    bundle, registered, reserved, derivative = _sources()
    expected = live.corrected_bundle_rows(bundle, registered, reserved, derivative)
    ids = {row['version_id']: data for row, data in zip(expected, [derivative, *[s.content for s in bundle[1:]]], strict=True)}
    lock, seen = Lock(), Counter()
    concurrency = maximum = 0
    wrong = expected[0]['version_id']

    def request(token, method, path):
        nonlocal concurrency, maximum
        assert token == 'synthetic-owner' and method == 'GET'
        version = path.split('/')[-2]
        assert path == BASE + f'/sources/{version}/original'
        with lock:
            seen[version] += 1
            concurrency += 1
            maximum = max(maximum, concurrency)
        sleep(.002)
        try:
            if version == wrong and alter:
                if alter == '403':
                    return 403, ids[version]
                return 200, ids[version] + b'x' if alter == 'wrong-length' else b'x' * len(ids[version])
            return 200, ids[version]
        finally:
            with lock:
                concurrency -= 1

    monkeypatch.setattr(live, 'request', request)
    if alter:
        with pytest.raises(RuntimeError, match='CORRECTION_CHANGED_EVIDENCE'):
            live.verify_corrected_originals('synthetic-owner', BASE, expected, workers=4)
    else:
        live.verify_corrected_originals('synthetic-owner', BASE, expected, workers=4)
        assert seen == Counter({version: 1 for version in ids})
    assert concurrency == 0 and 1 <= maximum <= 4 and max(seen.values()) == 1


def test_malformed_receipt_drains_cleanup_but_never_turns_green(capsys):
    from scripts.dev_scale_evidence import emit

    signed = dict(verified=True, artifact_kind="docx", artifact_sha256="b"*64, manifest_sha256="c"*64,
                  snapshot_hash="d"*64, commit="1"*40, lang="fr", scale="limit", byte_length=6000,
                  review_scope="partial_review", reviewed_findings=1, total_findings=58,
                  case_id=str(uuid4()), brief_id=str(uuid4()), release_id=str(uuid4()))
    assert emit(["DEV_SCALE_SIGNED " + json.dumps(signed | {"review_scope": "complete_review"}),
                 "DEV_SCALE_SIGNED " + json.dumps(signed), "ZERO_RESIDUAL_VERIFIED"]) == 1
    output = capsys.readouterr().out
    assert 'ZERO_RESIDUAL_VERIFIED' in output and 'partial_review' in output
    assert 'complete_review' not in output


def test_original_and_restarted_scale_processes_each_drain_only_safe_phase_timings(monkeypatch, capsys):
    import io

    starts, stops = [], []
    def start(*, phase_trace):
        starts.append(phase_trace)
        stdout = io.BytesIO(b'DEV_SCALE_LOAD SNAP_BOUND 42\nBearer PRIVATE\n'
                            b'DEV_SCALE_PRESERVE POST_READBACK TRANSIENT 33\n'
                            b'DEV_SCALE_PRESERVE REBIND PRIVATE 12\n'
                            b'DEV_SCALE_LOAD VISUAL 11 PRIVATE\nDEV_SCALE_LOAD FINAL_RIGHTS 80\n')
        return SimpleNamespace(stdout=stdout)

    monkeypatch.setattr(live, '_server_start', start)
    monkeypatch.setattr(live, '_server_stop', stops.append)
    first, relay = live.start_acceptance_server(phase_trace=True)
    live.stop_acceptance_server(first, relay)
    second, restarted_relay = live.start_acceptance_server(phase_trace=True)
    live.stop_acceptance_server(second, restarted_relay)
    ordinary, silent = live.start_acceptance_server(phase_trace=False)
    live.stop_acceptance_server(ordinary, silent)
    assert starts == [True, True, False] and stops == [first, second, ordinary]
    assert first is not second and relay is not restarted_relay and silent is None
    assert capsys.readouterr().out.splitlines() == ['DEV_SCALE_LOAD SNAP_BOUND 42',
                                                   'DEV_SCALE_PRESERVE POST_READBACK TRANSIENT 33',
                                                   'DEV_SCALE_LOAD FINAL_RIGHTS 80'] * 2


def test_correction_cold_restart_is_traced_only_for_scale_and_separates_distinct_report_reads():
    import inspect

    body = inspect.getsource(live.correction_acceptance)
    stop = body.index('_server_stop(proc)')
    start = body.index('start_acceptance_server(phase_trace=scale is not None)', stop)
    reopen = body.index('mark("COLD_REOPEN")', start)
    final_report = body.index('mark("FINAL_REPORT")', reopen)
    new_report = body.index("confirmed_final = json_request(fresh, 'GET', new_base)", final_report)
    final_export = body.index('mark("FINAL_EXPORT")', new_report)
    pinned = body.index('final_report = correction_export(', final_export)
    assert stop < start < reopen < final_report < new_report < final_export < pinned


def test_storage_paths_remain_owned_until_independent_listing_succeeds(monkeypatch):
    from scripts import teardown_test_run as cleanup

    run, org, case, doc, ver = [str(uuid4()) for _ in range(5)]
    path = '/'.join((org, case, doc, ver, "a"*64))
    entries = [dict(resource_type='run', resource_id=run), dict(resource_type='storage_file', resource_id=path)]
    seen = []
    monkeypatch.setattr(cleanup, 'rows', lambda *args: list(entries))
    monkeypatch.setattr(cleanup, '_remove_original', lambda key, ref: seen.append(ref.path))
    def forget(key, run_id, kind, value):
        entries.remove(dict(resource_type=kind, resource_id=value))
    monkeypatch.setattr(cleanup, 'forget', forget)
    monkeypatch.setattr(cleanup, 'GoTrueDevAdmin', lambda *_: None)
    def listing(key, paths):
        assert paths == [path]
        if len(seen) == 1:
            raise RuntimeError('independent Storage listing failed')
    monkeypatch.setattr(cleanup, 'verify_storage_empty', listing)
    with pytest.raises(RuntimeError, match='listing failed'):
        cleanup.teardown(run, 'synthetic-key')
    assert len(entries) == 2
    cleanup.teardown(run, 'synthetic-key')
    assert entries == [] and seen == [path, path]


@pytest.mark.parametrize("language", ["fr", "nl"])
def test_actual_limit_fixture_after_word_correction_has_expected_missing_ref_and_last_pages(language):
    import io

    from pypdf import PdfReader

    from domains.disputes.dossier_verification import build_findings
    from domains.disputes.exhibit_identity import InventoryStatus
    from infrastructure.parsers.docx_reference_discovery import discover_docx_references
    from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
    from infrastructure.parsers.dossier_docx_export import corrected_docx_preview
    from scripts.synthetic_scale_fixture import check_scale_report, complete_bindings, make_bundle
    from tests.fixtures.dossier_journey import confirmation

    fixture, bundle = make_bundle(language, 'limit')
    rows = [dict(src.metadata(), version_id=str(uuid4()), document_id=str(uuid4())) for src in bundle]
    for row, source in zip(rows[2:], bundle[2:], strict=True):
        row['page_count'] = len(PdfReader(io.BytesIO(source.content)).pages)
    after = fixture.reference.removesuffix('1') + '99'
    derivative = corrected_docx_preview(bundle[0].content, expected_sha256=bundle[0].sha256, paragraph_index=0,
                                       before=fixture.reference, after=after)
    rows[0].update(version_id=str(uuid4()), sha256=sha256(derivative).hexdigest(), byte_length=len(derivative))
    body = complete_bindings(confirmation('a'*64, str(uuid4()), rows[2]['version_id'], rows[3]['version_id'],
                                          fixture=fixture), rows, fixture)
    report = build_findings(discover_docx_references(derivative),
                            {r.part: r.text for r in extract_docx_text_regions(derivative).regions},
                            rows, {'request_id': body['request_id'], 'payload': body},
                            inventory_status=InventoryStatus.CONFIRMED_COMPLETE)
    assert report['findings'][0]['literal'] == after and report['findings'][0]['identity'] == 'not_in_inventory'
    assert report['coverage']['text_coverage_complete'] is False
    report['sources'] = rows
    report['coverage']['processing_progress'] = {'total_dossier_pages': 1000, 'coverage_complete': False}
    check_scale_report(report, rows, 'limit')
