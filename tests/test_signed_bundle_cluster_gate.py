"""The final browser reopen must survive clustered transient reads without re-uploading.

Only the external Supabase wire is replaced. The intake/snapshot HTTP routes,
signed metadata bindings, storage-status mapping, and PDF/receipt checks are real.
"""
import http.client
from collections import Counter

import pytest

from tests.test_scale_signed_bulk_library import Wire
from tests.test_scale_signed_preserve_wire import AUTH, ROOT, PreserveWire


def test_final_intake_get_after_52_receipts_retries_only_the_five_failed_gets(monkeypatch):
    wire = PreserveWire(monkeypatch, pdfs=50)
    for i, row in enumerate(wire.rows):
        response = wire.send(i)
        assert response.status_code == 200 and response.json()["source"]["readback"] == "verified"
        assert response.json()["source"]["version_id"] == row["version_id"]
    versions = [r["version_id"] for r in wire.rows]
    assert wire.posts == Counter(versions)
    prior = {v: len(wire.statuses[v]) for v in versions}
    writes = wire.posts.copy()
    reservations = wire.service.register.call_count
    # Burst in several positions, including the final PDF (the 52nd slot).
    bad = [versions[i] for i in (0, 9, 21, 37, 51)]
    for v, failure in zip(bad, [503, 502, 504, "lost-after-store", 503], strict=True):
        wire.faults[(v, "readback")].append(failure)

    response = wire.app.get(ROOT, headers=AUTH)

    assert response.status_code == 200
    view = response.json()
    assert view["readback_complete"] and view["total_pdf_pages"] == 50
    assert {(s["document_id"], s["version_id"], s["sha256"], s["readback"]) for s in view["sources"]} == {
        (r["document_id"], r["version_id"], r["sha256"], "verified") for r in wire.rows
    }
    assert len(view["sources"]) == 52 and wire.posts == writes and wire.service.register.call_count == reservations
    for v in versions:
        after = wire.statuses[v][prior[v]:]
        # Distinguishes recovery inside the verified bundle from a new 52-source status sweep.
        assert [s for s, _ in after] == ["readback"] * (1 + (v in bad))
        assert after[-1] == ("readback", 200)


def _cluster(n):
    return {i * 4 for i in range(n)}


def _faulted(raw, index, attempt, bad):
    if index in bad and attempt == 1:
        if index % 12 == 0:
            raise TimeoutError("synthetic read interruption")
        if index % 12 == 4:
            raise http.client.IncompleteRead(b"partial")
        return 503, b""
    return 200, raw


@pytest.mark.parametrize(("n", "expected"), [(5, 200), (12, 200), (13, 503)])
def test_signed_snapshot_cluster_is_capped_and_rechecks_fences_before_any_success(monkeypatch, n, expected):
    bad = _cluster(n)
    wire = Wire(monkeypatch, storage=lambda raw, i, a: _faulted(raw, i, a, bad))
    result = wire.bundle.get()
    assert result.status_code == expected
    if expected == 200:
        assert result.json()["snapshot_hash"] == wire.bundle.snapshot
        assert result.json()["original_sha256"] == wire.bundle.rows[0]["sha256"]
        assert len(wire.lookups) == 2 and wire.lookups[0] == wire.lookups[1]
        assert wire.gets == Counter({i: 1 + (i in bad) for i in range(52)})
    else:
        assert result.json() == {"error": "service_unavailable"}
        assert wire.gets == Counter(range(52)) and len(wire.lookups) == 1
    # Wire checks the authenticated GET method, identity, version and digest for every request.
    assert len(wire.nonces) == len(set(wire.nonces)) == sum(wire.gets.values())


@pytest.mark.parametrize(("veto", "code"), [("denied", 404), ("generic", 503), ("corrupt", 503)])
def test_definitive_sibling_error_vetoes_all_recovery_at_signed_route(monkeypatch, veto, code):
    bad = _cluster(6)

    def storage(raw, i, a):
        if i == 51:
            return {"denied": (403, b""), "generic": (500, b""), "corrupt": (200, bytes(len(raw)))}[veto]
        return _faulted(raw, i, a, bad)

    wire = Wire(monkeypatch, storage=storage)
    result = wire.bundle.get()
    assert result.status_code == code
    assert result.json() == {"error": "not_found" if code == 404 else "service_unavailable"}
    assert wire.gets == Counter(range(52)) and len(wire.lookups) == 1


@pytest.mark.parametrize(("change", "code"), [("rights", 404), ("digest", 503)])
def test_post_read_fence_can_still_reject_a_completely_recovered_signed_bundle(monkeypatch, change, code):
    bad = _cluster(6)

    def metadata(rows, call):
        if call == 2:
            if change == "rights":
                return rows[:-1]
            rows[-1]["original_sha256_hex"] = "0" * 64
        return rows

    wire = Wire(monkeypatch, metadata=metadata, storage=lambda raw, i, a: _faulted(raw, i, a, bad))
    result = wire.bundle.get()
    assert result.status_code == code
    assert result.json() == {"error": "not_found" if code == 404 else "service_unavailable"}
    assert len(wire.lookups) == 2 and wire.gets == Counter({i: 1 + (i in bad) for i in range(52)})


def test_too_late_for_one_bounded_socket_read_means_no_recovery_get(monkeypatch):
    clock = [200.0]
    seen = set()
    bad = _cluster(6)
    monkeypatch.setattr("apps.api.dossier_journey.perf_counter", lambda: clock[0])
    monkeypatch.setattr("apps.api.signed_bundle_read.perf_counter", lambda: clock[0])

    def storage(raw, i, a):
        seen.add(i)
        if len(seen) == 52:
            clock[0] = 319.9
        return _faulted(raw, i, a, bad)

    wire = Wire(monkeypatch, storage=storage)
    result = wire.bundle.get()
    assert result.status_code == 503 and result.json() == {"error": "service_unavailable"}
    assert wire.gets == Counter(range(52)) and len(wire.lookups) == 1

@pytest.mark.parametrize(("second", "code"), [("typed", 503), ("denied", 404), ("corrupt", 503)])
def test_retry_failure_never_restarts_a_cluster_or_returns_partial_evidence(monkeypatch, second, code):
    bad = _cluster(6)

    def storage(raw, i, a):
        if i in bad and a > 1:
            return {"typed": (502, b""), "denied": (403, b""), "corrupt": (200, bytes(len(raw)))}[second]
        return _faulted(raw, i, a, bad)

    wire = Wire(monkeypatch, storage=storage)
    result = wire.bundle.get()
    assert result.status_code == code
    assert result.json() == {"error": "not_found" if code == 404 else "service_unavailable"}
    assert sorted(wire.gets.values()) == [1] * 51 + [2]
    assert len(wire.lookups) == 1 and len(set(wire.nonces)) == 53

def test_elapsed_real_backoff_is_checked_before_any_object_retry(monkeypatch):
    now = [100.0]
    waits = []

    def delayed(seconds):
        waits.append(seconds)
        # Scheduler resumed late: the measured time, not the requested delay, governs remaining budget.
        now[0] += 120.0

    monkeypatch.setattr("apps.api.dossier_journey.perf_counter", lambda: now[0])
    monkeypatch.setattr("apps.api.signed_bundle_read.perf_counter", lambda: now[0])
    monkeypatch.setattr("apps.api.signed_bundle_read.sleep", delayed)
    bad = _cluster(6)
    wire = Wire(monkeypatch, storage=lambda raw, i, a: _faulted(raw, i, a, bad))
    result = wire.bundle.get()
    assert len(waits) == 1 and 0 < waits[0] <= 0.25
    assert result.status_code == 503 and result.json() == {"error": "service_unavailable"}
    assert wire.gets == Counter(range(52)) and len(wire.lookups) == 1
