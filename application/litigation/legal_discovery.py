"""Read-only, local statutory *discovery*, never a source or verdict.

The SQLite artifact contains public mirror metadata only: no article text, draft
text, private case identity, source review, rights grant, or corpus record.
Historical and cross-check adapters cannot seed this candidate index. A candidate
only points to an article marker in a pinned mirror; applicability, authority
and use permissions remain unestablished. Treat a miss as a coverage limitation.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import tempfile
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

LAWCODEX_SOURCE = "LawCodex/be"
LAWCODEX_COMMIT = "cbfb9da3336b0360cd663b8aadecefabd950ef4e"
LAWCODEX_SNAPSHOT_DATE = "2026-10-15"
SYNTHETIC_SOURCE = "synthetic:test"
SYNTHETIC_COMMIT = "0" * 40

CIVIL_ACT = "belgium:code-civil"
OLD_CIVIL_ACT = "belgium:old-code-civil"
AMBIGUOUS_CIVIL_ACT = "belgium:civil-code-unspecified"
JUDICIAL_ACT = "belgium:code-judiciaire"

# This is a bounded pilot search *scope*, not a table of law or an edition decision.
# Extend via a separately reviewed source catalog/adapter; this module does not
# claim full Belgian coverage or query arbitrary source identities.
_SUBDIVISIONS = {
    CIVIL_ACT: frozenset({"book-5", "book-8"}),
    OLD_CIVIL_ACT: frozenset({None}),
    JUDICIAL_ACT: frozenset(f"part-{n}" for n in range(1, 9)),
}
_ATOM = re.compile(r"[a-z][a-z0-9:-]{0,95}", re.ASCII)
_ARTICLE = re.compile(
    r"[1-9][0-9]{0,3}(?:[./-][0-9]{1,4})*"
    r"(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies)?", re.ASCII,
)
_NUMAC = re.compile(r"[0-9]{4}[0-9A-Z][0-9]{5}", re.ASCII)
_COMMIT = re.compile(r"[0-9a-f]{40}", re.ASCII)
_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)
_ELI_PATH = re.compile(
    r"/eli/(loi|wet)/([0-9]{4})/([0-9]{2})/([0-9]{2})/([0-9]{4}[0-9A-Z][0-9]{5})/justel",
    re.ASCII,
)
_ELI_HOSTS = frozenset({"ejustice.just.fgov.be", "www.ejustice.just.fgov.be"})

MAX_INDEX_ROWS = 200_000
MAX_INDEX_BYTES = 256 * 1024 * 1024
_SCHEMA_VERSION = 1
_APPLICATION_ID = 0x43504449  # CPDI: CaseProof Discovery Index


def _matches(pattern: re.Pattern[str], value: object, *, limit: int) -> bool:
    return type(value) is str and len(value) <= limit and pattern.fullmatch(value) is not None


def _date(value: object) -> None:
    if not isinstance(value, str) or not _matches(_DATE, value, limit=10):
        raise ValueError("invalid ISO date")
    date.fromisoformat(value)


def _identity_fields(act: str, subdivision: str | None, article: str, language: str) -> None:
    if not _matches(_ATOM, act, limit=96) or (
        subdivision is not None and not _matches(_ATOM, subdivision, limit=96)
    ):
        raise ValueError("invalid discovery identity")
    if not _matches(_ARTICLE, article, limit=64):
        raise ValueError("invalid article identifier")
    if language not in ("fr", "nl"):
        raise ValueError("unsupported discovery language")


def _eli_matches(value: str, numac: str, language: str) -> bool:
    if type(value) is not str or len(value) > 256 or not value.isascii():
        return False
    if any(ord(char) < 33 or ord(char) > 126 for char in value):
        return False
    try:
        split = urlsplit(value)
        if split.scheme != "https" or split.netloc not in _ELI_HOSTS or split.query or split.fragment:
            return False
        match = _ELI_PATH.fullmatch(split.path)
        if not match:
            return False
        prefix, year, month, day, identifier = match.groups()
        _date(f"{year}-{month}-{day}")
        return (
            identifier == numac
            and prefix == ("loi" if language == "fr" else "wet")
            and value == f"https://{split.netloc}{split.path}"
        )
    except ValueError:
        return False


@dataclass(frozen=True, slots=True)
class DiscoveryRecord:
    """A public article identity in a mirror, with no verified text or edition."""

    source: str
    commit: str
    blob_sha256: str
    act: str
    subdivision: str | None
    article: str
    language: str
    numac: str
    eli: str
    snapshot_date: str
    last_amended: str | None = None

    @property
    def synthetic(self) -> bool:
        return self.source == SYNTHETIC_SOURCE

    def __post_init__(self) -> None:
        _identity_fields(self.act, self.subdivision, self.article, self.language)
        if self.act not in _SUBDIVISIONS or self.subdivision not in _SUBDIVISIONS[self.act]:
            raise ValueError("discovery record outside indexed scope")
        if self.act == CIVIL_ACT:
            assert self.subdivision is not None
            if not self.article.startswith(self.subdivision.removeprefix("book-") + "."):
                raise ValueError("article does not belong to identified civil book")
        if not _matches(_COMMIT, self.commit, limit=40) or not _matches(_DIGEST, self.blob_sha256, limit=64):
            raise ValueError("invalid mirror provenance")
        _date(self.snapshot_date)
        if self.last_amended is not None:
            _date(self.last_amended)
        if self.synthetic:
            if self.commit != SYNTHETIC_COMMIT:
                raise ValueError("invalid synthetic provenance")
        elif (
            self.source != LAWCODEX_SOURCE
            or self.commit != LAWCODEX_COMMIT
            or self.snapshot_date != LAWCODEX_SNAPSHOT_DATE
        ):
            raise ValueError("record is not from the pinned candidate source")
        if not _matches(_NUMAC, self.numac, limit=10) or not _eli_matches(self.eli, self.numac, self.language):
            raise ValueError("invalid ELI identity or language")


@dataclass(frozen=True, slots=True)
class DiscoveryQuery:
    act: str
    subdivision: str | None
    article: str
    language: str
    requested_date: str | None = None

    def __post_init__(self) -> None:
        _identity_fields(self.act, self.subdivision, self.article, self.language)
        if self.requested_date is not None:
            _date(self.requested_date)


DiscoveryStatus = Literal["CANDIDATE", "AMBIGUOUS", "NOT_FOUND"]
DiscoveryReason = Literal[
    "unsupported_act",
    "unsupported_subdivision",
    "ambiguous_act",
    "ambiguous_identity",
    "article_not_indexed",
    "language_not_indexed",
    "index_unavailable",
]


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    status: DiscoveryStatus
    reason: DiscoveryReason | None = None
    candidates: tuple[DiscoveryRecord, ...] = ()
    edition: Literal["NOT_ESTABLISHED"] = "NOT_ESTABLISHED"
    verified: Literal[False] = False

    def __post_init__(self) -> None:
        if self.edition != "NOT_ESTABLISHED" or self.verified is not False:
            raise ValueError("discovery cannot establish an edition")
        if self.status == "CANDIDATE":
            if len(self.candidates) != 1 or self.reason is not None:
                raise ValueError("a candidate must carry exactly one unambiguous record")
        elif self.status not in ("AMBIGUOUS", "NOT_FOUND") or self.reason is None or self.candidates:
            raise ValueError("discovery abstention must have a reason and no promoted candidate")


_RECORD_COLUMNS = (
    "source, commit_sha, blob_sha256, act, subdivision, article, language, "
    "numac, eli, snapshot_date, last_amended"
)
_META_SQL = """CREATE TABLE discovery_meta (
    synthetic INTEGER NOT NULL CHECK (synthetic IN (0, 1)),
    row_count INTEGER NOT NULL CHECK (row_count >= 0)
) STRICT"""
_RECORD_SQL = """CREATE TABLE discovery_records (
    source TEXT NOT NULL, commit_sha TEXT NOT NULL, blob_sha256 TEXT NOT NULL,
    act TEXT NOT NULL, subdivision TEXT NOT NULL, article TEXT NOT NULL,
    language TEXT NOT NULL, numac TEXT NOT NULL, eli TEXT NOT NULL,
    snapshot_date TEXT NOT NULL, last_amended TEXT NOT NULL,
    PRIMARY KEY (source, commit_sha, blob_sha256, act, subdivision, article, language,
                 numac, eli, snapshot_date, last_amended)
) STRICT, WITHOUT ROWID"""
_LOOKUP_SQL = """CREATE INDEX discovery_lookup
    ON discovery_records (act, article, language, subdivision)"""
_SCHEMA = {
    ("table", "discovery_meta", _META_SQL),
    ("table", "discovery_records", _RECORD_SQL),
    ("index", "discovery_lookup", _LOOKUP_SQL),
}


def _row(record: DiscoveryRecord) -> tuple[str, ...]:
    return (
        record.source, record.commit, record.blob_sha256, record.act, record.subdivision or "",
        record.article, record.language, record.numac, record.eli, record.snapshot_date,
        record.last_amended or "",
    )


def build_index(path: Path, records: Iterable[DiscoveryRecord], *, synthetic: bool = False) -> None:
    """Build a bounded immutable artifact; never overwrite an installed version.

    The caller must enforce source permissions before reading any mirror. This
    writer cannot grant permission or mark data approved. Synthetic records are
    accepted only in an explicitly synthetic artifact and cannot mix with real
    mirror metadata. Publish with a same-directory atomic, non-replacing link.
    """
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError("discovery index already exists")
    rows: set[tuple[str, ...]] = set()
    for count, record in enumerate(records, 1):
        if count > MAX_INDEX_ROWS:
            raise ValueError("discovery row budget exceeded")
        if not isinstance(record, DiscoveryRecord) or record.synthetic != synthetic:
            raise ValueError("discovery artifact provenance mismatch")
        rows.add(_row(record))
    fd, temp_name = tempfile.mkstemp(prefix=".discovery-", suffix=".sqlite", dir=path.parent)
    os.close(fd)
    temporary = Path(temp_name)
    try:
        with closing(sqlite3.connect(temporary)) as db, db:
            db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
            db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            db.execute("PRAGMA journal_mode = DELETE")
            db.execute(_META_SQL)
            db.execute(_RECORD_SQL)
            db.execute(_LOOKUP_SQL)
            db.execute("INSERT INTO discovery_meta VALUES (?, ?)", (int(synthetic), len(rows)))
            db.executemany("INSERT INTO discovery_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", sorted(rows))
        if temporary.stat().st_size > MAX_INDEX_BYTES:
            raise ValueError("discovery artifact size exceeded")
        # Publish one complete file without replacing an earlier version. Remove
        # the temporary link before making the inode read-only (Windows cannot
        # unlink a read-only file). Readers reject writable artifacts meanwhile.
        # The operator-owned directory excludes untrusted concurrent writers.
        os.link(temporary, path)
        temporary.unlink()
        path.chmod(0o444)
    finally:
        temporary.unlink(missing_ok=True)


class DiscoveryIndex:
    """An explicitly selected local index. No network, writes, or query logging.

    Use only an operator-installed read-only artifact in a protected directory.
    A non-synthetic artifact requires an independently supplied SHA-256 pin.
    SQLite immutable mode assumes no other process can replace or modify the
    selected file during lookup. Never accept paths/pins from a dossier/user
    request, nor load an arbitrary writable upload as an index.
    """

    def __init__(
        self, path: Path, *, allow_synthetic: bool = False, expected_sha256: str | None = None,
    ) -> None:
        self._path = Path(path)
        self._allow_synthetic = allow_synthetic
        if expected_sha256 is not None and not _matches(_DIGEST, expected_sha256, limit=64):
            raise ValueError("invalid discovery artifact digest")
        self._expected_sha256 = expected_sha256

    def _checked_file(self) -> Path:
        path = self._path
        if path.is_symlink() or not path.is_file():
            raise ValueError("invalid discovery artifact")
        info = path.stat()
        if info.st_mode & 0o222 or not 0 < info.st_size <= MAX_INDEX_BYTES:
            raise ValueError("invalid discovery artifact")
        resolved = path.resolve(strict=True)
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = resolved.with_name(resolved.name + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                raise ValueError("discovery artifact has mutable sidecars")
        if self._expected_sha256 is not None:
            with resolved.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != self._expected_sha256:
                    raise ValueError("discovery artifact digest mismatch")
        return resolved

    def _check_schema(self, db: sqlite3.Connection) -> bool:
        if db.execute("PRAGMA application_id").fetchone() != (_APPLICATION_ID,) or db.execute(
            "PRAGMA user_version"
        ).fetchone() != (_SCHEMA_VERSION,):
            raise ValueError("unrecognized discovery artifact")
        schema = set(db.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
        if schema != _SCHEMA:
            raise ValueError("invalid discovery artifact schema")
        meta = db.execute("SELECT synthetic, row_count FROM discovery_meta LIMIT 2").fetchall()
        if len(meta) != 1 or meta[0][0] not in (0, 1) or not 0 <= meta[0][1] <= MAX_INDEX_ROWS:
            raise ValueError("invalid discovery artifact metadata")
        synthetic = bool(meta[0][0])
        if synthetic and not self._allow_synthetic:
            raise ValueError("synthetic discovery artifact not enabled")
        if not synthetic and self._expected_sha256 is None:
            raise ValueError("discovery artifact digest pin required")
        return synthetic

    def resolve(self, query: DiscoveryQuery) -> DiscoveryResult:
        """Resolve identity, not requested-date applicability. Never query a model."""
        if query.act == AMBIGUOUS_CIVIL_ACT:
            return DiscoveryResult("AMBIGUOUS", "ambiguous_act")
        scope = _SUBDIVISIONS.get(query.act)
        if scope is None:
            return DiscoveryResult("NOT_FOUND", "unsupported_act")
        if query.subdivision is not None and query.subdivision not in scope:
            return DiscoveryResult("NOT_FOUND", "unsupported_subdivision")
        where = "act = ? AND article = ?"
        params = [query.act, query.article]
        if query.subdivision is not None:
            where += " AND subdivision = ?"
            params.append(query.subdivision)
        try:
            path = self._checked_file()
            # URI quoted by Path.as_uri(), immutable=1 prevents SQLite writes or
            # journal creation; query_only is defense in depth. No draft string
            # enters SQL, and all lookup metadata uses bound parameters.
            uri = path.as_uri() + "?mode=ro&immutable=1"
            with closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as db:
                db.execute("PRAGMA trusted_schema = OFF")
                db.execute("PRAGMA query_only = ON")
                synthetic = self._check_schema(db)
                rows = db.execute(
                    "SELECT " + _RECORD_COLUMNS + " FROM discovery_records WHERE " + where
                    + " AND language = ? LIMIT 2", (*params, query.language),
                ).fetchall()
                if len(rows) == 2:
                    return DiscoveryResult("AMBIGUOUS", "ambiguous_identity")
                if not rows:
                    opposite = db.execute(
                        "SELECT 1 FROM discovery_records WHERE " + where + " LIMIT 1", params,
                    ).fetchone()
                    return DiscoveryResult("NOT_FOUND", "language_not_indexed" if opposite else "article_not_indexed")
                raw = rows[0]
                record = DiscoveryRecord(
                    raw[0], raw[1], raw[2], raw[3], raw[4] or None, raw[5],
                    raw[6], raw[7], raw[8], raw[9], raw[10] or None,
                )
                if record.synthetic != synthetic:
                    raise ValueError("discovery artifact provenance mismatch")
                return DiscoveryResult("CANDIDATE", candidates=(record,))
        except (OSError, sqlite3.Error, ValueError, TypeError):
            return DiscoveryResult("NOT_FOUND", "index_unavailable")
