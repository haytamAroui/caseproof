"""Windows-compatible receiver for one-run encrypted synthetic reviewer handoffs.

Diagnosed root cause (2026-12-20 runs 50662075097 / 50662368052 / 50662571260):
GitHub Actions environment queueing delayed runner start by ~25 minutes while
the Windows script exited early and discarded its ephemeral decryption key.

Design invariants:
- Ephemeral 3072-bit RSA private key stays strictly in memory; never persisted.
- Fernet TTL (300 s) stays bounded from packet seal time; queue wait never eats TTL.
- Polls immediately while the workflow is running; NEVER waits for run completion.
- Binds exact (run_id, run_attempt == 1, head_sha, expected_language).
- Prevents duplicate concurrent workflow dispatches for the same branch.
- Uses monotonic deadlines and bounded retries for transient API/network errors.
- Redacts emails, passwords, tokens and private keys from every diagnostic record.
"""

from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from cryptography.fernet import InvalidToken
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from scripts.synthetic_reviewer_handoff import open_packet
from tests.fixtures.luna_languages import fixture_language

WORKFLOW_FILE = "dossier-live.yml"
ARTIFACT_NAME = "synthetic-reviewer-encrypted"
PACKET_FILENAME = "reviewer.enc"
DEFAULT_REPO = "haytamAroui/caseproof"
DEFAULT_BRANCH = "feat/luna-multipass-review-queue"
# Accommodates measured ~25 min GitHub Actions runner queue delay + ~4 min provisioning
# without inflating the 300 s Fernet packet TTL once sealed on the runner.
DEFAULT_QUEUE_TIMEOUT_SECONDS = 2400.0
DEFAULT_POLL_INTERVAL_SECONDS = 5.0
DEFAULT_MAX_CONSECUTIVE_ERRORS = 12
_MAX_RETRY_BACKOFF_SECONDS = 30.0


def _retry_delay(poll_interval: float, consecutive_errors: int, remaining: float) -> float:
    multiplier = float(min(2 ** max(0, consecutive_errors - 1), 6))
    scaled = min(_MAX_RETRY_BACKOFF_SECONDS, poll_interval * multiplier)
    return min(scaled, max(0.0, remaining))
_ACTIVE_STATUSES = frozenset({"queued", "in_progress", "waiting", "pending", "requested"})
_SHA40 = re.compile(r"[a-f0-9]{40}")


class HandoffReceiverError(RuntimeError):
    """Fail-closed receiver error carrying only non-secret codes."""


class TransientHandoffError(RuntimeError):
    """Retryable transport or temporary artifact-availability error."""


class HandoffGitHubClient(Protocol):
    def list_runs(self, *, repo: str, workflow: str, branch: str) -> list[dict[str, Any]]: ...
    def dispatch(self, *, repo: str, workflow: str, branch: str, inputs: dict[str, str]) -> None: ...
    def get_run(self, *, repo: str, run_id: int) -> dict[str, Any]: ...
    def list_artifacts(self, *, repo: str, run_id: int) -> list[dict[str, Any]]: ...
    def download_artifact_zip(self, *, repo: str, artifact_id: int) -> bytes: ...


@dataclass(frozen=True)
class ReceivedHandoff:
    run_id: int
    run_attempt: int
    git_sha: str
    language: str
    packet: dict[str, Any] = field(repr=False)
    timeline: tuple[tuple[str, float], ...]
    artifact_id: int
    artifact_created_at: str | None

    def redacted_summary(self) -> dict[str, Any]:
        """Non-secret diagnostic record safe for logs and reports."""
        return {
            "run_id": self.run_id,
            "run_attempt": self.run_attempt,
            "git_sha": self.git_sha,
            "language": self.language,
            "case": self.packet["case"],
            "brief": self.packet["brief"],
            "snapshot": self.packet["snapshot"],
            "source_count": len(self.packet["sources"]),
            "artifact_id": self.artifact_id,
            "artifact_created_at": self.artifact_created_at,
            "timeline": [{"phase": phase, "elapsed_s": round(ts, 2)} for phase, ts in self.timeline],
        }


def generate_ephemeral_keypair() -> tuple[rsa.RSAPrivateKey, str]:
    private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    der = private.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return private, base64.b64encode(der).decode("ascii")


def _extract_packet_bytes(archive_bytes: bytes) -> bytes:
    if len(archive_bytes) > 64 * 1024:
        raise HandoffReceiverError("HANDOFF_ARCHIVE_TOO_LARGE")
    try:
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
            names = zf.namelist()
            matches = [n for n in names if n == PACKET_FILENAME or n.endswith("/" + PACKET_FILENAME)]
            if len(matches) != 1:
                raise HandoffReceiverError("HANDOFF_ARCHIVE_PACKET_AMBIGUOUS")
            raw = zf.read(matches[0])
    except zipfile.BadZipFile as exc:
        raise TransientHandoffError("HANDOFF_ARCHIVE_INCOMPLETE") from exc
    if not raw or len(raw) > 10_000:
        raise HandoffReceiverError("HANDOFF_PACKET_SIZE_INVALID")
    return raw


def _identify_dispatched_run(
    client: HandoffGitHubClient,
    *,
    repo: str,
    workflow: str,
    branch: str,
    expected_sha: str,
    prior_run_ids: set[int],
    deadline: float,
    monotonic: Callable[[], float],
    sleep: Callable[[float], None],
    poll_interval: float,
) -> dict[str, Any]:
    """Wait briefly for the newly dispatched workflow run ID to appear on GitHub."""
    while True:
        runs = client.list_runs(repo=repo, workflow=workflow, branch=branch)
        candidates = [
            r for r in runs
            if isinstance(r.get("id"), int)
            and r["id"] not in prior_run_ids
            and r.get("head_sha") == expected_sha
        ]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            raise HandoffReceiverError("HANDOFF_AMBIGUOUS_DISPATCH_RUNS")
        if monotonic() >= deadline:
            raise HandoffReceiverError("HANDOFF_DISPATCH_NOT_VISIBLE_TIMEOUT")
        sleep(min(poll_interval, max(0.0, deadline - monotonic())))


def receive_synthetic_handoff(
    client: HandoffGitHubClient,
    *,
    language: str,
    expected_sha: str,
    repo: str = DEFAULT_REPO,
    branch: str = DEFAULT_BRANCH,
    workflow: str = WORKFLOW_FILE,
    run_id: int | None = None,
    private_key: rsa.RSAPrivateKey | None = None,
    queue_timeout_seconds: float = DEFAULT_QUEUE_TIMEOUT_SECONDS,
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    max_consecutive_errors: int = DEFAULT_MAX_CONSECUTIVE_ERRORS,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> ReceivedHandoff:
    """Dispatch (once) or attach to an exact run and retrieve the encrypted packet while running."""
    fixture_language(language)
    if not _SHA40.fullmatch(expected_sha):
        raise HandoffReceiverError("HANDOFF_EXPECTED_SHA_INVALID")
    if queue_timeout_seconds <= 0 or poll_interval_seconds <= 0 or max_consecutive_errors < 1:
        raise HandoffReceiverError("HANDOFF_TIMEOUT_CONFIG_INVALID")

    start = monotonic()
    deadline = start + queue_timeout_seconds
    timeline: list[tuple[str, float]] = []

    def mark(phase: str) -> None:
        timeline.append((phase, monotonic() - start))

    if run_id is None:
        if private_key is None:
            private_key, pub_b64 = generate_ephemeral_keypair()
        else:
            der = private_key.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            pub_b64 = base64.b64encode(der).decode("ascii")
        existing = client.list_runs(repo=repo, workflow=workflow, branch=branch)
        active = [r for r in existing if r.get("status") in _ACTIVE_STATUSES]
        if active:
            raise HandoffReceiverError(
                f"DUPLICATE_DISPATCH_REFUSED:active_run_id={active[0].get('id')}"
            )
        prior_ids = {int(r["id"]) for r in existing if isinstance(r.get("id"), int)}
        client.dispatch(
            repo=repo,
            workflow=workflow,
            branch=branch,
            inputs={
                "synthetic_handoff_public": pub_b64,
                "synthetic_language": language,
            },
        )
        mark("dispatched")
        discovered = _identify_dispatched_run(
            client,
            repo=repo,
            workflow=workflow,
            branch=branch,
            expected_sha=expected_sha,
            prior_run_ids=prior_ids,
            deadline=deadline,
            monotonic=monotonic,
            sleep=sleep,
            poll_interval=min(poll_interval_seconds, 3.0),
        )
        target_run_id = int(discovered["id"])
    else:
        if private_key is None:
            raise HandoffReceiverError("HANDOFF_PRIVATE_KEY_REQUIRED_FOR_ATTACH")
        target_run_id = run_id
        mark("attached")

    seen_phases: set[str] = set()
    consecutive_errors = 0

    while True:
        try:
            run = client.get_run(repo=repo, run_id=target_run_id)
            consecutive_errors = 0
        except TransientHandoffError:
            consecutive_errors += 1
            if consecutive_errors >= max_consecutive_errors or monotonic() >= deadline:
                raise HandoffReceiverError("HANDOFF_POLL_TRANSPORT_EXHAUSTED") from None
            sleep(_retry_delay(poll_interval_seconds, consecutive_errors, deadline - monotonic()))
            continue

        if run.get("id") != target_run_id:
            raise HandoffReceiverError("HANDOFF_RUN_ID_MISMATCH")
        if run.get("head_sha") != expected_sha:
            raise HandoffReceiverError("HANDOFF_RUN_SHA_MISMATCH")
        attempt = run.get("run_attempt", 1)
        if attempt != 1:
            raise HandoffReceiverError("HANDOFF_RUN_ATTEMPT_INVALID")

        status = str(run.get("status") or "")
        conclusion = run.get("conclusion")
        if status and status not in seen_phases:
            seen_phases.add(status)
            mark(f"run_{status}")

        # Always check for the encrypted artifact IMMEDIATELY — do NOT wait for workflow completion!
        try:
            artifacts = client.list_artifacts(repo=repo, run_id=target_run_id)
        except TransientHandoffError:
            consecutive_errors += 1
            if consecutive_errors >= max_consecutive_errors or monotonic() >= deadline:
                raise HandoffReceiverError("HANDOFF_ARTIFACT_POLL_EXHAUSTED") from None
            sleep(_retry_delay(poll_interval_seconds, consecutive_errors, deadline - monotonic()))
            continue

        matching = [a for a in artifacts if a.get("name") == ARTIFACT_NAME]
        if len(matching) > 1:
            raise HandoffReceiverError("HANDOFF_ARTIFACT_AMBIGUOUS")
        if len(matching) == 1:
            art = matching[0]
            if art.get("expired") is True:
                raise HandoffReceiverError("HANDOFF_ARTIFACT_EXPIRED")
            art_id = art.get("id")
            if not isinstance(art_id, int):
                raise HandoffReceiverError("HANDOFF_ARTIFACT_ID_INVALID")
            mark("artifact_ready")
            try:
                archive = client.download_artifact_zip(repo=repo, artifact_id=art_id)
                packet_bytes = _extract_packet_bytes(archive)
            except TransientHandoffError:
                consecutive_errors += 1
                if consecutive_errors >= max_consecutive_errors or monotonic() >= deadline:
                    raise HandoffReceiverError("HANDOFF_DOWNLOAD_EXHAUSTED") from None
                sleep(_retry_delay(poll_interval_seconds, consecutive_errors, deadline - monotonic()))
                continue
            mark("downloaded")
            try:
                packet = open_packet(
                    private_key,
                    packet_bytes,
                    expected_language=language,
                    expected_git_sha=expected_sha,
                )
            except InvalidToken as exc:
                raise HandoffReceiverError("HANDOFF_PACKET_EXPIRED_OR_CORRUPT") from exc
            mark("decrypted_verified")
            return ReceivedHandoff(
                run_id=target_run_id,
                run_attempt=1,
                git_sha=expected_sha,
                language=language,
                packet=packet,
                timeline=tuple(timeline),
                artifact_id=art_id,
                artifact_created_at=art.get("created_at"),
            )

        if status == "completed":
            raise HandoffReceiverError(f"HANDOFF_RUN_COMPLETED_WITHOUT_ARTIFACT:{conclusion}")
        if monotonic() >= deadline:
            raise HandoffReceiverError(f"HANDOFF_QUEUE_OR_PROVISION_TIMEOUT:{status}")
        sleep(min(poll_interval_seconds, max(0.0, deadline - monotonic())))


class GhCliHandoffClient:
    """Windows-safe GitHub CLI adapter using subprocess argument lists (no shell interpolation)."""

    def _api_json(self, path: str) -> Any:
        try:
            res = subprocess.run(
                ["gh", "api", path],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TransientHandoffError("GH_API_TRANSPORT_ERROR") from exc
        if res.returncode != 0:
            raise TransientHandoffError("GH_API_NONZERO")
        return json.loads(res.stdout)

    def list_runs(self, *, repo: str, workflow: str, branch: str) -> list[dict[str, Any]]:
        data = self._api_json(f"repos/{repo}/actions/workflows/{workflow}/runs?branch={branch}&per_page=20")
        return list(data.get("workflow_runs", []))

    def dispatch(self, *, repo: str, workflow: str, branch: str, inputs: dict[str, str]) -> None:
        cmd = ["gh", "workflow", "run", workflow, "--repo", repo, "--ref", branch]
        for key, value in inputs.items():
            cmd.extend(["-f", f"{key}={value}"])
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HandoffReceiverError("GH_DISPATCH_TRANSPORT_ERROR") from exc
        if res.returncode != 0:
            raise HandoffReceiverError("GH_DISPATCH_FAILED")

    def get_run(self, *, repo: str, run_id: int) -> dict[str, Any]:
        return dict(self._api_json(f"repos/{repo}/actions/runs/{run_id}"))

    def list_artifacts(self, *, repo: str, run_id: int) -> list[dict[str, Any]]:
        data = self._api_json(f"repos/{repo}/actions/runs/{run_id}/artifacts")
        return list(data.get("artifacts", []))

    def download_artifact_zip(self, *, repo: str, artifact_id: int) -> bytes:
        try:
            res = subprocess.run(
                ["gh", "api", f"repos/{repo}/actions/artifacts/{artifact_id}/zip"],
                capture_output=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TransientHandoffError("GH_ARTIFACT_DOWNLOAD_ERROR") from exc
        if res.returncode != 0 or not res.stdout:
            raise TransientHandoffError("GH_ARTIFACT_DOWNLOAD_NONZERO")
        return res.stdout
