"""Large, local metadata-only discovery catalog. This is not a legal corpus.

Documents are independently identified by mirror path and NUMAC, and article
markers are stored separately. No article text, dossier text, legal edition,
rights decision, or verification result is stored. The importer must check
permissions and source bytes before constructing entries. The resolver can
never select an applicable edition or turn a candidate into a finding.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import tempfile
import threading
import unicodedata
from collections import Counter
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import urlsplit

from application.litigation.legal_discovery import (
    AMBIGUOUS_CIVIL_ACT,
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
    SYNTHETIC_COMMIT,
    SYNTHETIC_SOURCE,
)
from application.litigation.legal_discovery_code_identities import canonical_code_identity

MAX_CATALOG_DOCUMENTS = 50_000
MAX_CATALOG_ARTICLES = 8_000_000
MAX_ARTICLES_PER_DOCUMENT = 25_000
MAX_CATALOG_BYTES = 2 * 1024**3
MAX_TITLE_CHARS = 4096
MAX_ARTICLE_CHARS = 96
_SCHEMA_VERSION = 1
_APPLICATION_ID = 0x43504443  # CPDC
_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)
_NUMAC = re.compile(r"[0-9]{4}[0-9A-Z][0-9]{5}", re.ASCII)
_MIRROR_FILENAME = re.compile(r"([0-9]{4}[0-9A-Za-z][0-9]{5})-[a-z0-9-]+\.md", re.ASCII)
_TOKEN = re.compile(r"[a-z][a-z0-9:-]{0,95}", re.ASCII)
_BE = re.compile(r"be(?:-[a-z0-9]{1,16})*", re.ASCII)
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
_SUFFIX = (
    r"bis|ter|quater|quinquies|sexies|septies|octies|novies|decies|"
    r"undecies|duodecies|terdecies|quaterdecies|quinquiesdecies|"
    r"sexiesdecies|septiesdecies|octiesdecies|noviesdecies|vicies"
)
# Structural forms seen in the bilingual corpus: 8.5, 1:1, I.4/1,
# D.1er, 1.1.0.0.1, 4/1, 1bis/1. Preserve every numeric segment.
_SEGMENT = rf"(?:[0-9]{{1,6}}(?:{_SUFFIX})?|[A-Z]{{1,8}})"
_ARTICLE = re.compile(rf"{_SEGMENT}(?:[.:/-]{_SEGMENT})*", re.ASCII)
_ELI = re.compile(
    r"/eli/([a-z][a-z0-9_-]{0,63})/(\d{4})/(\d{2})/(\d{2})/([0-9]{4}[0-9A-Z][0-9]{5})/justel",
    re.ASCII,
)
_HOSTS = frozenset({"www.ejustice.just.fgov.be", "ejustice.just.fgov.be"})
# Reject explicitly opposite-language ELI forms. The importer also checks the
# document's language against source path and frontmatter; no ELI is invented.
_FR_KINDS = frozenset({"loi", "arrete", "decret", "ordonnance", "constitution", "accord"})
_NL_KINDS = frozenset({"wet", "besluit", "decreet", "ordonnantie", "grondwet", "akkoord"})
_SPLIT_ACTS = frozenset({
    "belgium:code-civil", "belgium:old-code-civil", "belgium:code-judiciaire",
    "belgium:code-instruction-criminelle",
})


def _iso(value: str) -> str:
    if type(value) is not str or not _DAY.fullmatch(value):
        raise ValueError("invalid ISO date")
    return date.fromisoformat(value).isoformat()


def normalize_title(value: str) -> str:
    """Exact title matching after Unicode compatibility/case/space normalization only."""
    if type(value) is not str or not 1 <= len(value) <= MAX_TITLE_CHARS:
        raise ValueError("invalid discovery title")
    if any(unicodedata.category(c).startswith("C") and not c.isspace() for c in value):
        raise ValueError("invalid discovery title")
    normal = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if not normal or len(normal) > MAX_TITLE_CHARS:
        raise ValueError("invalid discovery title")
    return normal


def normalize_article_identifier(value: str) -> str:
    """Canonical known structural label only; never strip substantive components."""
    if type(value) is not str or not 1 <= len(value) <= MAX_ARTICLE_CHARS:
        raise ValueError("invalid article identifier")
    normal = value.strip()
    if not normal.isascii():
        raise ValueError("invalid article identifier")
    normal = normal.removesuffix(".").strip()
    if normal.casefold() in {"unique", "enig"}:
        return "unique"
    normal = re.sub(r"(?<![0-9])1(?:er|ste)(?=$|[.:/-])", "1", normal, flags=re.IGNORECASE)
    normal = re.sub(rf"(?<=[0-9])[ \t]+(?=(?:{_SUFFIX})(?:$|[.:/-]))", "", normal, flags=re.IGNORECASE)
    parts = re.split(r"([.:/-])", normal)
    for i in range(0, len(parts), 2):
        token = parts[i]
        # Case-fold only a known Latin suffix. Prefix/roman identity is uppercase.
        parts[i] = token.lower() if token[0:1].isdigit() else token.upper()
    normal = "".join(parts)
    if not _ARTICLE.fullmatch(normal) or not any(c.isdigit() for c in normal) and not re.fullmatch(
        r"[IVXLCDM]+", normal
    ):
        raise ValueError("invalid article identifier")
    return normal


def _numac(value: str) -> str:
    if type(value) is not str or len(value) != 10 or not value.isascii():
        raise ValueError("invalid NUMAC")
    normal = value.upper()
    if not _NUMAC.fullmatch(normal):
        raise ValueError("invalid NUMAC")
    return normal


def _token(value: str) -> str:
    if type(value) is not str or not _TOKEN.fullmatch(value):
        raise ValueError("invalid catalog identity metadata")
    return value


def _eli_valid(eli: str, numac: str, language: str, signature_date: str) -> bool:
    if type(eli) is not str or len(eli) > 256 or not eli.isascii() or any(
        ord(c) < 33 or ord(c) > 126 for c in eli
    ):
        return False
    try:
        split = urlsplit(eli)
        match = _ELI.fullmatch(split.path)
        if split.scheme != "https" or split.netloc not in _HOSTS or split.query or split.fragment or not match:
            return False
        kind, year, month, day, identifier = match.groups()
        _iso(f"{year}-{month}-{day}")
        return (
            identifier == numac and f"{year}-{month}-{day}" == signature_date
            and kind not in (_NL_KINDS if language == "fr" else _FR_KINDS)
            and eli == f"https://{split.netloc}{split.path}"
        )
    except ValueError:
        return False


@dataclass(frozen=True, slots=True)
class CatalogDocument:
    source: str
    commit: str
    blob_sha256: str
    path: str
    numac: str
    eli: str | None
    language: str
    jurisdiction: str
    document_type: str
    signature_date: str
    title: str
    snapshot_date: str
    published_date: str | None = None
    last_amended: str | None = None
    act: str | None = None
    subdivision: str | None = None
    region: str | None = None
    mirror_status: str = "in_force"

    @property
    def synthetic(self) -> bool:
        return self.source == SYNTHETIC_SOURCE

    def __post_init__(self) -> None:
        if self.language not in ("fr", "nl") or not _BE.fullmatch(self.jurisdiction):
            raise ValueError("invalid Belgian catalog language or jurisdiction")
        if type(self.path) is not str or not 1 <= len(self.path) <= 512 or "\\" in self.path or any(
            unicodedata.category(c).startswith("C") for c in self.path
        ):
            raise ValueError("invalid public mirror path")
        parsed = PurePosixPath(self.path)
        if (
            parsed.is_absolute() or parsed.as_posix() != self.path or ".." in parsed.parts
            or len(parsed.parts) < 2 or parsed.parts[0] != self.language or parsed.suffix != ".md"
        ):
            raise ValueError("invalid public mirror path")
        filename = _MIRROR_FILENAME.fullmatch(parsed.name)
        if not self.synthetic and (not filename or filename[1].upper() != self.numac):
            raise ValueError("mirror pathname does not bind the recorded NUMAC")
        if self.numac != _numac(self.numac) or (self.eli is not None and not _eli_valid(
            self.eli, self.numac, self.language, self.signature_date
        )):
            raise ValueError("invalid catalog NUMAC/ELI binding")
        normalize_title(self.title)
        _token(self.document_type)
        if self.region is not None:
            _token(self.region)
        if self.mirror_status not in ("in_force", "repealed"):
            raise ValueError("invalid mirror status metadata")
        if self.act is not None:
            _token(self.act)
        if self.subdivision is not None:
            _token(self.subdivision)
            if self.act is None:
                raise ValueError("unbound catalog subdivision")
        if not self.synthetic and self.act is not None:
            identity = canonical_code_identity(self.path, self.numac)
            if identity is None or (identity.act, identity.subdivision, identity.language) != (
                self.act, self.subdivision, self.language,
            ):
                raise ValueError("unreviewed canonical act grouping")
        _iso(self.signature_date)
        _iso(self.snapshot_date)
        for day in (self.published_date, self.last_amended):
            if day is not None:
                _iso(day)
        if not _DIGEST.fullmatch(self.blob_sha256):
            raise ValueError("invalid public blob digest")
        if self.synthetic:
            if self.commit != SYNTHETIC_COMMIT:
                raise ValueError("invalid synthetic provenance")
        elif (
            self.source != LAWCODEX_SOURCE or self.commit != LAWCODEX_COMMIT
            or self.snapshot_date != LAWCODEX_SNAPSHOT_DATE
        ):
            raise ValueError("catalog source is not the pinned mirror")


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    document: CatalogDocument
    articles: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.document, CatalogDocument) or type(self.articles) is not tuple:
            raise ValueError("invalid catalog entry")
        if len(self.articles) > MAX_ARTICLES_PER_DOCUMENT:
            raise ValueError("catalog document article budget exceeded")
        if self.document.mirror_status == "repealed" and self.articles:
            raise ValueError("repealed mirror metadata cannot seed structural candidates")
        for identifier in self.articles:
            normalize_article_identifier(identifier)


@dataclass(frozen=True, slots=True)
class CatalogQuery:
    language: str
    article: str
    numac: str | None = None
    title: str | None = None
    jurisdiction: str | None = None
    document_type: str | None = None
    signature_date: str | None = None
    requested_date: str | None = None
    act: str | None = None
    subdivision: str | None = None
    region: str | None = None

    def __post_init__(self) -> None:
        if self.language not in ("fr", "nl"):
            raise ValueError("unsupported catalog language")
        object.__setattr__(self, "article", normalize_article_identifier(self.article))
        if self.numac is not None:
            object.__setattr__(self, "numac", _numac(self.numac))
        if self.title is not None:
            object.__setattr__(self, "title", normalize_title(self.title))
        for value in (self.jurisdiction, self.document_type, self.act, self.subdivision, self.region):
            if value is not None:
                _token(value)
        for day in (self.signature_date, self.requested_date):
            if day is not None:
                _iso(day)
        if self.subdivision is not None and self.act is None:
            raise ValueError("unbound query subdivision")



@dataclass(frozen=True, slots=True)
class DatedTitleQuery(CatalogQuery):
    """Draft-only exact publisher title forms; ordinary CLI queries are unchanged."""
    dated_title_variants: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        CatalogQuery.__post_init__(self)
        if type(self.dated_title_variants) is not tuple or len(self.dated_title_variants) > 8:
            raise ValueError("invalid bounded title alternatives")
        if self.dated_title_variants:
            if self.title is None or self.document_type is None or self.signature_date is None:
                raise ValueError("unbound alternatives for a dated title")
            normalized = tuple(dict.fromkeys(normalize_title(t) for t in self.dated_title_variants))
            object.__setattr__(self, "dated_title_variants", tuple(t for t in normalized if t != self.title))


CatalogStatus = Literal["CANDIDATE", "AMBIGUOUS", "NOT_FOUND"]
CatalogReason = Literal[
    "missing_identity", "unsupported_jurisdiction", "unsupported_act",
    "unsupported_subdivision", "ambiguous_act", "ambiguous_identity",
    "identity_conflict", "document_not_indexed", "article_not_indexed",
    "language_not_indexed", "index_unavailable",
]


@dataclass(frozen=True, slots=True)
class CatalogResult:
    status: CatalogStatus
    reason: CatalogReason | None = None
    candidates: tuple[CatalogDocument, ...] = ()
    article: str | None = None
    edition: Literal["NOT_ESTABLISHED"] = "NOT_ESTABLISHED"
    verified: Literal[False] = False

    def __post_init__(self) -> None:
        if self.edition != "NOT_ESTABLISHED" or self.verified is not False:
            raise ValueError("discovery cannot establish an edition or verification")
        if self.status == "CANDIDATE":
            if len(self.candidates) != 1 or self.reason is not None or self.article is None:
                raise ValueError("catalog candidate must resolve one document and exact article")
        elif self.status not in ("AMBIGUOUS", "NOT_FOUND") or self.reason is None or self.candidates:
            raise ValueError("catalog abstention must have a reason and no candidate")
        if self.article is not None and normalize_article_identifier(self.article) != self.article:
            raise ValueError("invalid canonical result article")


_COLS = (
    "source, commit_sha, blob_sha256, path, numac, eli, language, jurisdiction, document_type, "
    "signature_date, title, snapshot_date, published_date, last_amended, act, subdivision, region, mirror_status"
)
_META = """CREATE TABLE catalog_meta (
    synthetic INTEGER NOT NULL CHECK (synthetic IN (0, 1)),
    document_count INTEGER NOT NULL CHECK (document_count >= 0),
    article_count INTEGER NOT NULL CHECK (article_count >= 0)
) STRICT"""
_DOCS = """CREATE TABLE catalog_documents (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL, commit_sha TEXT NOT NULL, blob_sha256 TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE, numac TEXT NOT NULL, eli TEXT, language TEXT NOT NULL,
    jurisdiction TEXT NOT NULL, document_type TEXT NOT NULL, signature_date TEXT NOT NULL,
    title TEXT NOT NULL, snapshot_date TEXT NOT NULL, published_date TEXT, last_amended TEXT,
    act TEXT, subdivision TEXT, region TEXT, mirror_status TEXT NOT NULL, title_key TEXT NOT NULL
) STRICT"""
_ARTS = """CREATE TABLE catalog_articles (
    document_id INTEGER NOT NULL REFERENCES catalog_documents(id), article TEXT NOT NULL,
    occurrences INTEGER NOT NULL CHECK (occurrences > 0),
    PRIMARY KEY (document_id, article)
) STRICT, WITHOUT ROWID"""
_NUMAC_INDEX = "CREATE INDEX catalog_numac ON catalog_documents(numac, language)"
_TITLE_INDEX = "CREATE INDEX catalog_title ON catalog_documents(title_key, language)"
_ACT_INDEX = "CREATE INDEX catalog_act ON catalog_documents(act, language, subdivision)"
_DATE_INDEX = "CREATE INDEX catalog_date ON catalog_documents(document_type, signature_date, language, region)"
_SCHEMA = {
    ("table", "catalog_meta", _META), ("table", "catalog_documents", _DOCS),
    ("table", "catalog_articles", _ARTS), ("index", "catalog_numac", _NUMAC_INDEX),
    ("index", "catalog_title", _TITLE_INDEX), ("index", "catalog_act", _ACT_INDEX),
    ("index", "catalog_date", _DATE_INDEX),
}


def _row(doc: CatalogDocument) -> tuple[str | None, ...]:
    return (
        doc.source, doc.commit, doc.blob_sha256, doc.path, doc.numac, doc.eli, doc.language,
        doc.jurisdiction, doc.document_type, doc.signature_date, doc.title, doc.snapshot_date,
        doc.published_date, doc.last_amended, doc.act, doc.subdivision, doc.region, doc.mirror_status,
        normalize_title(doc.title),
    )


def build_catalog(path: Path, entries: Iterable[CatalogEntry], *, synthetic: bool = False) -> None:
    """Stream normalized public metadata, publish a complete immutable artifact once.

    Legitimate duplicate identifiers are counted and abstain at lookup; duplicate
    paths are a malformed snapshot. Empty documents are retained. The producer
    must report withheld/unsupported source files separately, not invent rows.
    """
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError("catalog index already exists")
    fd, temp_name = tempfile.mkstemp(prefix=".catalog-", suffix=".sqlite", dir=path.parent)
    os.close(fd)
    temporary = Path(temp_name)
    doc_count = article_count = 0
    try:
        with closing(sqlite3.connect(temporary)) as db, db:
            db.execute(f"PRAGMA application_id = {_APPLICATION_ID}")
            db.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            db.execute("PRAGMA page_size = 4096")
            db.execute(f"PRAGMA max_page_count = {MAX_CATALOG_BYTES // 4096}")
            db.execute("PRAGMA journal_mode = DELETE")
            db.execute("PRAGMA foreign_keys = ON")
            db.execute(_META)
            db.execute(_DOCS)
            db.execute(_ARTS)
            for entry in entries:
                if not isinstance(entry, CatalogEntry) or entry.document.synthetic != synthetic:
                    raise ValueError("catalog artifact provenance mismatch")
                doc_count += 1
                article_count += len(entry.articles)
                if doc_count > MAX_CATALOG_DOCUMENTS or article_count > MAX_CATALOG_ARTICLES:
                    raise ValueError("catalog build budget exceeded")
                db.execute(
                    "INSERT INTO catalog_documents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (doc_count, *_row(entry.document)),
                )
                counts = Counter(normalize_article_identifier(a) for a in entry.articles)
                db.executemany(
                    "INSERT INTO catalog_articles VALUES (?,?,?)",
                    ((doc_count, a, count) for a, count in sorted(counts.items())),
                )
            db.execute(_NUMAC_INDEX)
            db.execute(_TITLE_INDEX)
            db.execute(_ACT_INDEX)
            db.execute(_DATE_INDEX)
            db.execute("INSERT INTO catalog_meta VALUES (?,?,?)", (int(synthetic), doc_count, article_count))
        if temporary.stat().st_size > MAX_CATALOG_BYTES:
            raise ValueError("catalog index size exceeded")
        os.link(temporary, path)
        temporary.unlink()
        path.chmod(0o444)
    finally:
        temporary.unlink(missing_ok=True)


def _fingerprint(path: Path) -> tuple[int, int, int, int, int]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("invalid catalog file")
    info = path.stat()
    if info.st_mode & 0o222 or not 0 < info.st_size <= MAX_CATALOG_BYTES:
        raise ValueError("invalid catalog file")
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError("mutable catalog sidecar")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class CatalogIndex:
    """Trusted operator-installed immutable catalog, read-only local queries.

    The caller pins a SHA-256 out-of-band. Validate it once per instance, then
    fence all SQLite opens and reads by unchanged file identity/size/timestamps.
    SQLite immutable mode assumes the operator-owned directory excludes any
    untrusted writer. File changes are denied, never transparently reloaded;
    install a new version/path and an explicitly new pinned resolver instead.
    No user/dossier path or digest is accepted by the HTTP surface.
    """

    def __init__(
        self, path: Path, *, expected_sha256: str | None = None, allow_synthetic: bool = False,
    ) -> None:
        self._path = Path(path)
        if expected_sha256 is not None and not _DIGEST.fullmatch(expected_sha256):
            raise ValueError("invalid catalog digest pin")
        self._expected_sha256 = expected_sha256
        self._allow_synthetic = allow_synthetic
        self._fingerprint: tuple[int, int, int, int, int] | None = None
        self._lock = threading.Lock()

    def _checked_file(self) -> tuple[Path, tuple[int, int, int, int, int]]:
        path = self._path.resolve(strict=True)
        if self._path.is_symlink():
            raise ValueError("untrusted catalog path")
        with self._lock:
            before = _fingerprint(path)
            if self._fingerprint is not None:
                if self._fingerprint != before:
                    raise ValueError("catalog changed; new pinned instance required")
                return path, before
            if self._expected_sha256 is not None:
                with path.open("rb") as stream:
                    info = os.fstat(stream.fileno())
                    if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != before:
                        raise ValueError("catalog changed while opening")
                    if hashlib.file_digest(stream, "sha256").hexdigest() != self._expected_sha256:
                        raise ValueError("catalog digest mismatch")
            if _fingerprint(path) != before:
                raise ValueError("catalog changed while checking")
            self._fingerprint = before
            return path, before

    def _check_schema(self, db: sqlite3.Connection) -> bool:
        if (
            db.execute("PRAGMA application_id").fetchone() != (_APPLICATION_ID,)
            or db.execute("PRAGMA user_version").fetchone() != (_SCHEMA_VERSION,)
        ):
            raise ValueError("unrecognized catalog artifact")
        schema = set(db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"))
        if schema != _SCHEMA:
            raise ValueError("invalid catalog schema")
        rows = db.execute("SELECT synthetic,document_count,article_count FROM catalog_meta LIMIT 2").fetchall()
        if (
            len(rows) != 1 or rows[0][0] not in (0, 1)
            or not 0 <= rows[0][1] <= MAX_CATALOG_DOCUMENTS
            or not 0 <= rows[0][2] <= MAX_CATALOG_ARTICLES
        ):
            raise ValueError("invalid catalog metadata")
        synthetic = bool(rows[0][0])
        if synthetic and not self._allow_synthetic or not synthetic and self._expected_sha256 is None:
            raise ValueError("catalog provenance mode not authorized")
        return synthetic

    def _resolve(self, db: sqlite3.Connection, query: CatalogQuery, synthetic: bool) -> CatalogResult:
        def abstain(reason: CatalogReason, *, ambiguous: bool = False) -> CatalogResult:
            return CatalogResult("AMBIGUOUS" if ambiguous else "NOT_FOUND", reason, article=query.article)

        terms = [
            (column, value) for column, value in (
                ("numac", query.numac), ("title_key", query.title), ("jurisdiction", query.jurisdiction),
                ("document_type", query.document_type), ("signature_date", query.signature_date),
                ("act", query.act), ("subdivision", query.subdivision), ("region", query.region),
            ) if value is not None
        ]
        # Select *all* exact title variants together, before looking at
        # articles. Choosing the first spelling, or the document containing
        # the requested article, would hide a competing instrument.
        alternatives = query.dated_title_variants if isinstance(query, DatedTitleQuery) else ()
        selectors = [
            (column, (value, *alternatives) if column == "title_key" else (value,))
            for column, value in terms
        ]
        where = " AND ".join(f"{column} IN ({','.join('?' for _ in values)})"
                             for column, values in selectors)
        params = tuple(v for _, values in selectors for v in values)
        documents = db.execute(
            "SELECT id,numac FROM catalog_documents WHERE " + where + " AND language=? LIMIT 2",
            (*params, query.language),
        ).fetchall()
        if not documents:
            if db.execute("SELECT 1 FROM catalog_documents WHERE " + where + " LIMIT 1", params).fetchone():
                return abstain("language_not_indexed")
            # An independently matched explicit identity contradicted by
            # another selector is an identity conflict, not a nonexistent law.
            if len(terms) > 1:
                for column, values in selectors:
                    placeholders = ",".join("?" for _ in values)
                    if column in {"numac", "title_key", "act"} and db.execute(
                        f"SELECT 1 FROM catalog_documents WHERE {column} IN ({placeholders}) AND language=? LIMIT 1",
                        (*values, query.language),
                    ).fetchone():
                        return abstain("identity_conflict")
            return abstain("document_not_indexed")
        def duplicate_identity(identifier: int, numac: str) -> bool:
            return db.execute(
                "SELECT 1 FROM catalog_documents WHERE numac=? AND language=? AND id<>? LIMIT 1",
                (numac, query.language, identifier),
            ).fetchone() is not None

        # A different source path with the same NUMAC and language is a mirror
        # identity conflict even if its category/region metadata differs. Do not
        # choose one competing representation from inconsistent classification.
        if len(documents) == 1 and duplicate_identity(documents[0][0], documents[0][1]):
            return abstain("ambiguous_identity", ambiguous=True)
        # A title or NUMAC must identify its document independently of article
        # availability. Only the exact curated act grouping can span parts.
        if len(documents) > 1 and (
            query.numac is not None or query.title is not None
            or query.document_type is not None and query.signature_date is not None
            or query.act not in _SPLIT_ACTS
        ):
            return abstain("ambiguous_identity", ambiguous=True)
        matched = db.execute(
            "SELECT d.id,d.numac,a.occurrences FROM catalog_documents d JOIN catalog_articles a "
            "ON a.document_id=d.id WHERE " + where + " AND d.language=? AND a.article=? LIMIT 2",
            (*params, query.language, query.article),
        ).fetchall()
        if not matched:
            return abstain("article_not_indexed")
        if len(matched) > 1 or matched[0][2] != 1 or duplicate_identity(matched[0][0], matched[0][1]):
            return abstain("ambiguous_identity", ambiguous=True)
        row = db.execute(
            "SELECT " + _COLS + " FROM catalog_documents WHERE id=?", (matched[0][0],),
        ).fetchone()
        if row is None:
            raise ValueError("catalog document missing")
        doc = CatalogDocument(*row)
        if doc.synthetic != synthetic:
            raise ValueError("catalog provenance mismatch")
        return CatalogResult("CANDIDATE", candidates=(doc,), article=query.article)

    def research_pin_current(self, expected: str) -> bool:
        """Same installation that produced the abstention; not an edition check."""
        if self._expected_sha256 is None or expected != self._expected_sha256:
            return False
        try:
            self._checked_file()
            return True
        except (OSError, ValueError):
            return False

    def research_document(self, numac: str, language: str, expected: str) -> CatalogDocument | None:
        """Exact identity witness for a textless handoff, never an article candidate.

        No first-result wins: a competing representation is a veto even within
        a split act. Do not select by article, title, source order or label.
        """
        if language not in ("fr", "nl") or not self.research_pin_current(expected):
            return None
        try:
            if _numac(numac) != numac:
                return None
            path, before = self._checked_file()
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=1.0)) as db:
                db.execute("PRAGMA trusted_schema = OFF")
                db.execute("PRAGMA query_only = ON")
                if _fingerprint(path) != before:
                    return None
                synthetic = self._check_schema(db)
                rows = db.execute("SELECT " + _COLS + " FROM catalog_documents "
                                  "WHERE numac=? AND language=? LIMIT 2", (numac, language)).fetchall()
                if len(rows) != 1 or _fingerprint(path) != before:
                    return None
                doc = CatalogDocument(*rows[0])
                return doc if doc.synthetic == synthetic else None
        except (OSError, sqlite3.Error, TypeError, ValueError):
            return None

    def resolve(self, query: CatalogQuery) -> CatalogResult:
        if query.act in {AMBIGUOUS_CIVIL_ACT, "belgium:code-penal-unspecified"}:
            return CatalogResult("AMBIGUOUS", "ambiguous_act", article=query.article)
        if query.jurisdiction is not None and not _BE.fullmatch(query.jurisdiction):
            return CatalogResult("NOT_FOUND", "unsupported_jurisdiction", article=query.article)
        if (
            query.numac is None and query.title is None and query.act is None
            and not (query.document_type is not None and query.signature_date is not None)
        ):
            return CatalogResult("NOT_FOUND", "missing_identity", article=query.article)
        try:
            path, before = self._checked_file()
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=1.0)) as db:
                db.execute("PRAGMA trusted_schema = OFF")
                db.execute("PRAGMA query_only = ON")
                if _fingerprint(path) != before:
                    raise ValueError("catalog changed while opening")
                synthetic = self._check_schema(db)
                result = self._resolve(db, query, synthetic)
                if _fingerprint(path) != before:
                    raise ValueError("catalog changed during lookup")
                return result
        except (OSError, sqlite3.Error, TypeError, ValueError):
            return CatalogResult("NOT_FOUND", "index_unavailable", article=query.article)
