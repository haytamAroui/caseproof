"""Permanent regression tests for the Windows synthetic handoff receiver (Phase 3)."""

from __future__ import annotations

import io
import zipfile
from typing import Any
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.asymmetric import rsa

from scripts.synthetic_reviewer_handoff import LABEL, _padding, open_packet, seal
from scripts.windows_handoff_receiver import (
    ARTIFACT_NAME,
    PACKET_FILENAME,
    HandoffReceiverError,
    TransientHandoffError,
    receive_synthetic_handoff,
)

_SHA = "a" * 40


def _make_packet_payload(language: str, git_sha: str = _SHA) -> dict[str, Any]:
    sources = {str(uuid4()): "1" * 64 for _ in range(4)}
    return {
        "case": str(uuid4()),
        "brief": next(iter(sources)),
        "actor": str(uuid4()),
        "email": f"caseproof-ci-owner-{uuid4()}@example.com",
        "password": "synthetic-only-password-value",
        "snapshot": "2" * 64,
        "sources": sources,
        "git_sha": git_sha,
        "language": language,
    }


def _zip_packet(raw: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(PACKET_FILENAME, raw)
    return buf.getvalue()


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeGitHubClient:
    def __init__(
        self,
        *,
        existing_runs: list[dict[str, Any]] | None = None,
        run_sequence: list[dict[str, Any]] | None = None,
        artifacts_sequence: list[list[dict[str, Any]]] | None = None,
        zip_bytes: bytes = b"",
        fail_polls: int = 0,
    ) -> None:
        self.existing_runs = list(existing_runs or [])
        self.run_sequence = list(run_sequence or [])
        self.artifacts_sequence = list(artifacts_sequence or [])
        self.zip_bytes = zip_bytes
        self.fail_polls = fail_polls
        self.dispatched = 0
        self.last_inputs: dict[str, str] = {}
        self.poll_idx = 0
        self.art_idx = 0

    def list_runs(self, *, repo: str, workflow: str, branch: str) -> list[dict[str, Any]]:
        if self.dispatched:
            return [*self.existing_runs, {"id": 9001, "head_sha": _SHA, "status": "queued"}]
        return list(self.existing_runs)

    def dispatch(self, *, repo: str, workflow: str, branch: str, inputs: dict[str, str]) -> None:
        self.dispatched += 1
        self.last_inputs = dict(inputs)

    def get_run(self, *, repo: str, run_id: int) -> dict[str, Any]:
        if self.fail_polls > 0:
            self.fail_polls -= 1
            raise TransientHandoffError("temporary network glitch")
        idx = min(self.poll_idx, len(self.run_sequence) - 1)
        self.poll_idx += 1
        return self.run_sequence[idx]

    def list_artifacts(self, *, repo: str, run_id: int) -> list[dict[str, Any]]:
        idx = min(self.art_idx, len(self.artifacts_sequence) - 1)
        self.art_idx += 1
        return self.artifacts_sequence[idx]

    def download_artifact_zip(self, *, repo: str, artifact_id: int) -> bytes:
        return self.zip_bytes


def test_retrieves_artifact_while_workflow_is_still_running_after_long_queue() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    payload = _make_packet_payload("fr")
    sealed = seal(key.public_key(), payload)
    clock = FakeClock()
    client = FakeGitHubClient(
        run_sequence=[
            {"id": 9001, "head_sha": _SHA, "run_attempt": 1, "status": "queued"},
            {"id": 9001, "head_sha": _SHA, "run_attempt": 1, "status": "in_progress"},
            {"id": 9001, "head_sha": _SHA, "run_attempt": 1, "status": "in_progress"},
        ],
        artifacts_sequence=[
            [],
            [],
            [{"id": 77, "name": ARTIFACT_NAME, "expired": False, "created_at": "2026-12-20T18:50:05Z"}],
        ],
        zip_bytes=_zip_packet(sealed),
    )
    received = receive_synthetic_handoff(
        client,
        language="fr",
        expected_sha=_SHA,
        private_key=key,
        poll_interval_seconds=5.0,
        queue_timeout_seconds=1800.0,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    assert client.dispatched == 1
    assert client.last_inputs["synthetic_language"] == "fr"
    assert received.language == "fr"
    assert received.run_id == 9001
    assert received.packet == payload
    summary = received.redacted_summary()
    assert payload["password"] not in str(summary)
    assert payload["email"] not in str(summary)
    assert any(p["phase"] == "decrypted_verified" for p in summary["timeline"])


def test_prevents_duplicate_dispatch_when_run_already_active() -> None:
    client = FakeGitHubClient(
        existing_runs=[{"id": 50662075097, "head_sha": _SHA, "status": "queued"}]
    )
    with pytest.raises(HandoffReceiverError, match="DUPLICATE_DISPATCH_REFUSED"):
        receive_synthetic_handoff(client, language="fr", expected_sha=_SHA)
    assert client.dispatched == 0


def test_rejects_wrong_language_packet_fr_vs_nl() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    nl_payload = _make_packet_payload("nl")
    sealed = seal(key.public_key(), nl_payload)
    client = FakeGitHubClient(
        run_sequence=[{"id": 9001, "head_sha": _SHA, "run_attempt": 1, "status": "in_progress"}],
        artifacts_sequence=[[{"id": 1, "name": ARTIFACT_NAME, "expired": False}]],
        zip_bytes=_zip_packet(sealed),
    )
    with pytest.raises(RuntimeError, match="HANDOFF_PACKET_LANGUAGE_MISMATCH"):
        receive_synthetic_handoff(client, language="fr", expected_sha=_SHA, private_key=key)


def test_rejects_expired_fernet_packet() -> None:
    import base64
    import json
    import time

    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    payload = _make_packet_payload("fr")
    secret = Fernet.generate_key()
    old_token = Fernet(secret).encrypt_at_time(
        json.dumps(payload, separators=(",", ":")).encode(), int(time.time()) - 400
    )
    wrapped = key.public_key().encrypt(secret, _padding())
    expired_packet = LABEL + b"\n" + base64.b64encode(wrapped) + b"\n" + old_token
    with pytest.raises(InvalidToken):
        open_packet(key, expired_packet, expected_language="fr")
    client = FakeGitHubClient(
        run_sequence=[{"id": 9001, "head_sha": _SHA, "run_attempt": 1, "status": "in_progress"}],
        artifacts_sequence=[[{"id": 2, "name": ARTIFACT_NAME, "expired": False}]],
        zip_bytes=_zip_packet(expired_packet),
    )
    with pytest.raises(HandoffReceiverError, match="HANDOFF_PACKET_EXPIRED_OR_CORRUPT"):
        receive_synthetic_handoff(client, language="fr", expected_sha=_SHA, private_key=key)


def test_rejects_mismatched_sha_wrong_attempt_and_ambiguous_artifacts() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    bad_sha = FakeGitHubClient(
        run_sequence=[{"id": 9001, "head_sha": "b" * 40, "run_attempt": 1, "status": "in_progress"}],
        artifacts_sequence=[[]],
    )
    with pytest.raises(HandoffReceiverError, match="HANDOFF_RUN_SHA_MISMATCH"):
        receive_synthetic_handoff(bad_sha, language="nl", expected_sha=_SHA, private_key=key)

    bad_attempt = FakeGitHubClient(
        run_sequence=[{"id": 9001, "head_sha": _SHA, "run_attempt": 2, "status": "in_progress"}],
        artifacts_sequence=[[]],
    )
    with pytest.raises(HandoffReceiverError, match="HANDOFF_RUN_ATTEMPT_INVALID"):
        receive_synthetic_handoff(bad_attempt, language="nl", expected_sha=_SHA, private_key=key)

    dup_art = FakeGitHubClient(
        run_sequence=[{"id": 9001, "head_sha": _SHA, "run_attempt": 1, "status": "in_progress"}],
        artifacts_sequence=[[
            {"id": 1, "name": ARTIFACT_NAME, "expired": False},
            {"id": 2, "name": ARTIFACT_NAME, "expired": False},
        ]],
    )
    with pytest.raises(HandoffReceiverError, match="HANDOFF_ARTIFACT_AMBIGUOUS"):
        receive_synthetic_handoff(dup_art, language="nl", expected_sha=_SHA, private_key=key)


def test_recovers_from_transient_network_errors_and_handles_run_failure() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    payload = _make_packet_payload("nl")
    clock = FakeClock()
    client = FakeGitHubClient(
        fail_polls=2,
        run_sequence=[{"id": 9001, "head_sha": _SHA, "run_attempt": 1, "status": "in_progress"}],
        artifacts_sequence=[[{"id": 9, "name": ARTIFACT_NAME, "expired": False}]],
        zip_bytes=_zip_packet(seal(key.public_key(), payload)),
    )
    got = receive_synthetic_handoff(
        client, language="nl", expected_sha=_SHA, private_key=key,
        poll_interval_seconds=1.0, monotonic=clock.monotonic, sleep=clock.sleep,
    )
    assert got.language == "nl"

    failed = FakeGitHubClient(
        run_sequence=[{"id": 9001, "head_sha": _SHA, "run_attempt": 1, "status": "completed", "conclusion": "failure"}],
        artifacts_sequence=[[]],
    )
    with pytest.raises(HandoffReceiverError, match="HANDOFF_RUN_COMPLETED_WITHOUT_ARTIFACT:failure"):
        receive_synthetic_handoff(failed, language="fr", expected_sha=_SHA, private_key=key)


def test_survives_six_consecutive_transient_errors_and_caps_at_default_twelve() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    payload = _make_packet_payload("fr")
    clock = FakeClock()
    survives = FakeGitHubClient(
        fail_polls=6,
        run_sequence=[{"id": 9001, "head_sha": _SHA, "run_attempt": 1, "status": "in_progress"}],
        artifacts_sequence=[[{"id": 11, "name": ARTIFACT_NAME, "expired": False}]],
        zip_bytes=_zip_packet(seal(key.public_key(), payload)),
    )
    got = receive_synthetic_handoff(
        survives, language="fr", expected_sha=_SHA, private_key=key,
        poll_interval_seconds=5.0, queue_timeout_seconds=1800.0,
        monotonic=clock.monotonic, sleep=clock.sleep,
    )
    assert got.language == "fr"
    assert clock.now <= 180.0

    exhausted = FakeGitHubClient(fail_polls=20)
    with pytest.raises(HandoffReceiverError, match="HANDOFF_POLL_TRANSPORT_EXHAUSTED"):
        receive_synthetic_handoff(
            exhausted, language="fr", expected_sha=_SHA, private_key=key,
            poll_interval_seconds=1.0, queue_timeout_seconds=1800.0,
            monotonic=clock.monotonic, sleep=clock.sleep,
        )
