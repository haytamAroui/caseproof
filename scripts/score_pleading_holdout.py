"""Score independently adjudicated results for one frozen fictional FR/NL packet.

This tool does not generate reference labels, adjudicate legal questions, or
certify that the people submitting labels are independent or qualified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal
from zipfile import BadZipFile, ZipFile

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
CaseID = Annotated[str, StringConstraints(pattern=r"^CP-[0-9a-f]{16}$")]
EntryID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")]
ArtifactName = Annotated[str, StringConstraints(
    pattern=r"^(conclusions\.docx|prior-conclusions\.docx|inventory\.txt|(exhibit-[1-9][0-9]*\.pdf)|(authority-[1-9][0-9]*\.txt))$",
    max_length=50,
)]
Expected = Literal["issue", "abstain"]
Observed = Literal["alert", "abstain", "no_output", "cleared"]
_MAX_REPORT = 512 * 1024
_MAX_MEMBER = 4 * 1024 * 1024


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class _PacketCase(_Strict):
    id: CaseID
    language: Literal["fr", "nl"]
    files_sha256: Annotated[dict[ArtifactName, Hash], Field(min_length=3, max_length=16)]


class _Packet(_Strict):
    schema_version: Literal["caseproof-holdout-packet-v1"] = Field(alias="schema")
    status: Literal["UNREVIEWED"]
    cases: Annotated[list[_PacketCase], Field(min_length=1, max_length=32)]


class _Target(_Strict):
    id: EntryID
    expected: Expected
    observed: Observed
    output_id: EntryID | None
    exact_evidence: bool

    def outcome(self) -> str:
        shown = self.observed != "no_output"
        if shown != (self.output_id is not None) or (not shown and self.exact_evidence):
            raise ValueError("inconsistent observation-to-output mapping")
        if self.expected == "issue":
            if self.observed == "alert" and self.exact_evidence:
                return "issue_found_with_exact_evidence"
            if self.observed == "alert":
                return "issue_alert_wrong_evidence"
            return "issue_missed"
        if self.observed == "abstain" and self.exact_evidence:
            return "correct_abstention"
        if self.observed in ("alert", "cleared"):
            return "overclaim_on_abstention_target"
        return "missing_or_unexplained_abstention"


class _AdjudicatedCase(_Strict):
    id: CaseID
    targets: Annotated[list[_Target], Field(max_length=128)]
    unmatched_output_ids: Annotated[list[EntryID], Field(max_length=128)]
    manual_seconds: Annotated[int, Field(gt=0, le=86_400)]
    assisted_seconds: Annotated[int, Field(gt=0, le=86_400)]
    complete: Literal[True]


class _Adjudicated(_Strict):
    schema_version: Literal["caseproof-holdout-adjudication-v1"] = Field(alias="schema")
    packet_sha256: Hash
    run_sha256: Hash
    baseline_sha256: Hash
    cases: Annotated[list[_AdjudicatedCase], Field(min_length=1, max_length=32)]


class _RunCase(_Strict):
    id: CaseID
    outputs: Annotated[dict[EntryID, Literal["alert", "abstain", "cleared"]], Field(max_length=256)]


class _Run(_Strict):
    schema_version: Literal["caseproof-holdout-run-v1"] = Field(alias="schema")
    packet_sha256: Hash
    commit_sha: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
    cases: Annotated[list[_RunCase], Field(min_length=1, max_length=32)]


def _unique(values: list[str]) -> set[str]:
    result = set(values)
    if len(result) != len(values):
        raise ValueError("duplicate evaluation identifier")
    return result


def _read_member(z: ZipFile, name: str, limit: int) -> bytes:
    info = z.getinfo(name)
    if info.file_size > limit:
        raise ValueError("holdout packet member exceeds size limit")
    with z.open(info) as member:
        raw = member.read(limit + 1)
    if len(raw) != info.file_size or len(raw) > limit:
        raise ValueError("holdout packet member size mismatch")
    return raw


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _reject_duplicate_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    _unique([key for key, _ in pairs])
    return dict(pairs)


def score(packet_path: Path, adjudication: bytes, frozen_run: bytes, blind_baseline: bytes) -> dict[str, object]:
    """Summarize declared judgments without emitting names, prose or case data."""
    if any(not data or len(data) > _MAX_REPORT for data in (adjudication, frozen_run, blind_baseline)):
        raise ValueError("holdout adjudication exceeds size limit")
    review = _Adjudicated.model_validate(json.loads(adjudication, object_pairs_hook=_reject_duplicate_fields))
    if _sha(frozen_run) != review.run_sha256 or _sha(blind_baseline) != review.baseline_sha256:
        raise ValueError("review does not match the declared baseline and run digests")
    run = _Run.model_validate(json.loads(frozen_run, object_pairs_hook=_reject_duplicate_fields))
    if run.packet_sha256 != review.packet_sha256:
        raise ValueError("run does not match packet digest")
    if _unique([case.id for case in run.cases]) != _unique([case.id for case in review.cases]):
        raise ValueError("frozen run must cover the exact packet cases")
    with ZipFile(packet_path) as z:
        if len(z.infolist()) > 520:
            raise ValueError("holdout packet exceeds entry limit")
        names = _unique(z.namelist())
        manifest = _read_member(z, "manifest.json", _MAX_REPORT)
        if _sha(manifest) != review.packet_sha256:
            raise ValueError("adjudication does not match packet digest")
        packet = _Packet.model_validate(json.loads(manifest, object_pairs_hook=_reject_duplicate_fields))
        if _unique([c.id for c in packet.cases]) != _unique([c.id for c in review.cases]):
            raise ValueError("adjudication must cover the exact packet cases")
        expected_names = {"manifest.json", "REVIEW.md", "empty-submission.json"}
        total_size = 0
        for case in packet.cases:
            if not {"conclusions.docx", "inventory.txt", "exhibit-1.pdf"} <= case.files_sha256.keys():
                raise ValueError("holdout dossier is incomplete")
            for file, digest in case.files_sha256.items():
                member = f"{case.id}/{file}"
                expected_names.add(member)
                total_size += z.getinfo(member).file_size
                if total_size > 32 * 1024 * 1024 or _sha(_read_member(z, member, _MAX_MEMBER)) != digest:
                    raise ValueError("holdout packet content mismatch")
        if expected_names != names:
            raise ValueError("unexpected holdout packet files")

    languages = {c.id: c.language for c in packet.cases}
    by_language: dict[str, Counter[str]] = {"fr": Counter(), "nl": Counter()}
    run_outputs = {case.id: case.outputs for case in run.cases}
    for judged in review.cases:
        _unique([target.id for target in judged.targets])
        matched = _unique([target.output_id for target in judged.targets if target.output_id is not None])
        unmatched = _unique(judged.unmatched_output_ids)
        shown = run_outputs[judged.id]
        if matched & unmatched or matched | unmatched != shown.keys():
            raise ValueError("every visible output must be reconciled exactly once")
        for target in judged.targets:
            if target.output_id is not None and shown[target.output_id] != target.observed:
                raise ValueError("adjudication changes the frozen output state")
        unmatched_alerts = sum(shown[output_id] == "alert" for output_id in unmatched)
        totals = by_language[languages[judged.id]]
        totals.update(target.outcome() for target in judged.targets)
        totals["case_count"] += 1
        totals["adjudicated_targets"] += len(judged.targets)
        totals["false_alerts_unmatched"] += unmatched_alerts
        totals["other_unmatched_outputs"] += len(unmatched) - unmatched_alerts
        totals["manual_seconds"] += judged.manual_seconds
        totals["assisted_seconds"] += judged.assisted_seconds
    return {
        "schema": "caseproof-holdout-summary-v1",
        "scope": "synthetic_adjudicated_packet_only_not_a_release_decision",
        "packet_sha256": review.packet_sha256,
        "baseline_sha256": review.baseline_sha256,
        "run_sha256": review.run_sha256,
        "commit_sha": run.commit_sha,
        "adjudication_sha256": _sha(adjudication),
        "languages": {key: dict(value) for key, value in by_language.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, required=True)
    parser.add_argument("--adjudication", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        with (args.adjudication.open("rb") as source, args.run.open("rb") as run,
              args.baseline.open("rb") as baseline):
            summary = score(args.packet, source.read(_MAX_REPORT + 1),
                            run.read(_MAX_REPORT + 1), baseline.read(_MAX_REPORT + 1))
        with args.out.open("x", encoding="utf-8") as output:
            json.dump(summary, output, indent=2, sort_keys=True)
            output.write("\n")
    except (ValueError, KeyError, OSError, BadZipFile):
        parser.exit(2, "Holdout score unavailable: check the manifest, adjudication and new output path.\n")


if __name__ == "__main__":
    main()
