"""Read-only Lexifina single-instrument metadata inventory for internal research.

Different from the dated article history: these records may describe only a
publication, a current-only mirror or an upstream copy. Nothing here resolves
an applicable edition, supplies article wording, or approves an acquisition.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import tempfile
import threading
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from dataclasses import astuple, dataclass
from pathlib import Path
from typing import IO
from urllib.parse import parse_qs, urlsplit

from infrastructure.legal_sources.discovery_lexifina import (
    LEXIFINA_PIN,
    SHA,
    HistoryImportError,
    _day,
    _Git,
    _oid,
    _unique_pairs,
)

_MAX_RECORD_BYTES = 256 * 1024
_MAX_TREE_ROWS = 1_000_000
_NUMAC = re.compile(r"[0-9]{4}[0-9A-Z][0-9]{5}\Z")
_NATIVE = re.compile(r"[A-Za-z0-9._/-]{1,160}\Z")
_PATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,499}/record\.json\Z")
_ACT = re.compile(r"NUMAC\s+([0-9]{4}[0-9A-Z][0-9]{5})(?![0-9A-Z])")
_EJUSTICE = frozenset({"ejustice.just.fgov.be", "www.ejustice.just.fgov.be"})
_HOSTS = _EJUSTICE | frozenset({"etaamb.openjustice.be", "codex.vlaanderen.be", "wallex.wallonie.be"})
_SCHEMA = """
CREATE TABLE inventory_metadata (
    source TEXT NOT NULL, pinned_commit TEXT NOT NULL, synthetic INTEGER NOT NULL,
    research_only INTEGER NOT NULL CHECK (research_only=1),
    edition TEXT NOT NULL CHECK (edition='NOT_ESTABLISHED')
) STRICT;
CREATE TABLE instruments (
    path TEXT PRIMARY KEY, source_native_id TEXT, declared_numac TEXT,
    title TEXT, mirror_language TEXT, language_basis TEXT,
    made TEXT, published TEXT, reported_in_force TEXT, reported_in_force_basis TEXT, text_as_of TEXT, mirror_kind TEXT,
    history_label TEXT, upstream_copy TEXT NOT NULL, declared_source_url TEXT,
    git_blob_sha TEXT NOT NULL, raw_sha256 TEXT NOT NULL, issues TEXT NOT NULL
) STRICT, WITHOUT ROWID;
CREATE INDEX instrument_numac_idx ON instruments(declared_numac);
CREATE INDEX instrument_native_id_idx ON instruments(source_native_id);
CREATE TABLE inventory_counts (name TEXT PRIMARY KEY, total INTEGER NOT NULL) STRICT;
"""


def _text(value: object, max_len: int) -> str | None:
    if isinstance(value, str) and 0 < len(value) <= max_len and value.strip() and not any(
        ord(char) < 32 or ord(char) == 127 for char in value
    ):
        return value
    return None


def _numac(value: object) -> str | None:
    return value if isinstance(value, str) and _NUMAC.fullmatch(value) else None


@dataclass(frozen=True)
class Instrument:
    path: str
    source_native_id: str | None
    declared_numac: str | None
    title: str | None
    mirror_language: str | None
    language_basis: str | None
    made: str | None
    published: str | None
    reported_in_force: str | None
    reported_in_force_basis: str | None
    text_as_of: str | None
    mirror_kind: str | None
    history_label: str | None
    upstream_copy: str
    declared_source_url: str | None
    git_blob_sha: str
    raw_sha256: str
    issues: str


def parse_instrument(path: str, oid: str, raw: bytes) -> Instrument:
    """Parse only whitelisted metadata from an exact pinned record.json.

    NUMAC is accepted only from explicit record metadata, never from a
    numeric directory, identifier appearance, title, or guessed URL.
    """
    if (
        not _PATH.fullmatch(path) or ".." in path.split("/") or path.startswith("caselaw/")
        or not SHA.fullmatch(oid) or len(raw) > _MAX_RECORD_BYTES or _oid(b"blob", raw) != oid
    ):
        raise HistoryImportError("invalid_instrument_blob")
    try:
        value = json.loads(raw, object_pairs_hook=_unique_pairs)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HistoryImportError("invalid_instrument_json") from exc
    if not isinstance(value, dict):
        raise HistoryImportError("invalid_instrument_json")
    issues: set[str] = set()
    native = _text(value.get("id"), 160)
    if native is None or not _NATIVE.fullmatch(native):
        native = None
        issues.add("source_id_missing_or_invalid")
    declared: set[str] = set()
    explicit = _text(value.get("act"), 1000)
    if explicit:
        declared.update(_ACT.findall(explicit))
    explicit_numac = _numac(value.get("numac"))
    if explicit_numac:
        declared.add(explicit_numac)
    metadata = value.get("source_metadata")
    if isinstance(metadata, dict):
        for key in ("NUMAC", "Numéro", "Nummer", "numac"):
            if candidate := _numac(metadata.get(key)):
                declared.add(candidate)
    # An otherwise valid path/native ID is only a consistency check. It
    # never supplies the identifier if no NUMAC was declared.
    path_id = _numac(path.split("/")[-2])
    native_numac = _numac(native)
    mismatched = len(declared) > 1 or any(
        candidate is not None and declared and candidate not in declared for candidate in (path_id, native_numac)
    )
    if mismatched:
        numac = None
        issues.add("conflicting_declared_numac")
    elif not declared:
        numac = None
        issues.add("numac_not_declared")
    else:
        numac = next(iter(declared))

    title = _text(value.get("title"), 4096)
    if title is None:
        issues.add("title_missing_or_invalid")
    url = _text(value.get("source_url"), 1024)
    origin = "other_or_unknown_copy"
    url_language: str | None = None
    if url is not None:
        try:
            parts = urlsplit(url)
            if parts.scheme not in {"https", "http"} or parts.netloc not in _HOSTS or parts.fragment:
                url = None
            else:
                if parts.netloc in _EJUSTICE:
                    origin = "justel_or_ejustice_copy"
                elif parts.netloc == "etaamb.openjustice.be":
                    origin = "etaamb_openjustice_copy"
                elif parts.netloc == "codex.vlaanderen.be":
                    origin = "vlaamse_codex_copy"
                elif parts.netloc == "wallex.wallonie.be":
                    origin = "wallex_copy"
                # An explicit language token in the declared URL is a
                # metadata hint, not a check of the actual body's language.
                match = re.match(r"^/(fr|nl|de)/", parts.path)
                if match:
                    url_language = match[1]
                requested = parse_qs(parts.query, max_num_fields=20).get("language", [])
                if len(requested) == 1 and requested[0] in {"fr", "nl", "de"}:
                    if url_language is not None and url_language != requested[0]:
                        issues.add("conflicting_language_metadata")
                    else:
                        url_language = requested[0]
                # Check explicit ELI or etaamb ID against declared identity.
                uri_ids = set(re.findall(r"(?<![0-9A-Z])([0-9]{4}[0-9A-Z][0-9]{5})(?![0-9A-Z])",
                                         parts.path))
                if numac and uri_ids and numac not in uri_ids:
                    issues.add("conflicting_source_url_numac")
                    numac = None
        except ValueError:
            url = None
    if url is None:
        issues.add("source_url_missing_or_unrecognized")
    raw_languages = [value.get("language")]
    if isinstance(metadata, dict):
        raw_languages.extend(metadata.get(k) for k in ("language", "Language", "Langue", "Taal"))
    declared_languages = {
        val.lower() for val in raw_languages
        if isinstance(val, str) and val.lower() in {"fr", "nl", "de"}
    }
    if len(declared_languages) > 1:
        issues.add("conflicting_language_metadata")
    explicit_language = next(iter(declared_languages)) if len(declared_languages) == 1 else None
    if "conflicting_language_metadata" in issues or (
        explicit_language and url_language and explicit_language != url_language
    ):
        language, basis = None, None
        issues.add("conflicting_language_metadata")
    elif explicit_language:
        language, basis = explicit_language, "record_language"
    elif url_language:
        language, basis = url_language, "declared_url_language_token"
    else:
        language, basis = None, None
        issues.add("language_not_declared")

    def day(key: str) -> str | None:
        original = value.get(key)
        clean = _day(original) if isinstance(original, str) else None
        if original is not None and clean is None:
            issues.add(f"invalid_{key}")
        return clean

    return Instrument(
        path, native, numac, title, language, basis, day("made"), day("published"), day("in_force"),
        _text(value.get("in_force_basis"), 512), day("text_as_of"), _text(value.get("kind"), 80), _text(value.get("history"), 80),
        origin, url, oid, hashlib.sha256(raw).hexdigest(), json.dumps(sorted(issues), separators=(",", ":")),
    )


def _tree(git: _Git, pin: str) -> Iterator[tuple[str, str, str]]:
    # Stream the entire pinned tree; never materialize hundreds of thousands
    # of paths or fetch the text.md objects.
    proc = subprocess.Popen(
        [*git.base, "ls-tree", "-r", "-z", pin], env=git.env,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    assert proc.stdout is not None
    timer = threading.Timer(180, proc.kill)
    timer.daemon = True
    timer.start()
    buffer = bytearray()
    count = 0
    try:
        while chunk := proc.stdout.read(65536):
            buffer.extend(chunk)
            rows = buffer.split(b"\0")
            buffer = bytearray(rows.pop())
            if len(buffer) > 2048:
                raise HistoryImportError("instrument_tree_path_limit")
            for row in rows:
                count += 1
                if count > _MAX_TREE_ROWS:
                    raise HistoryImportError("instrument_tree_limit")
                if not row.endswith((b"/record.json", b"/text.md")):
                    continue
                head, path_bytes = row.split(b"\t", 1)
                mode, kind, oid = head.decode("ascii").split()
                path = path_bytes.decode("utf-8", errors="strict")
                if kind != "blob" or mode != "100644" or not SHA.fullmatch(oid):
                    raise HistoryImportError("invalid_instrument_tree_object")
                yield path, oid, "record" if path.endswith("/record.json") else "text"
        if buffer or proc.wait(timeout=10) != 0:
            raise HistoryImportError("instrument_tree_read_failed")
    finally:
        timer.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        proc.stdout.close()


class _Records:
    def __init__(self, git: _Git) -> None:
        self.process: subprocess.Popen[bytes] = subprocess.Popen(
            [*git.base, "cat-file", "--batch"], env=git.env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        assert self.process.stdin is not None and self.process.stdout is not None
        self.inp: IO[bytes] = self.process.stdin
        self.out: IO[bytes] = self.process.stdout
        self.timer = threading.Timer(600, self.process.kill)
        self.timer.daemon = True
        self.timer.start()

    def read(self, oid: str) -> bytes:
        self.inp.write(oid.encode("ascii") + b"\n")
        self.inp.flush()
        head = self.out.readline(256).split()
        if len(head) != 3 or head[:2] != [oid.encode(), b"blob"] or not head[2].isdigit():
            raise HistoryImportError("instrument_record_read_failed")
        size = int(head[2])
        # Do not silently skip a truncated stream. Abort before publishing an
        # incomplete index if a pinned record exceeds the research bound.
        if size > _MAX_RECORD_BYTES:
            raise HistoryImportError("instrument_record_limit")
        raw = self.out.read(size)
        if len(raw) != size or self.out.read(1) != b"\n" or _oid(b"blob", raw) != oid:
            raise HistoryImportError("instrument_record_read_failed")
        return raw

    def close(self) -> None:
        self.timer.cancel()
        self.inp.close()
        self.out.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=10)


def import_instruments(
    repository: Path, output: Path, *, pin: str = LEXIFINA_PIN, synthetic: bool = False,
) -> dict[str, object]:
    """Write a new local metadata-only SQLite research inventory (never a live DB)."""
    if not SHA.fullmatch(pin) or (synthetic and pin == LEXIFINA_PIN) or (not synthetic and pin != LEXIFINA_PIN):
        raise HistoryImportError("unexpected_source_pin")
    git = _Git(repository)
    git.validate(pin)
    # Build under a private owner-only directory, then atomically publish a
    # sealed new file. An interrupted or failed import never exposes a partial
    # index and never overwrites a pre-existing artifact.
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    directory = output.parent
    if not directory.is_dir() or directory.is_symlink() or (
        os.name == "posix" and stat.S_IMODE(directory.stat().st_mode) & 0o077
    ):
        raise HistoryImportError("private_instrument_output_directory_required")
    fd, temp_name = tempfile.mkstemp(prefix=".lexifina-instruments-", suffix=".sqlite", dir=directory)
    os.close(fd)
    temporary = Path(temp_name)
    counts: Counter[str] = Counter()
    categories: Counter[str] = Counter()
    origins: Counter[str] = Counter()
    languages: Counter[str] = Counter()
    issues: Counter[str] = Counter()
    connection: sqlite3.Connection | None = None
    records: _Records | None = None
    try:
        connection = sqlite3.connect(temporary)
        records = _Records(git)
        connection.executescript(_SCHEMA)
        connection.execute("INSERT INTO inventory_metadata VALUES (?, ?, ?, 1, 'NOT_ESTABLISHED')",
                           ("synthetic:test" if synthetic else "lexifina/belgium-law", pin, int(synthetic)))
        for path, oid, kind in _tree(git, pin):
            if kind == "text":
                counts["text_paths_seen_unread"] += 1
                continue
            counts["record_paths_seen"] += 1
            if path.startswith("caselaw/"):
                counts["case_law_records_excluded_unread"] += 1
                continue
            raw = records.read(oid)
            try:
                item = parse_instrument(path, oid, raw)
            except HistoryImportError as exc:
                counts["invalid_records_excluded"] += 1
                issues["excluded_" + str(exc)] += 1
                continue
            connection.execute("INSERT INTO instruments VALUES (" + ",".join("?" * 18) + ")", astuple(item))
            counts["instrument_records"] += 1
            categories[path.split("/")[0]] += 1
            origins[item.upstream_copy] += 1
            languages[item.mirror_language or "unknown"] += 1
            issues.update(json.loads(item.issues))
            if item.declared_numac:
                counts["records_with_declared_numac"] += 1
            if item.title:
                counts["records_with_title"] += 1
            if item.published:
                counts["records_with_published_date"] += 1
            if item.made:
                counts["records_with_made_date"] += 1
            if item.reported_in_force:
                counts["records_with_reported_in_force_date"] += 1
            if item.reported_in_force_basis:
                counts["records_with_reported_in_force_basis"] += 1
                if item.reported_in_force_basis.casefold().startswith("date de publication"):
                    counts["records_with_publication_fallback_basis"] += 1
        if counts["record_paths_seen"] != (
            counts["instrument_records"] + counts["case_law_records_excluded_unread"]
            + counts["invalid_records_excluded"]
        ):
            raise HistoryImportError("instrument_path_count_mismatch")
        counts["unique_declared_numac"] = connection.execute(
            "SELECT count(DISTINCT declared_numac) FROM instruments"
        ).fetchone()[0]
        counts["unique_declared_native_id"] = connection.execute(
            "SELECT count(DISTINCT source_native_id) FROM instruments"
        ).fetchone()[0]
        connection.executemany("INSERT INTO inventory_counts VALUES (?, ?)", sorted(counts.items()))
        connection.commit()
        check = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise HistoryImportError("instrument_inventory_integrity_failed")
        summary: dict[str, object] = {
            **counts, "categories": dict(sorted(categories.items())), "upstream_copy": dict(sorted(origins.items())),
            "mirror_language": dict(sorted(languages.items())), "metadata_issue_counts": dict(sorted(issues.items())),
            "integrity_check": "ok",
        }
        records.close()
        records = None
        connection.close()
        connection = None
        if any(Path(str(temporary) + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
            raise HistoryImportError("instrument_inventory_sidecar_present")
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        temporary.chmod(0o400)
        os.link(temporary, output)  # Atomic, and refuses an existing output.
        return summary
    finally:
        if records is not None:
            records.close()
        if connection is not None:
            connection.close()
        temporary.unlink(missing_ok=True)
        for suffix in ("-journal", "-wal", "-shm"):
            Path(str(temporary) + suffix).unlink(missing_ok=True)



def lookup_instrument_metadata(
    index: Path, *, expected_sha256: str, numac: str, language: str | None = None,
) -> dict[str, object]:
    """Exact declared instrument identity from a checksum-pinned local research artifact.

    No fuzzy match, no language substitution, no article check, and no
    edition resolution. Unknown-language records remain visibly unknown.
    """
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256) or index.is_symlink():
        raise HistoryImportError("instrument_inventory_hash_required")
    if not _NUMAC.fullmatch(numac) or language not in (None, "fr", "nl", "de"):
        raise HistoryImportError("invalid_instrument_lookup")
    result: dict[str, object] = {
        "source": "lexifina/belgium-law", "pinned_commit": LEXIFINA_PIN,
        "numac": numac, "requested_language": language, "article": None,
        "edition": "NOT_ESTABLISHED", "research_only": True, "leads": [],
    }
    try:
        initial = index.stat()
        if not 0 < initial.st_size <= 512 * 1024 * 1024:
            raise HistoryImportError("instrument_inventory_size_limit")
        digest = hashlib.sha256()
        with index.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        current = index.stat()
        if digest.hexdigest() != expected_sha256 or (
            current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns
        ) != (initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns):
            raise HistoryImportError("instrument_inventory_hash_mismatch")
        with closing(sqlite3.connect(index.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute(
                "SELECT source,pinned_commit,synthetic,research_only,edition FROM inventory_metadata LIMIT 2"
            ).fetchall() != [("lexifina/belgium-law", LEXIFINA_PIN, 0, 1, "NOT_ESTABLISHED")]:
                raise HistoryImportError("unexpected_instrument_inventory_identity")
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT path, source_native_id, declared_numac, title, mirror_language, language_basis, "
                "made, published, reported_in_force, reported_in_force_basis, text_as_of, mirror_kind, "
                "history_label, upstream_copy, declared_source_url, git_blob_sha, raw_sha256, issues "
                "FROM instruments WHERE declared_numac=? ORDER BY path LIMIT 21", (numac,)
            ).fetchall()
            current = index.stat()
            if (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns) != (
                initial.st_dev, initial.st_ino, initial.st_size, initial.st_mtime_ns
            ):
                raise HistoryImportError("instrument_inventory_hash_mismatch")
    except (OSError, sqlite3.Error) as exc:
        raise HistoryImportError("instrument_inventory_unavailable") from exc
    if not rows:
        result.update(status="NOT_FOUND", reason="declared_numac_not_indexed")
        return result
    if len(rows) == 21:
        result.update(status="AMBIGUOUS", reason="multiple_instrument_records")
        return result
    available = sorted({row["mirror_language"] for row in rows if row["mirror_language"] is not None})
    result["available_declared_languages"] = available
    result["records_with_unknown_language"] = sum(row["mirror_language"] is None for row in rows)
    selected = rows if language is None else [row for row in rows if row["mirror_language"] == language]
    if not selected:
        result.update(
            status="AMBIGUOUS" if result["records_with_unknown_language"] else "NOT_FOUND",
            reason="instrument_language_not_declared" if result["records_with_unknown_language"]
            else "requested_language_not_indexed",
        )
        return result
    if len(selected) != 1:
        result.update(status="AMBIGUOUS", reason="multiple_instrument_records")
        return result
    lead = dict(selected[0])
    lead["issues"] = json.loads(lead["issues"])
    result.update(status="DOCUMENT_LEAD", reason="declared_instrument_metadata_only", leads=[lead])
    return result
