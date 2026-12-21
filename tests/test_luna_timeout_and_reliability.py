"""Regression tests for Luna timeout separation, 31-paragraph chunking, and partial-block resilience."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from application.litigation.content_release import ContentRelease
from application.litigation.luna_multipass_orchestrator import MAX_BLOCK_CHARS, MAX_BLOCK_PARAGRAPHS
from apps.api import requesty_legal_review, requesty_multipass_adapter
from apps.api.luna_run_ledger import ReviewRunLedger
from apps.api.requesty_legal_review import (
    DECISION_ENDPOINT,
    DEFAULT_REQUEST_TIMEOUT_SECONDS,
    ProviderTransportError,
    make_requesty_dossier_advisor,
    make_requesty_transport,
)
from apps.api.requesty_multipass_adapter import (
    DEFAULT_LUNA_TIMEOUT_SECONDS,
    MAX_LUNA_TIMEOUT_SECONDS,
    MIN_LUNA_TIMEOUT_SECONDS,
    make_requesty_luna_multipass_advisor,
    multipass_provider_ports,
    validate_luna_timeout,
)
from apps.api.signed_live_composition import signed_dev_app_ports
from scripts.run_large_dossier_validation import build_realistic_180p_dossier


def _release_issuer(
    bearer: str, case_id: str, brief_id: str, snapshot: str, destination: str
) -> ContentRelease:
    return ContentRelease(
        case_id=case_id,
        brief_id=brief_id,
        snapshot_hash=snapshot,
        destination=destination,
        caller_digest=hashlib.sha256(bearer.encode()).hexdigest(),
        expires_at=datetime.now(UTC) + timedelta(seconds=240),
    )


def _brief_report(draft_bytes: bytes, *, salt: str) -> tuple[dict[str, Any], str]:
    sha = hashlib.sha256(draft_bytes).hexdigest()
    snap = hashlib.sha256((salt + sha).encode()).hexdigest()
    return (
        {
            "case_id": "case-180p-regression",
            "brief_id": "brief-180p-v1",
            "snapshot_hash": snap,
            "sources": [{"version_id": "brief-180p-v1", "sha256": sha, "role": "draft"}],
            "findings": [],
            "coverage": {"unprocessed_parts": []},
        },
        snap,
    )


def test_luna_uses_45s_timeout_while_decision1_preserves_12s_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_timeouts: list[tuple[str, float]] = []

    def fake_transport(
        api_key: str, url: str, payload: dict[str, Any], *, timeout: float = DEFAULT_REQUEST_TIMEOUT_SECONDS
    ) -> dict[str, Any]:
        recorded_timeouts.append((url, timeout))
        if url == DECISION_ENDPOINT:
            return {
                "answers": {
                    "finding": {"type": "choice", "choice": "insufficient_context"},
                    "anchor": {"type": "choice", "choice": "none"},
                    "direct_evidence": {"type": "choice", "choice": "none"},
                }
            }
        return {"choices": [{"message": {"content": json.dumps({"claims": []})}}]}

    monkeypatch.setattr(requesty_legal_review, "_transport", fake_transport)

    # Luna default timeout is 45s
    pass1, pass2 = multipass_provider_ports("test-eu-key")
    pass1({"mode": "pass1", "paragraphs": [{"ordinal": 1, "text": "Voir Pièce 1."}]})
    pass2({"mode": "pass2", "paragraphs": [{"ordinal": 1, "text": "Voir Pièce 1."}]})

    # Custom Luna timeout (e.g. 60s) is respected
    pass1_60, _ = multipass_provider_ports("test-eu-key", timeout_seconds=60.0)
    pass1_60({"mode": "pass1", "paragraphs": [{"ordinal": 1, "text": "Voir Pièce 1."}]})

    # Decision-1 preserves its 12s timeout via default transport
    d1_transport = make_requesty_transport()
    d1_transport("test-eu-key", DECISION_ENDPOINT, {"model": "azure/decision-1@francecentral"})

    assert recorded_timeouts[0][1] == DEFAULT_LUNA_TIMEOUT_SECONDS == 45.0
    assert recorded_timeouts[1][1] == DEFAULT_LUNA_TIMEOUT_SECONDS == 45.0
    assert recorded_timeouts[2][1] == 60.0
    assert recorded_timeouts[3] == (DECISION_ENDPOINT, 12.0)


def test_luna_timeout_validation_rejects_invalid_bounds(tmp_path: Path) -> None:
    from cryptography.fernet import Fernet

    assert validate_luna_timeout(DEFAULT_LUNA_TIMEOUT_SECONDS) == 45.0
    for bad in (True, False, MIN_LUNA_TIMEOUT_SECONDS - 0.1, MAX_LUNA_TIMEOUT_SECONDS + 1.0, -5):
        with pytest.raises(ValueError, match="Luna timeout"):
            validate_luna_timeout(bad)

    env = {
        "CASEPROOF_DEV_PUBLISHABLE_KEY": "sb_publishable_" + "a" * 24,
        "CASEPROOF_SIGNED_WORKBENCH_DEV": "YES",
        "CASEPROOF_RIGHTS_ENFORCE_DEV": "YES",
        "CASEPROOF_LUNA_DEEP_REVIEW": "signed-local-v1",
        "CASEPROOF_LUNA_NATIVE_CONSENT_DEV": "YES",
        "CASEPROOF_LUNA_DEV_TEST_CASE_ID": "case-1",
        "CASEPROOF_LUNA_DEV_TEST_BRIEF_ID": "brief-1",
        "CASEPROOF_LUNA_LEDGER_PATH": str(tmp_path / "ledger.sqlite3"),
        "CASEPROOF_LUNA_LEDGER_FERNET_KEY": Fernet.generate_key().decode("ascii"),
        "CASEPROOF_REQUESTY_EU_KEY": "test-eu-key",
        "CASEPROOF_LUNA_TIMEOUT_SECONDS": "999",
    }
    with pytest.raises(ValueError, match="Luna timeout"):
        signed_dev_app_ports(env)


def test_31_paragraph_180p_brief_chunks_into_4_blocks_and_runs_both_passes() -> None:
    dossier = build_realistic_180p_dossier()
    draft = dossier["draft_bytes"]
    report, _ = _brief_report(draft, salt="chunking-31p-")

    dispatched_blocks: list[tuple[str, list[int], int]] = []

    def mock_post(_key: str, _url: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.loads(payload["messages"][1]["content"])
        mode = str(body.get("mode", ""))
        paras = body["paragraphs"]
        assert len(paras) <= MAX_BLOCK_PARAGRAPHS
        chars = sum(len(p["text"]) for p in paras)
        assert chars <= MAX_BLOCK_CHARS
        dispatched_blocks.append((mode, [p["ordinal"] for p in paras], chars))
        # Emit one exact verbatim claim from the first paragraph of each block in Pass 1,
        # and one missed claim from the second paragraph of block 0 in Pass 2.
        claims: list[dict[str, Any]] = []
        if "pass1" in mode and paras:
            p0 = paras[0]
            claims.append(
                {
                    "paragraph_ordinal": p0["ordinal"],
                    "exact_quote": p0["text"][: min(60, len(p0["text"]))],
                    "invoked_reference_raw": None,
                    "claim_kind": "factual",
                }
            )
        elif "pass2" in mode and len(paras) >= 2:
            p1 = paras[1]
            claims.append(
                {
                    "paragraph_ordinal": p1["ordinal"],
                    "exact_quote": p1["text"][: min(60, len(p1["text"]))],
                    "invoked_reference_raw": None,
                    "claim_kind": "quantified",
                }
            )
        return {"choices": [{"message": {"content": json.dumps({"claims": claims})}}]}

    advisor = make_requesty_luna_multipass_advisor(
        api_key="test-eu-key",
        issue_release=_release_issuer,
        reserve_call=lambda g, _s: g.expires_at > datetime.now(UTC),
        max_calls_per_snapshot=12,
        max_pass1_calls=8,
        max_pass2_calls=4,
        post=mock_post,
    )
    result = advisor.run_queue(
        report=report,
        original=draft,
        bearer="bearer-31p",
        enable_pass2=True,
        max_calls=12,
        require_current_scope=lambda: None,
    )
    cov = result["coverage"]
    assert cov["total_paragraphs"] == 31
    assert cov["analyzed_by_luna_count"] == 31
    assert cov["not_examined_count"] == 0
    assert cov["analyzed_means_verified"] is False
    pass1_calls = [b for b in dispatched_blocks if "pass1" in b[0]]
    pass2_calls = [b for b in dispatched_blocks if "pass2" in b[0]]
    assert [len(b[1]) for b in pass1_calls] == [8, 8, 8, 7]
    assert len(pass2_calls) >= 1
    assert any(c["discovered_by"] == "pass1" for c in result["claims"])
    assert any(c["discovered_by"] == "pass2_omission_recovery" for c in result["claims"])


def test_partial_block_failure_preserves_completed_blocks_and_never_retries(tmp_path: Path) -> None:
    from cryptography.fernet import Fernet

    dossier = build_realistic_180p_dossier()
    draft = dossier["draft_bytes"]
    report, _ = _brief_report(draft, salt="partial-fail-")
    ledger = ReviewRunLedger(tmp_path / "partial.sqlite3", Fernet.generate_key())
    attempts = 0

    def flaky_post(_key: str, _url: str, payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        body = json.loads(payload["messages"][1]["content"])
        if attempts == 1:
            p0 = body["paragraphs"][0]
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "claims": [
                                        {
                                            "paragraph_ordinal": p0["ordinal"],
                                            "exact_quote": p0["text"][:50],
                                            "invoked_reference_raw": None,
                                            "claim_kind": "factual",
                                        }
                                    ]
                                }
                            )
                        }
                    }
                ]
            }
        raise ProviderTransportError("provider call did not return valid JSON")

    advisor = make_requesty_luna_multipass_advisor(
        api_key="test-eu-key",
        issue_release=_release_issuer,
        reserve_call=lambda g, _s: g.expires_at > datetime.now(UTC),
        max_calls_per_snapshot=12,
        max_pass1_calls=8,
        max_pass2_calls=4,
        post=flaky_post,
        run_ledger=ledger,
    )
    first = advisor.run_queue(
        report=report,
        original=draft,
        bearer="bearer-partial",
        enable_pass2=True,
        max_calls=12,
        require_current_scope=lambda: None,
    )
    # Exactly 2 attempts: block 0 succeeded, block 1 failed, blocks 2 & 3 were NOT dispatched, NO retry.
    assert attempts == 2
    cov = first["coverage"]
    assert cov["analyzed_by_luna_count"] == 8
    assert cov["analysis_interrupted_count"] == 8
    assert cov["not_examined_count"] == 15
    assert cov["pass1_halted_reason"] == "provider_error"
    assert len(first["claims"]) == 1  # Block 0's anchored claim is preserved!

    # Replaying the exact same snapshot must NOT re-spend or retry automatically.
    second = advisor.run_queue(
        report=report,
        original=draft,
        bearer="bearer-partial",
        enable_pass2=True,
        max_calls=12,
        require_current_scope=lambda: None,
    )
    assert attempts == 2
    assert first["idempotent_replay"] is False
    assert second["idempotent_replay"] is True
    assert {k: v for k, v in second.items() if k != "idempotent_replay"} == {
        k: v for k, v in first.items() if k != "idempotent_replay"
    }


def test_budget_exhaustion_on_31_paragraphs_marks_remaining_not_examined() -> None:
    dossier = build_realistic_180p_dossier()
    draft = dossier["draft_bytes"]
    report, _ = _brief_report(draft, salt="budget-31p-")
    calls = 0

    def ok_post(_key: str, _url: str, payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"choices": [{"message": {"content": json.dumps({"claims": []})}}]}

    advisor = make_requesty_luna_multipass_advisor(
        api_key="test-eu-key",
        issue_release=_release_issuer,
        reserve_call=lambda g, _s: g.expires_at > datetime.now(UTC),
        max_calls_per_snapshot=2,
        max_pass1_calls=2,
        max_pass2_calls=0,
        post=ok_post,
    )
    result = advisor.run_queue(
        report=report,
        original=draft,
        bearer="bearer-budget",
        enable_pass2=True,
        max_calls=2,
        require_current_scope=lambda: None,
    )
    assert calls == 2
    cov = result["coverage"]
    assert cov["analyzed_by_luna_count"] == 16
    assert cov["not_examined_count"] == 15
    assert cov["pass1_halted_reason"] == "budget_exhausted"
    skipped = [p for p in cov["paragraphs"] if p["pass1_status"] == "skipped_budget"]
    assert len(skipped) == 15
    assert all(p["state"] == "not_examined" for p in skipped)


def test_decision1_advisor_keeps_12s_default_transport_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[float] = []

    def spy_transport(
        api_key: str, url: str, payload: dict[str, Any], *, timeout: float = DEFAULT_REQUEST_TIMEOUT_SECONDS
    ) -> dict[str, Any]:
        seen.append(timeout)
        return {
            "answers": {
                "finding": {"type": "choice", "choice": "insufficient_context"},
                "anchor": {"type": "choice", "choice": "none"},
                "direct_evidence": {"type": "choice", "choice": "none"},
            }
        }

    monkeypatch.setattr(requesty_legal_review, "_transport", spy_transport)
    advisor = make_requesty_dossier_advisor(
        api_key="test-eu-key",
        issue_release=lambda *_a: None,
        reserve_call=lambda *_a: True,
        post=make_requesty_transport(),
    )
    advisor.decide({"source_options": {"p1": "Clause 1"}, "claim_quote": "Test", "source_paragraphs": {"p1": "Clause 1"}})
    assert seen == [12.0]
    assert requesty_multipass_adapter.DEFAULT_LUNA_TIMEOUT_SECONDS == 45.0


def test_luna_max_tokens_headroom_prevents_reasoning_token_json_truncation() -> None:
    seen_max_tokens: list[int] = []

    def spy_post(_key: str, _url: str, payload: dict[str, Any]) -> dict[str, Any]:
        seen_max_tokens.append(int(payload["max_tokens"]))
        return {"choices": [{"message": {"content": json.dumps({"claims": []})}}]}

    pass1, pass2 = multipass_provider_ports("test-eu-key", post=spy_post)
    pass1({"mode": "pass1", "paragraphs": [{"ordinal": 1, "text": "Voir Pièce 1."}]})
    pass2({"mode": "pass2", "paragraphs": [{"ordinal": 1, "text": "Voir Pièce 1."}]})
    assert seen_max_tokens == [
        requesty_multipass_adapter.DEFAULT_PASS1_MAX_TOKENS,
        requesty_multipass_adapter.DEFAULT_PASS2_MAX_TOKENS,
    ]
    assert seen_max_tokens[0] >= 2048
    assert seen_max_tokens[1] >= 1536


def test_pass1_truncated_json_with_finish_reason_length_fails_closed_preserving_completed_blocks(
    tmp_path: Path,
) -> None:
    """HTTP 200 + finish_reason='length' + truncated JSON -> provider_error, zero retries, block 0 kept."""
    from copy import deepcopy

    from cryptography.fernet import Fernet

    dossier = build_realistic_180p_dossier()
    draft = dossier["draft_bytes"]
    report, _ = _brief_report(draft, salt="truncated-pass1-")
    report["findings"] = [
        {
            "reference_id": "ref-0001",
            "literal": "Pièce 9",
            "identity": "not_in_inventory",
            "page_mapping": "unmapped",
            "technical_check": "unresolved",
        }
    ]
    deterministic_before = deepcopy(report["findings"])
    ledger = ReviewRunLedger(tmp_path / "trunc_p1.sqlite3", Fernet.generate_key())
    attempts = 0

    def truncating_post(_key: str, _url: str, payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        body = json.loads(payload["messages"][1]["content"])
        if attempts == 1:
            p0 = body["paragraphs"][0]
            return {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "claims": [
                                        {
                                            "paragraph_ordinal": p0["ordinal"],
                                            "exact_quote": p0["text"][:50],
                                            "invoked_reference_raw": None,
                                            "claim_kind": "factual",
                                        }
                                    ]
                                }
                            )
                        },
                    }
                ]
            }
        # Block 1: HTTP 200 with finish_reason="length" and truncated mid-object JSON
        p_trunc = body["paragraphs"][0]
        truncated_json = (
            '{"claims": [{"paragraph_ordinal": '
            + str(p_trunc["ordinal"])
            + ', "exact_quote": "'
            + p_trunc["text"][:30]
        )
        return {
            "choices": [{"finish_reason": "length", "message": {"content": truncated_json}}],
            "usage": {"completion_tokens": 768, "completion_tokens_details": {"reasoning_tokens": 558}},
        }

    advisor = make_requesty_luna_multipass_advisor(
        api_key="test-eu-key",
        issue_release=_release_issuer,
        reserve_call=lambda g, _s: g.expires_at > datetime.now(UTC),
        max_calls_per_snapshot=12,
        max_pass1_calls=8,
        max_pass2_calls=4,
        post=truncating_post,
        run_ledger=ledger,
    )
    result = advisor.run_queue(
        report=report,
        original=draft,
        bearer="bearer-trunc-p1",
        enable_pass2=True,
        max_calls=12,
        require_current_scope=lambda: None,
    )
    assert attempts == 2  # Block 0 ok, Block 1 truncated -> halted, ZERO automatic retries
    cov = result["coverage"]
    assert cov["pass1_halted_reason"] == "provider_error"
    assert cov["analyzed_by_luna_count"] == 8  # Block 0 preserved
    assert cov["analysis_interrupted_count"] == 8  # Block 1 interrupted (never analyzed)
    assert cov["not_examined_count"] == 15  # Blocks 2 & 3 explicitly not_examined
    assert cov["analyzed_means_verified"] is False
    # No partial JSON from Block 1 accepted; only Block 0's complete anchored claim survives
    assert len(result["claims"]) == 1
    assert result["claims"][0]["discovered_by"] == "pass1"
    # Deterministic verdicts remain strictly immutable
    assert report["findings"] == deterministic_before
    # Replay does not re-attempt
    replay = advisor.run_queue(
        report=report,
        original=draft,
        bearer="bearer-trunc-p1",
        enable_pass2=True,
        max_calls=12,
        require_current_scope=lambda: None,
    )
    assert attempts == 2
    assert replay["idempotent_replay"] is True


def test_pass2_truncated_json_with_finish_reason_length_preserves_pass1_claims(
    tmp_path: Path,
) -> None:
    """Pass 2 HTTP 200 + finish_reason='length' + truncated JSON -> provider_error, Pass-1 preserved."""
    from cryptography.fernet import Fernet

    dossier = build_realistic_180p_dossier()
    draft = dossier["draft_bytes"]
    report, _ = _brief_report(draft, salt="truncated-pass2-")
    ledger = ReviewRunLedger(tmp_path / "trunc_p2.sqlite3", Fernet.generate_key())
    pass1_calls = 0
    pass2_calls = 0

    def pass2_truncating_post(_key: str, _url: str, payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal pass1_calls, pass2_calls
        body = json.loads(payload["messages"][1]["content"])
        mode = str(body.get("mode", ""))
        if "pass1" in mode:
            pass1_calls += 1
            p0 = body["paragraphs"][0]
            return {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "claims": [
                                        {
                                            "paragraph_ordinal": p0["ordinal"],
                                            "exact_quote": p0["text"][:50],
                                            "invoked_reference_raw": None,
                                            "claim_kind": "factual",
                                        }
                                    ]
                                }
                            )
                        },
                    }
                ]
            }
        pass2_calls += 1
        return {
            "choices": [
                {
                    "finish_reason": "length",
                    "message": {"content": '{"claims": [{"paragraph_ordinal": 2, "exact_quote": "trun'},
                }
            ],
            "usage": {"completion_tokens": 512, "completion_tokens_details": {"reasoning_tokens": 410}},
        }

    advisor = make_requesty_luna_multipass_advisor(
        api_key="test-eu-key",
        issue_release=_release_issuer,
        reserve_call=lambda g, _s: g.expires_at > datetime.now(UTC),
        max_calls_per_snapshot=12,
        max_pass1_calls=8,
        max_pass2_calls=4,
        post=pass2_truncating_post,
        run_ledger=ledger,
    )
    result = advisor.run_queue(
        report=report,
        original=draft,
        bearer="bearer-trunc-p2",
        enable_pass2=True,
        max_calls=12,
        require_current_scope=lambda: None,
    )
    assert pass1_calls == 4  # All 4 Pass-1 blocks completed cleanly
    assert pass2_calls == 1  # Pass-2 truncated on first block -> halted, ZERO automatic retries
    cov = result["coverage"]
    assert cov["pass1_halted_reason"] is None
    assert cov["pass2_halted_reason"] == "provider_error"
    # All 4 Pass-1 anchored claims remain preserved; zero partial Pass-2 claims accepted
    assert len(result["claims"]) == 4
    assert all(c["discovered_by"] == "pass1" for c in result["claims"])
    assert cov["analysis_interrupted_count"] >= 1
    assert cov["analyzed_means_verified"] is False
