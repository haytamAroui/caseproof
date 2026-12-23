"""Observation-only dry-run CLI for already-acquired local release receipts."""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from application.litigation.corpus_release import Candidate, observe

MAX_INPUT = 512 * 1024


def _read(path: Path) -> Candidate:
    with path.open("rb") as stream:
        raw = stream.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise ValueError("candidate receipt exceeds observation limit")
    candidate = Candidate.from_payload(json.loads(raw))
    _ = candidate.digest
    return candidate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate_receipt", type=Path)
    prior = parser.add_mutually_exclusive_group()
    prior.add_argument("--previous", type=Path)
    prior.add_argument("--ledger", type=Path, help="read-only pointer from the one configured operator ledger")
    args = parser.parse_args()
    candidate = _read(args.candidate_receipt)
    previous = _read(args.previous) if args.previous else None
    generation = None
    if args.ledger:
        uri = args.ledger.resolve(strict=True).as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        try:
            row = conn.execute(
                "select current_default.digest,generation,payload from current_default "
                "left join candidate on candidate.digest=current_default.digest where singleton=1"
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            parser.error("release ledger is not initialized")
        digest, generation, payload = row
        if digest is not None:
            previous = Candidate.from_payload(json.loads(payload))
            if previous.digest != digest:
                parser.error("release ledger pointer failed integrity check")
    print(json.dumps({
        "mode": "offline_observation",
        "observed_generation": generation,
        "candidate_sha256": candidate.digest,
        "changed": observe(previous, candidate),
        "eligible_for_publication": False,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
