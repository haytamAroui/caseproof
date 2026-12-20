"""Private host gate and durable budget/run assertions. No network or real credentials."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from cryptography.fernet import Fernet

from apps.api.luna_run_ledger import ReviewRunLedger
from apps.api.requesty_multipass_adapter import extract_indexed_paragraphs
from apps.api.signed_live_composition import capped_synthetic_transport, signed_dev_app_ports


def test_private_journal_fences_workers_and_restart_and_hides_plaintext(tmp_path: Path) -> None:
    key = Fernet.generate_key()
    file = tmp_path / "ledger.sqlite"
    workers = [ReviewRunLedger(file, key) for _ in range(4)]
    with ThreadPoolExecutor(4) as pool:
        states = list(pool.map(lambda w: w.inspect("revision", "caller", "settings", start=True)[0], workers))
    assert states.count("leader") == 1
    assert states.count("run_in_progress") == 3
    with ThreadPoolExecutor(4) as pool:
        attempts = list(
            pool.map(lambda w: w.budget("shared", 1, {"luna_pass1": 1}).reserve("luna_pass1"), workers)
        )
    assert attempts.count(True) == 1
    workers[0].finish("revision", {"claims": ["sensitive exhibit excerpt"]})
    reopened = ReviewRunLedger(file, key)
    assert reopened.budget("shared", 1, {}).snapshot()["used"] == 1
    assert reopened.inspect("revision", "caller", "settings") == (
        "done",
        {"claims": ["sensitive exhibit excerpt"]},
    )
    assert reopened.inspect("revision", "different", "settings") == ("authorization_missing", None)
    assert reopened.inspect("revision", "caller", "other") == ("settings_conflict", None)
    assert b"sensitive exhibit excerpt" not in file.read_bytes()
    with pytest.raises(ValueError, match="key does not match"):
        ReviewRunLedger(file, Fernet.generate_key())


def test_interrupted_or_expired_run_never_claimed_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = [1_000.0]
    monkeypatch.setattr("apps.api.luna_run_ledger.time.time", lambda: t[0])
    key = Fernet.generate_key()
    store = ReviewRunLedger(tmp_path / "ledger", key)
    assert store.inspect("lost", "a", "p", start=True)[0] == "leader"
    t[0] += 360
    other = ReviewRunLedger(tmp_path / "ledger", key)
    assert other.inspect("lost", "a", "p", start=True) == ("outcome_unknown", None)
    assert store.inspect("done", "a", "p", start=True)[0] == "leader"
    store.finish("done", {"claims": []})
    t[0] += 86401
    assert other.inspect("done", "a", "p", start=True) == ("result_expired", None)


def test_signed_host_never_grants_because_key_or_flag_exists() -> None:
    env = {
        "CASEPROOF_SIGNED_WORKBENCH_DEV": "YES",
        "CASEPROOF_DEV_PUBLISHABLE_KEY": "sb_publishable_test",
        "CASEPROOF_REQUESTY_EU_KEY": "test-key",
    }
    assert "luna_multipass_advisor" not in signed_dev_app_ports(env)
    env["CASEPROOF_LUNA_DEEP_REVIEW"] = "signed-local-v1"
    with pytest.raises(ValueError, match="content grant lookup"):
        signed_dev_app_ports(env)


def test_extraction_names_omitted_stories_and_preserves_ordinals_and_offsets() -> None:
    out = BytesIO()
    start = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'

    def para(text: str) -> str:
        return "<w:p><w:r><w:t>" + text + "</w:t></w:r></w:p>"

    with ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(
            "word/document.xml", start + para("alpha") + "<w:p/>" + para("multi\nline") + "</w:document>"
        )
        z.writestr("word/header1.xml", start + para("header not sent") + "</w:document>")
    rows, omitted = extract_indexed_paragraphs(out.getvalue())
    assert [(p.ordinal, p.text, p.region_start) for p in rows] == [(1, "alpha", 0), (3, "multi\nline", 6)]
    assert "word/header1.xml" in omitted


def _worker_receipt(args: tuple[Path, bytes]) -> tuple[str, bool]:
    store = ReviewRunLedger(*args)
    return store.inspect("snapshot", "same", "config", start=True)[0], store.budget("shared", 1, {}).reserve(
        "decision1"
    )


def test_independent_worker_processes_share_single_flight_and_spend(tmp_path: Path) -> None:
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    args = (tmp_path / "ledger.sqlite", Fernet.generate_key())
    with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as workers:
        results = list(workers.map(_worker_receipt, [args, args]))
    assert sorted(state for state, _ in results) == ["leader", "run_in_progress"]
    assert sum(spent for _, spent in results) == 1


def test_partial_word_coverage_never_returns_complete_run() -> None:
    from apps.api.requesty_multipass_adapter import _derive_run_status

    assert _derive_run_status(
        {
            "coverage": {
                "analyzed_by_luna_count": 1,
                "total_paragraphs": 1,
                "unscanned_docx_parts": ["word/footnotes.xml"],
            }
        }
    ) == ("partial", None)
    assert _derive_run_status({"coverage": {"analyzed_by_luna_count": 0, "total_paragraphs": 0}}) == (
        "partial",
        None,
    )


def test_shared_synthetic_cap_counts_failures_across_languages_and_restarts(tmp_path: Path) -> None:
    key = Fernet.generate_key()
    file = tmp_path / "synthetic.sqlite"
    attempts: list[str] = []

    def provider(secret: str, endpoint: str, payload: dict[str, object]) -> dict[str, object]:
        attempts.append(endpoint)
        raise TimeoutError

    def request(index: int) -> None:
        send = capped_synthetic_transport(ReviewRunLedger(file, key), provider)
        with pytest.raises((TimeoutError, RuntimeError)):
            send("fixture", ("luna", "decision")[index % 2], {"lang": ("fr", "nl")[index % 2]})

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(request, range(16)))
    assert len(attempts) == 12
    send = capped_synthetic_transport(ReviewRunLedger(file, key), provider)
    with pytest.raises(RuntimeError, match="allowance exhausted"):
        send("fixture", "decision", {})
    assert len(attempts) == 12
