"""Private offline release ledger for Belgian legal corpus defaults.

Authoritative inputs come from approved registry/acquisition and review workflows.
This module is not a public API, publisher fetcher, or legal approval engine.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


class ReleaseRefused(ValueError):
    """The operation did not change the default."""


def _sha(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _clock(now: datetime) -> float:
    if now.utcoffset() is None:
        raise ReleaseRefused("release requires an explicit timezone")
    return now.timestamp()


@dataclass(frozen=True, slots=True)
class SourceObservation:
    resource_id: str
    original_sha256: str
    articles_sha256: str
    rights_version: int
    # Empty for v1. A v2 observation names an exact captured edition, never an aggregate pretending to be raw bytes.
    edition_id: str | None = None
    record_version: str | None = None

    @property
    def observation_id(self) -> str:
        return self.resource_id if self.edition_id is None else _json([self.resource_id,self.edition_id,self.record_version])

    def __post_init__(self) -> None:
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,159}", self.resource_id)
            or not _sha(self.original_sha256) or not _sha(self.articles_sha256)
            or type(self.rights_version) is not int or self.rights_version < 1
            or (self.edition_id is None) != (self.record_version is None)
            or any(not isinstance(v,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:_/-]{0,255}",v)
                   for v in (self.edition_id,self.record_version) if v is not None)
        ):
            raise ReleaseRefused("invalid registered resource observation")


@dataclass(frozen=True, slots=True)
class Candidate:
    manifest_sha256: str
    pack_sha256: str
    parser_build: str
    acquired_by: str
    sources: tuple[SourceObservation, ...]
    coverage: tuple[str, ...]

    def payload(self) -> dict[str, Any]:
        return {
            "manifest_sha256": self.manifest_sha256, "pack_sha256": self.pack_sha256,
            "parser_build": self.parser_build, "acquired_by": self.acquired_by,
            "sources": [{k:v for k,v in asdict(x).items() if v is not None}
                        for x in sorted(self.sources, key=lambda x: x.observation_id)],
            "coverage": sorted(self.coverage),
        }

    @property
    def digest(self) -> str:
        if (
            not _sha(self.manifest_sha256) or not _sha(self.pack_sha256)
            or not self.parser_build.strip() or not self.acquired_by.strip()
            or not 1 <= len(self.sources) <= 128 or not self.coverage
            or len(set(self.coverage)) != len(self.coverage)
            or any(not item.strip() for item in self.coverage)
            or len({x.observation_id for x in self.sources}) != len(self.sources)
        ):
            raise ReleaseRefused("invalid immutable candidate")
        return hashlib.sha256(_json(self.payload()).encode()).hexdigest()

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> Candidate:
        return cls(
            payload["manifest_sha256"], payload["pack_sha256"], payload["parser_build"],
            payload["acquired_by"], tuple(SourceObservation(**p) for p in payload["sources"]),
            tuple(payload["coverage"]),
        )


def bind_reviewed_manifest(
    *, manifest_bytes: bytes, trusted_manifest_sha256: str, pack_sha256: str,
    parser_build: str, acquired_by: str, rights_versions: dict[str, int],
    registry_contains: Callable[[str], bool],
) -> Candidate:
    """Bind the #300 manifest after its independent reopen/integrity check.

    The caller must pass the hash of the reopened serialized pack, not a
    candidate's assertion about it. This adapter does not prove provenance.
    """
    if len(manifest_bytes) > 16 * 1024 * 1024 or hashlib.sha256(manifest_bytes).hexdigest() != trusted_manifest_sha256:
        raise ReleaseRefused("reviewed manifest integrity mismatch")
    try:
        manifest = json.loads(manifest_bytes)
        multi = manifest["schema"] == "caseproof-reviewed-pack-v2"
        if (not multi and manifest["schema"] != "caseproof-reviewed-pack-v1") or manifest["state"] != "unpublished_candidate":
            raise ReleaseRefused("unsupported reviewed manifest")
        if manifest["serialized_pack_sha256"] != pack_sha256:
            raise ReleaseRefused("reviewed manifest did not bind the reopened transport")
        def scope_key(row: dict[str, Any]) -> str:
            return _json([row["resource_id"],row["edition_id"],row["record_version"]]) if multi else row["resource_id"]

        components = {scope_key(item): item for item in manifest["components"]}
        if len(components) != len(manifest["components"]):
            raise ReleaseRefused("duplicate source resource")
        by_source: dict[str, list[tuple[str, str]]] = {key: [] for key in components}
        coverage: list[str] = []
        reported = {scope_key(row): row for row in manifest["coverage"]}
        if len(reported) != len(manifest["coverage"]) or reported.keys() != components.keys():
            raise ReleaseRefused("coverage does not identify every registered resource once")
        seen: set[tuple[str, str]] = set()

        def covered(key: str, label: str, state: str) -> None:
            # FR and NL legitimately share a provision ID but never a source.
            if not isinstance(label, str) or not label.strip() or (key, label) in seen:
                raise ReleaseRefused("duplicate provision coverage within resource")
            seen.add((key, label))
            locator = json.loads(key) if multi else [key]
            coverage.append(_json([*locator, label, state]))

        for provision in manifest["provisions"]:
            key, label, digest = (
                scope_key(provision), provision["provision_id"], provision["article_sha256"],
            )
            if not _sha(digest):
                raise ReleaseRefused("invalid provision digest")
            if multi and (provision.get("record_version") != provision.get("pack_version")
                        or any(provision[k] != components[key][k] for k in ("act","subdivision","language","original_sha256"))):
                raise ReleaseRefused("provision does not match the reviewed edition")
            covered(key, label, "loaded")
            by_source[key].append((label, digest))
        sources = []
        for key, item in components.items():
            resource = item["resource_id"]
            if registry_contains(resource) is not True:
                raise ReleaseRefused("unregistered public resource")
            row = reported[key]
            if multi and any(row[k] != item[k] for k in ("act","subdivision","language")):
                raise ReleaseRefused("coverage does not match the reviewed edition")
            omitted = row["not_included"]
            if not isinstance(omitted, list) or type(row["loaded"]) is not int or row["loaded"] != len(by_source[key]):
                raise ReleaseRefused("loaded coverage disagrees with bound articles")
            states = {"pending_review": 0, "excluded": 0, "repealed": 0}
            for entry in omitted:
                state = entry["state"]
                if state not in states:
                    raise ReleaseRefused("unrecognized omitted provision")
                covered(key, entry["provision_id"], state)
                states[state] += 1
            if (not all(type(row[name]) is int and row[name] == n for name, n in states.items())
                    or type(row["expected"]) is not int or row["expected"] < 1
                    or row["expected"] != len(omitted) + len(by_source[key])):
                raise ReleaseRefused("scope accounting does not match the reviewed inventory")
            if not by_source[key]:
                # A pending-only language has no acquired bytes or usable rights.
                # Preserve the named gap without making a fictitious source.
                if any(item[name] is not None for name in (
                    "original_sha256", "rights_receipt_sha256", "acquisition_receipt_sha256", "source_uri",
                )):
                    raise ReleaseRefused("absent resource claims usable source metadata")
                continue
            article_digest = hashlib.sha256(_json(sorted(by_source[key])).encode()).hexdigest()
            sources.append(SourceObservation(resource, item["original_sha256"], article_digest, rights_versions[resource],
                           item["edition_id"] if multi else None, item["record_version"] if multi else None))
        candidate = Candidate(
            trusted_manifest_sha256, pack_sha256, parser_build, acquired_by, tuple(sources), tuple(coverage),
        )
        _ = candidate.digest
        return candidate
    except (KeyError, TypeError, UnicodeError) as exc:
        raise ReleaseRefused("invalid reviewed manifest") from exc


def observe(previous: Candidate | None, candidate: Candidate) -> dict[str, tuple[str, ...]]:
    """Compare acquired, frozen observations. No network and no promotion."""
    _ = candidate.digest
    old = {x.observation_id: x for x in previous.sources} if previous else {}
    new = {x.observation_id: x for x in candidate.sources}
    report: dict[str, tuple[str, ...]] = {}
    for key in sorted(old.keys() | new.keys()):
        if key not in old:
            report[key] = ("source_added",)
        elif key not in new:
            report[key] = ("source_removed",)
        else:
            report[key] = tuple(
                label for field, label in (
                    ("original_sha256", "original_bytes"),
                    ("articles_sha256", "article_text"),
                    ("rights_version", "rights"),
                ) if getattr(old[key], field) != getattr(new[key], field)
            )
    if previous and set(previous.coverage) != set(candidate.coverage):
        report["$coverage"] = ("coverage_changed",)
    return report


_SCHEMA = """
create table if not exists candidate(digest text primary key, payload text not null);
create table if not exists rights(
 resource text primary key, version integer not null, allowed integer not null, expires real not null
);
create table if not exists review(
 digest text not null references candidate(digest), review_version integer not null,
 reviewer text not null, basis text not null, approved integer not null, expires real not null,
 primary key(digest,review_version)
);
create table if not exists withdrawn(digest text primary key references candidate(digest));
create table if not exists current_default(
 singleton integer primary key check (singleton=1), digest text references candidate(digest),
 generation integer not null
);
insert or ignore into current_default values(1,null,0);
create table if not exists event(
 sequence integer primary key, action text not null, actor text not null, digest text,
 at_utc real not null, reason text not null
);
"""


class ReleaseLedger:
    """Single-node durable CAS repository; all writes use one SQLite transaction.

    Store the file in a private local directory. Do not mount on a distributed
    filesystem or expose direct write access to viewers/acquisition jobs.
    """

    def __init__(
        self, path: Path, *,
        authorize: Callable[[str, str], bool],
        verify_reviewed_candidate: Callable[[Candidate, str, datetime], bool],
        read_only: bool = False,
    ) -> None:
        self.path = path
        self._authorize = authorize
        # This trusted callback must independently reopen and verify the installed
        # candidate, publication receipt and permissions. Never supply candidate-
        # controlled metadata or a constant allow in an operational integration.
        self._verify_reviewed_candidate = verify_reviewed_candidate
        self._read_only = read_only
        if read_only:
            return  # Reader must not create or initialise a release database.
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
        conn.close()

    def _require_role(self, actor: str, action: str) -> None:
        if not actor.strip() or self._authorize(actor, action) is not True:
            raise ReleaseRefused("release operator not authorized")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self.path.resolve(strict=True).as_uri() + "?mode=ro" if self._read_only else self.path,
            uri=self._read_only, isolation_level=None, timeout=10,
        )
        conn.execute("pragma foreign_keys=on")
        return conn

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("begin" if self._read_only else "begin immediate")
            yield conn
            conn.execute("commit")
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _event(db: sqlite3.Connection, action: str, actor: str, digest: str | None,
               now: float, reason: str) -> None:
        if not actor.strip() or not reason.strip():
            raise ReleaseRefused("operator and reason required")
        db.execute(
            "insert into event(action,actor,digest,at_utc,reason) values(?,?,?,?,?)",
            (action, actor, digest, now, reason),
        )

    def stage(self, candidate: Candidate, *, now: datetime) -> str:
        digest, raw = candidate.digest, _json(candidate.payload())
        with self._tx() as db:
            self._require_role(candidate.acquired_by, "acquire")
            if db.execute("insert or ignore into candidate values(?,?)", (digest, raw)).rowcount:
                self._event(db, "staged", candidate.acquired_by, digest, _clock(now), "candidate")
            saved = db.execute("select payload from candidate where digest=?", (digest,)).fetchone()
            if saved is None or saved[0] != raw:
                raise ReleaseRefused("candidate integrity mismatch")
        return digest

    def record_rights(self, resource: str, version: int, *, allowed: bool, expires: datetime,
                      actor: str, reason: str, now: datetime) -> None:
        stamp, deadline = _clock(now), _clock(expires)
        if (
            not resource.strip() or type(version) is not int or version < 1 or type(allowed) is not bool
            or allowed and deadline <= stamp
        ):
            raise ReleaseRefused("invalid release rights decision")
        with self._tx() as db:
            self._require_role(actor, "rights")
            updated = db.execute(
                "insert into rights values(?,?,?,?) on conflict(resource) do update "
                "set version=excluded.version,allowed=excluded.allowed,expires=excluded.expires "
                "where rights.version<excluded.version",
                (resource, version, int(allowed), deadline),
            )
            if updated.rowcount != 1:
                raise ReleaseRefused("rights version is stale")
            self._event(db, "rights", actor, None, stamp, reason)

    @staticmethod
    def _candidate(db: sqlite3.Connection, digest: str) -> Candidate:
        row = db.execute("select payload from candidate where digest=?", (digest,)).fetchone()
        if row is None:
            raise ReleaseRefused("candidate unavailable")
        candidate = Candidate.from_payload(json.loads(row[0]))
        if candidate.digest != digest:
            raise ReleaseRefused("candidate integrity mismatch")
        return candidate

    def review(self, digest: str, *, review_version: int, reviewer: str, approved: bool, basis: str,
               expires: datetime, now: datetime) -> None:
        stamp, deadline = _clock(now), _clock(expires)
        if type(review_version) is not int or review_version < 1 or type(approved) is not bool:
            raise ReleaseRefused("invalid review decision")
        with self._tx() as db:
            self._require_role(reviewer, "review")
            candidate = self._candidate(db, digest)
            if reviewer == candidate.acquired_by or (approved and deadline <= stamp):
                raise ReleaseRefused("independent unexpired approval required")
            if approved and self._verify_reviewed_candidate(candidate, basis, now) is not True:
                raise ReleaseRefused("candidate has no trusted publication receipt")
            seen = db.execute("select max(review_version) from review where digest=?", (digest,)).fetchone()
            if seen[0] is not None and seen[0] >= review_version:
                raise ReleaseRefused("review version is stale")
            db.execute("insert into review values(?,?,?,?,?,?)",
                       (digest, review_version, reviewer, basis, int(approved), deadline))
            self._event(db, "approved" if approved else "rejected", reviewer, digest, stamp, basis)

    def _eligible(self, db: sqlite3.Connection, digest: str, now: datetime) -> str:
        candidate = self._candidate(db, digest)
        stamp = _clock(now)
        if db.execute("select 1 from withdrawn where digest=?", (digest,)).fetchone():
            raise ReleaseRefused("candidate withdrawn")
        review = db.execute(
            "select reviewer,approved,expires,basis from review where digest=? order by review_version desc limit 1",
            (digest,),
        ).fetchone()
        if not review or not review[1] or review[2] <= stamp:
            raise ReleaseRefused("candidate has no valid approval")
        for source in candidate.sources:
            rights = db.execute(
                "select version,allowed,expires from rights where resource=?", (source.resource_id,),
            ).fetchone()
            if not rights or rights[0] != source.rights_version or not rights[1] or rights[2] <= stamp:
                raise ReleaseRefused("candidate release rights expired or changed")
        self._require_role(str(review[0]), "review")
        if self._verify_reviewed_candidate(candidate, str(review[3]), now) is not True:
            raise ReleaseRefused("candidate publication receipt no longer valid")
        return str(review[0])

    def require_published(self, digest: str, *, now: datetime) -> Candidate:
        """Read a specific previously published pin, not a mutable default."""
        with self._tx() as db:
            if not _sha(digest) or not db.execute(
                "select 1 from event where digest=? and action in ('published','rollback')", (digest,),
            ).fetchone():
                raise ReleaseRefused("release was never published")
            self._eligible(db, digest, now)
            return self._candidate(db, digest)

    def pointer(self) -> tuple[str | None, int]:
        with self._tx() as db:
            digest, generation = db.execute("select digest,generation from current_default").fetchone()
            return digest, generation

    def available_default(self, *, now: datetime) -> str | None:
        with self._tx() as db:
            digest = db.execute("select digest from current_default").fetchone()[0]
            if digest is not None:
                try:
                    self._eligible(db, digest, now)
                except ReleaseRefused:
                    return None
            return digest if isinstance(digest, str) else None

    def publish(self, digest: str, *, expected: tuple[str | None, int], publisher: str, reason: str,
                now: datetime, rollback: bool = False) -> int:
        stamp = _clock(now)
        with self._tx() as db:
            self._require_role(publisher, "publish")
            current = db.execute("select digest,generation from current_default").fetchone()
            if current != expected:
                raise ReleaseRefused("default changed; start from the new generation")
            if rollback and not db.execute(
                "select 1 from event where digest=? and action in ('published','rollback')", (digest,),
            ).fetchone():
                raise ReleaseRefused("rollback target was never published")
            reviewer = self._eligible(db, digest, now)
            if publisher in {reviewer, self._candidate(db, digest).acquired_by}:
                raise ReleaseRefused("independent publisher required")
            generation = expected[1] + 1
            db.execute("update current_default set digest=?, generation=? where singleton=1", (digest, generation))
            self._event(db, "rollback" if rollback else "published", publisher, digest, stamp, reason)
            return generation

    def withdraw(self, digest: str, *, actor: str, reason: str, now: datetime) -> None:
        with self._tx() as db:
            self._require_role(actor, "withdraw")
            self._candidate(db, digest)
            db.execute("insert or ignore into withdrawn values(?)", (digest,))
            self._event(db, "withdrawn", actor, digest, _clock(now), reason)
