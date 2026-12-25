"""Parse pinned LawCodex Markdown into discovery identities, never law text.

The importer is pure: it receives local bytes, does not acquire anything,
and cannot write a corpus, a rights grant, a review or a release. The CLI
binds those bytes to the explicitly authorized upstream Git tree.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from datetime import date

from application.litigation.legal_discovery import (
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
    SYNTHETIC_SOURCE,
    DiscoveryRecord,
)

MAX_BLOB_BYTES = 8 * 1024 * 1024
MAX_ARTICLES_PER_FILE = 5_000
# Observed identities at the pinned mirror snapshot. The registry already
# distinguishes documents such as the modern code from the enactment law.
# New books/parts require a separately reviewed identity mapping, not guesses.
_CIVIL: dict[str, tuple[str, str | None]] = {
    "2022A32058": ("belgium:code-civil", "book-5"),
    "2019A12168": ("belgium:code-civil", "book-8"),
    **{
        numac: ("belgium:old-code-civil", None)
        for numac in (
            "1804032150", "1804032151", "1804032152", "1804032153",
            "1804032154", "1804032155", "1804032156",
            "1851121650", "1951043003", "2013A09377",
        )
    },
}
_JUDICIAL: dict[str, tuple[str, str | None]] = {
    numac: ("belgium:code-judiciaire", f"part-{part}")
    for part, numac in enumerate((
        "1967101052", "1967101053", "1967101054", "1967101055",
        "1967101056", "1967101057", "1967101063", "1967101064",
    ), 1)
}
# Judicial annex 1967101058 is deliberately excluded. It documents fictitious
# labels M1–M11 introduced for convenience; generic article search must not
# mistake those or its repeated article 1 for the Code's actual provisions.
DIRECTORIES: dict[str, tuple[str, dict[str, tuple[str, str | None]]]] = {
    "fr/codes/code-civil": ("fr", _CIVIL),
    "nl/wetboeken/burgerlijk-wetboek": ("nl", _CIVIL),
    "fr/codes/code-judiciaire": ("fr", _JUDICIAL),
    "nl/wetboeken/gerechtelijk-wetboek": ("nl", _JUDICIAL),
}

_PATH_ID = re.compile(r"([0-9]{4}[0-9a-zA-Z][0-9]{5})-[a-z0-9-]+\.md\Z")
_SUFFIXES = "bis|ter|quater|quinquies|sexies|septies|octies|novies|decies"
_ARTICLE = rf"([1-9][0-9]{{0,3}}(?:[./-][0-9]{{1,4}})*(?:[ \t]?(?:{_SUFFIXES}))?)"
_HEADING = re.compile(rf"^#{{2,6}}[ \t]+Art\.[ \t]+{_ARTICLE}\.?[ \t]*$", re.IGNORECASE)
_BOLD = re.compile(rf"^\*\*Art\.[ \t]+{_ARTICLE}\.?\*\*[ \t]*$", re.IGNORECASE)
_ARTICLE_LIKE = re.compile(r"^(?:#{2,6}[ \t]+|\*\*)Art\.", re.IGNORECASE)
_FENCE = re.compile(r"^(?: {0,3})(`{3,}|~{3,})(.*)$")
_BOUNDARY = re.compile(r"^#{1,6}[ \t]+|^(?:\*{3,}|-{3,}|_{3,})[ \t]*$")
# Structural headings for repealed articles remain in the consolidated mirror.
# A tombstone is not a present text candidate. Do not select any subsequent
# citation or commentary merely because it mentions the obsolete article.
_TOMBSTONE = re.compile(
    r"^(?:[\[<(]|\s)*(Abrog[ée]|Opgeheven|Vervallen|Supprim[ée])\b",
    re.IGNORECASE,
)
_FIELDS = frozenset({
    "identifier", "eli", "language", "date", "last_amended", "retrieved",
    "type", "jurisdiction", "source", "status",
})


class LawCodexError(ValueError):
    """Sanitized operator diagnostic; must not include source text."""


@dataclass(frozen=True)
class FileIdentity:
    act: str
    subdivision: str | None
    language: str
    numac: str


@dataclass(frozen=True)
class ImportResult:
    identity: FileIdentity
    records: tuple[DiscoveryRecord, ...]
    unsupported_labels: int
    duplicate_labels: int
    empty_or_repealed_labels: int
    out_of_book_labels: int


def file_identity(path: str) -> FileIdentity | None:
    """Map an explicitly reviewed source document path, never guess from prose."""
    folder, separator, name = path.rpartition("/")
    if not separator or folder not in DIRECTORIES:
        return None
    lang, catalog = DIRECTORIES[folder]
    match = _PATH_ID.fullmatch(name)
    if not match:
        return None
    numac = match.group(1).upper()
    if numac not in catalog:
        return None
    act, subdivision = catalog[numac]
    return FileIdentity(act, subdivision, lang, numac)


def expected_identities() -> frozenset[FileIdentity]:
    return frozenset(
        FileIdentity(act, subdivision, lang, numac)
        for lang, catalog in DIRECTORIES.values()
        for numac, (act, subdivision) in catalog.items()
    )


def _iso(value: str) -> str:
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError as exc:
        raise LawCodexError("invalid_mirror_date") from exc
    return value


def _scalar(value: str) -> str:
    # Only the small audited scalar subset is accepted. No full YAML
    # interpreter, tags, aliases, multiline scalars, or object construction.
    value = value.strip()
    if value.startswith('"'):
        try:
            decoded = json.loads(value)
        except (ValueError, RecursionError) as exc:
            raise LawCodexError("invalid_metadata_scalar") from exc
        if not isinstance(decoded, str):
            raise LawCodexError("invalid_metadata_scalar")
        return decoded
    if value == "~":
        return ""
    if not re.fullmatch(r"[a-zA-Z0-9_:/.-]{0,256}", value):
        raise LawCodexError("invalid_metadata_scalar")
    return value


def _frontmatter(lines: list[str]) -> tuple[dict[str, str], list[str]]:
    if len(lines) < 3 or lines[0] != "---":
        raise LawCodexError("missing_frontmatter")
    fields: dict[str, str] = {}
    for i, line in enumerate(lines[1:201], 1):
        if line == "---":
            return fields, lines[i + 1:]
        match = re.match(r"^([a-z_]+):[ \t]*(.*)$", line)
        if not match or match.group(1) not in _FIELDS:
            continue
        key = match.group(1)
        if key in fields:
            raise LawCodexError("duplicate_metadata_field")
        fields[key] = _scalar(match.group(2))
    raise LawCodexError("unterminated_frontmatter")


def _article_labels(lines: list[str]) -> tuple[list[tuple[str, bool]], int]:
    # Refuse ambiguous formats rather than using substring/semantic search.
    labels: list[tuple[str, bool]] = []
    unsupported = 0
    in_comment = False
    fence: str | None = None
    active: str | None = None
    content = False
    tombstone = False

    def finish() -> None:
        nonlocal active, content, tombstone
        if active is not None:
            labels.append((active, content and not tombstone))
            active = None
        content = False
        tombstone = False

    for line in lines:
        if in_comment:
            if "-->" in line:
                in_comment = False
            continue
        if "<!--" in line:
            in_comment = "-->" not in line
            continue
        match = _FENCE.fullmatch(line)
        if match:
            opening = match.group(1)
            if fence is None:
                fence = opening
            elif opening[0] == fence[0] and len(opening) >= len(fence) and not match.group(2).strip():
                fence = None
            continue
        if fence is not None:
            continue
        if line == "---":  # Signatures after the separator are out of scope.
            finish()
            break
        label = _HEADING.fullmatch(line) or _BOLD.fullmatch(line)
        if label:
            finish()
            active = re.sub(r"[ \t]+", "", label.group(1)).lower()
        elif _ARTICLE_LIKE.match(line):
            finish()
            unsupported += 1
        elif _BOUNDARY.match(line):
            finish()
        elif active is not None and line.strip():
            raw = html.unescape(line.strip())
            if _TOMBSTONE.match(raw):
                tombstone = True
            elif not line.startswith(("    ", "\t")) and not raw.startswith((">", "`")):
                content = True
        if len(labels) > MAX_ARTICLES_PER_FILE:
            raise LawCodexError("article_count_limit")
    finish()
    if len(labels) > MAX_ARTICLES_PER_FILE:
        raise LawCodexError("article_count_limit")
    return labels, unsupported


def parse_lawcodex_file(path: str, blob: bytes, *, synthetic: bool) -> ImportResult:
    """Return bounded identity metadata, with no passage or article body retained."""
    identity = file_identity(path)
    if identity is None:
        raise LawCodexError("unsupported_document_identity")
    if len(blob) > MAX_BLOB_BYTES:
        raise LawCodexError("source_blob_too_large")
    try:
        lines = blob.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise LawCodexError("source_not_utf8") from exc
    fields, body = _frontmatter(lines)
    if (
        fields.get("identifier") != identity.numac
        or fields.get("language") != identity.language
        or fields.get("type") != "code"
        or fields.get("jurisdiction") != "be"
        or fields.get("status") != "in_force"
        or fields.get("retrieved") != LAWCODEX_SNAPSHOT_DATE
    ):
        raise LawCodexError("mirror_identity_mismatch")
    act_date = _iso(fields.get("date", ""))
    eli = (
        "https://www.ejustice.just.fgov.be/eli/"
        + ("loi" if identity.language == "fr" else "wet")
        + "/" + act_date.replace("-", "/") + "/" + identity.numac + "/justel"
    )
    if fields.get("eli") != eli or fields.get("source") != eli:
        raise LawCodexError("mirror_eli_mismatch")
    raw_amendment = fields.get("last_amended", "")
    last_amended = None if raw_amendment in {"", "null"} else raw_amendment
    if last_amended:
        _iso(last_amended)
        if last_amended > LAWCODEX_SNAPSHOT_DATE:
            raise LawCodexError("amendment_after_snapshot")
    labels, unsupported = _article_labels(body)
    occurrences: dict[str, list[bool]] = {}
    out_of_book = 0
    book_prefix = None
    if identity.act == "belgium:code-civil":
        assert identity.subdivision is not None
        book_prefix = identity.subdivision.removeprefix("book-") + "."
    for article, present in labels:
        # The real Book 5/8 mirror files include final integral-only numbered
        # labels (e.g. Art. 5 / Art. 8) beside their dotted book articles. They
        # are not the identified book's article IDs. Retain the valid dotted
        # inventory without assigning those other labels a false identity.
        if book_prefix is not None and not article.startswith(book_prefix):
            out_of_book += 1
            continue
        occurrences.setdefault(article, []).append(present)
    duplicate = sum(len(v) > 1 for v in occurrences.values())
    empty = sum(len(v) == 1 and not v[0] for v in occurrences.values())
    digest = hashlib.sha256(blob).hexdigest()
    records = tuple(
        DiscoveryRecord(
            source=SYNTHETIC_SOURCE if synthetic else LAWCODEX_SOURCE,
            commit="0" * 40 if synthetic else LAWCODEX_COMMIT,
            blob_sha256=digest,
            act=identity.act,
            subdivision=identity.subdivision,
            article=article,
            language=identity.language,
            numac=identity.numac,
            eli=eli,
            snapshot_date=LAWCODEX_SNAPSHOT_DATE,
            last_amended=last_amended,
        )
        for article, flags in sorted(occurrences.items()) if flags == [True]
    )
    return ImportResult(identity, records, unsupported, duplicate, empty, out_of_book)
