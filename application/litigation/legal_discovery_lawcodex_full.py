"""Parse the pinned full LawCodex snapshot into non-authoritative metadata.

This is an isolated discovery adapter, not legal-text acquisition or a reviewed
corpus publisher. It accepts known front-matter fields and structural article
labels only. No source body or paragraph reaches a catalog record.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from urllib.parse import parse_qsl, urlsplit

from application.litigation.legal_discovery import (
    LAWCODEX_COMMIT,
    LAWCODEX_SNAPSHOT_DATE,
    LAWCODEX_SOURCE,
    SYNTHETIC_SOURCE,
)
from application.litigation.legal_discovery_catalog import (
    CatalogDocument,
    CatalogEntry,
    normalize_article_identifier,
)
from application.litigation.legal_discovery_code_identities import canonical_code_identity

MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_HEADER_BYTES = 32 * 1024
MAX_TITLE_CHARS = 2048
MAX_ARTICLE_LABELS = 20_000
_DOCUMENT_TYPES = frozenset({
    "act", "code", "constitution", "cooperation-agreement", "decree",
    "decree-law", "ordinance", "royal-decree",
})
_REGIONS = frozenset({
    "flandre", "wallonie", "bruxelles", "communaute-francaise", "communaute-germanophone",
})
_ELI_KINDS = {
    "fr": frozenset({"arrete", "constitution", "decret", "loi", "ordonnance"}),
    "nl": frozenset({"besluit", "grondwet", "decreet", "wet", "ordonnantie"}),
}
_NUMAC = re.compile(r"[0-9]{4}[0-9A-Z][0-9]{5}\Z", re.ASCII)
_FILENAME = re.compile(r"([0-9]{4}[0-9a-zA-Z][0-9]{5})-[a-z0-9-]+\.md\Z", re.ASCII)
_ELI_PATH = re.compile(r"/eli/([a-z]+)/([0-9]{4})/([0-9]{2})/([0-9]{2})/([0-9A-Z]{10})/justel\Z")
_FIELDS = frozenset({
    "title", "identifier", "eli", "language", "date", "published", "last_amended",
    "retrieved", "type", "jurisdiction", "region", "source", "status",
})
_HEADING = re.compile(r"^#{2,6}[ \t]+(?:Art\.[ \t]*|Article[ \t]+|Artikel[ \t]+)(.+?)\s*$", re.IGNORECASE)
_BOLD = re.compile(r"^\*\*(?:Art\.[ \t]*|Article[ \t]+|Artikel[ \t]+)([^*]+)\*\*[ \t]*(.*?)\s*$", re.IGNORECASE)
_ARTICLE_LIKE = re.compile(r"^(?:#{2,6}[ \t]+|\*\*)(?:Art\.|Article(?=[ \t]|$)|Artikel(?=[ \t]|$))", re.IGNORECASE)
_FENCE = re.compile(r"^(?: {0,3})(`{3,}|~{3,})(.*)$")
_BOUNDARY = re.compile(r"^#{1,6}[ \t]+|^(?:\*{3,}|-{3,}|_{3,})[ \t]*$")
_TOMBSTONE = re.compile(
    r"^(?:[\[<(]|\s)*(Abrog[ée]|Opgeheven|Vervallen|Supprim[ée])\b", re.IGNORECASE,
)
_REGIONAL_VARIANT = re.compile(r"_(?:REGION|GEWEST|COMMUNAUTE|GEMEENSCHAP)", re.IGNORECASE)


class FullLawCodexError(ValueError):
    """Sanitized source-format diagnostic. Never includes original text."""


@dataclass(frozen=True)
class FullImportResult:
    entry: CatalogEntry
    structural_labels: int
    unsupported_labels: int
    regional_variant_labels: int
    empty_or_repealed_labels: int
    duplicate_active_labels: int
    out_of_book_labels: int
    missing_fields: tuple[str, ...]
    unsupported_format_counts: tuple[tuple[str, int], ...]


def _scalar(value: str) -> str:
    value = value.strip()
    if value.startswith('"'):
        try:
            item = json.loads(value)
        except (ValueError, RecursionError) as exc:
            raise FullLawCodexError("malformed_scalar") from exc
        if not isinstance(item, str):
            raise FullLawCodexError("malformed_scalar")
        return item
    if value in ("~", "null", ""):
        return ""
    if not re.fullmatch(r"[a-zA-Z0-9_:/.-]{1,256}", value):
        raise FullLawCodexError("malformed_scalar")
    return value


def _header(blob: bytes) -> tuple[dict[str, str], bytes]:
    if len(blob) > MAX_SOURCE_BYTES:
        raise FullLawCodexError("blob_too_large")
    if not blob.startswith(b"---\n"):
        raise FullLawCodexError("missing_frontmatter")
    end = blob.find(b"\n---\n", 4, MAX_HEADER_BYTES)
    if end == -1:
        raise FullLawCodexError("unbounded_frontmatter")
    try:
        lines = blob[4:end].decode("utf-8").splitlines()
    except UnicodeError as exc:
        raise FullLawCodexError("non_utf8_metadata") from exc
    fields: dict[str, str] = {}
    for line in lines:
        match = re.match(r"^([a-z_]+):[ \t]*(.*)$", line)
        if not match or match.group(1) not in _FIELDS:
            continue
        key = match.group(1)
        if key in fields:
            raise FullLawCodexError("duplicate_metadata_field")
        fields[key] = _scalar(match.group(2))
    return fields, blob[end + 5:]


def _iso(value: str, reason: str) -> str:
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError as exc:
        raise FullLawCodexError(reason) from exc
    return value


def _public_eli(
    fields: dict[str, str], numac: str, language: str, signature: str,
) -> str | None:
    eli = fields.get("eli", "")
    source = fields.get("source", "")
    if eli:
        if source != eli:
            raise FullLawCodexError("source_eli_disagreement")
        try:
            split = urlsplit(eli)
            match = _ELI_PATH.fullmatch(split.path)
            if (
                len(eli) > 256 or not eli.isascii()
                or split.scheme != "https"
                or split.netloc != "www.ejustice.just.fgov.be"
                or split.query or split.fragment or match is None
                or eli != f"https://{split.netloc}{split.path}"
            ):
                raise ValueError
            kind, year, month, day, identifier = match.groups()
        except ValueError as exc:
            raise FullLawCodexError("invalid_official_eli") from exc
        if kind not in _ELI_KINDS[language] or identifier != numac:
            raise FullLawCodexError("eli_identity_or_language_mismatch")
        if f"{year}-{month}-{day}" != signature:
            raise FullLawCodexError("eli_signature_date_mismatch")
        return eli
    # Some documents expose a legacy official link only. Validate identity,
    # but never fabricate an ELI URI from that link or the document date.
    try:
        split = urlsplit(source)
        params = parse_qsl(split.query, strict_parsing=True, keep_blank_values=True, max_num_fields=4)
        if (
            split.scheme != "https" or split.netloc != "www.ejustice.just.fgov.be"
            or split.path != "/cgi_loi/article.pl" or split.fragment
            or sorted(params) != sorted([("language", language), ("numac_search", numac)])
        ):
            raise ValueError
    except ValueError as exc:
        raise FullLawCodexError("invalid_legacy_source_identity") from exc
    return None


def _unsupported_shape(identifier: str) -> str:
    """Coarse diagnostic only. Never transform or log an unsupported identifier."""
    clean = identifier.removesuffix(".").strip()
    if re.fullmatch(r"(?:N[0-9]*|[0-9]+N[0-9]*)", clean, re.IGNORECASE):
        return "n_style_annex_or_editorial"
    if "_" in clean:
        return "underscore_variant"
    if any(x in clean for x in ("&lt;", "[", "]", "<", ">", "&sup", "&amp;", "\\")):
        return "markup_or_annotation"
    if any(x.isspace() for x in clean):
        return "contains_words_or_spaces"
    if not clean.isascii():
        return "non_ascii_identifier"
    if re.fullmatch(r"[A-Za-z][0-9A-Za-z.:/-]*", clean):
        return "other_letter_led_identifier"
    if re.fullmatch(r"[0-9][0-9A-Za-z.:/-]*", clean):
        return "other_alphanumeric" if re.search(r"[A-Za-z]", clean) else "numeric_punctuation_format"
    return "other_identifier_format"


def _extract_articles(
    body: bytes, *, required_book_prefix: str | None = None,
) -> tuple[tuple[str, ...], Counter[str]]:
    """Extract only accepted structural labels and preserve true duplicate markers."""
    try:
        lines = body.decode("utf-8").splitlines()
    except UnicodeError as exc:
        raise FullLawCodexError("non_utf8_body") from exc
    counts: Counter[str] = Counter()
    retained: list[str] = []
    active: str | None = None
    content = tombstone = False
    in_comment = False
    fence: str | None = None

    def finish() -> None:
        nonlocal active, content, tombstone
        if active is not None:
            if content and not tombstone:
                retained.append(active)
            else:
                counts["empty_or_repealed"] += 1
        active = None
        content = tombstone = False

    def consider_content(line: str) -> None:
        nonlocal content, tombstone
        raw = html.unescape(line.strip())
        repeal_marker = re.sub(r"\\(?=[\[\]<>])", "", raw)
        if _TOMBSTONE.match(repeal_marker):
            tombstone = True
        elif raw and not line.startswith(("    ", "\t")) and not raw.startswith((">", "`")):
            content = True

    for line in lines:
        if in_comment:
            if "-->" in line:
                in_comment = False
            continue
        if "<!--" in line:
            in_comment = "-->" not in line
            continue
        found_fence = _FENCE.fullmatch(line)
        if found_fence:
            opening = found_fence.group(1)
            if fence is None:
                fence = opening
            elif opening[0] == fence[0] and len(opening) >= len(fence) and not found_fence.group(2).strip():
                fence = None
            continue
        if fence is not None:
            continue
        if line == "---":
            finish()
            break
        heading = _HEADING.fullmatch(line)
        bold = _BOLD.fullmatch(line)
        if heading or bold:
            finish()
            counts["structural"] += 1
            if counts["structural"] > MAX_ARTICLE_LABELS:
                raise FullLawCodexError("article_count_limit")
            label = heading if heading is not None else bold
            assert label is not None
            raw_identifier = label.group(1).strip()
            if _REGIONAL_VARIANT.search(raw_identifier):
                counts["regional_variant"] += 1
                continue
            try:
                normalized = normalize_article_identifier(raw_identifier)
            except ValueError:
                counts["unsupported"] += 1
                counts["unsupported_format:" + _unsupported_shape(raw_identifier)] += 1
                continue
            if normalized is None:
                counts["unsupported"] += 1
                counts["unsupported_format:" + _unsupported_shape(raw_identifier)] += 1
                continue
            if required_book_prefix is not None and not normalized.startswith(required_book_prefix):
                counts["out_of_book"] += 1
                continue
            active = normalized
            if bold and bold.group(2):
                consider_content(bold.group(2))
        elif _ARTICLE_LIKE.match(line):
            finish()
            counts["structural"] += 1
            counts["unsupported"] += 1
            counts["unsupported_format:structural_marker_format"] += 1
            if counts["structural"] > MAX_ARTICLE_LABELS:
                raise FullLawCodexError("article_count_limit")
        elif _BOUNDARY.match(line):
            finish()
        elif active is not None and line.strip():
            consider_content(line)
    finish()
    frequencies = Counter(retained)
    counts["duplicate_active"] = sum(n > 1 for n in frequencies.values())
    return tuple(retained), counts


def parse_full_lawcodex_file(path: str, blob: bytes, *, synthetic: bool) -> FullImportResult:
    """Parse one exact source blob. The caller pins the source Git object tree."""
    parts = path.split("/")
    if (
        len(parts) < 3 or parts[0] not in ("fr", "nl")
        or any(p in {"", ".", ".."} for p in parts)
        or len(path) > 1024
    ):
        raise FullLawCodexError("invalid_mirror_path")
    file_match = _FILENAME.fullmatch(parts[-1])
    if not file_match:
        raise FullLawCodexError("invalid_document_filename")
    numac: str = file_match.group(1).upper()
    fields, body = _header(blob)
    language = parts[0]
    doc_type = fields.get("type", "")
    status = fields.get("status", "")
    jurisdiction = fields.get("jurisdiction", "")
    region = fields.get("region") or None
    title = fields.get("title", "")
    if (
        not _NUMAC.fullmatch(numac) or fields.get("identifier") != numac
        or fields.get("language") != language or fields.get("retrieved") != LAWCODEX_SNAPSHOT_DATE
        or jurisdiction != "be" or status not in {"in_force", "repealed"}
        or doc_type not in _DOCUMENT_TYPES
        or (region is not None and region not in _REGIONS)
        or not title.strip() or len(title) > MAX_TITLE_CHARS
    ):
        raise FullLawCodexError("mirror_identity_or_metadata_mismatch")
    assert isinstance(numac, str)
    signature = _iso(fields.get("date", ""), "invalid_signature_date")
    published = fields.get("published") or None
    amended = fields.get("last_amended") or None
    if published is not None:
        _iso(published, "invalid_publication_date")
    if amended is not None:
        _iso(amended, "invalid_amendment_date")
    eli = _public_eli(fields, numac, language, signature)
    identity = canonical_code_identity(path, numac)
    act = identity.act if identity else None
    subdivision = identity.subdivision if identity else None
    required_book_prefix = None
    if act == "belgium:code-civil":
        assert subdivision is not None
        required_book_prefix = subdivision.removeprefix("book-") + "."
    # The source mirror labels six documents repealed. Metadata is retained
    # explicitly; none of those documents yields active article candidates.
    article_ids, counts = _extract_articles(body, required_book_prefix=required_book_prefix)
    if status == "repealed":
        counts["empty_or_repealed"] += len(article_ids)
        counts["duplicate_active"] = 0
        article_ids = ()
    # Judicial annex's M1...M11 are publisher-introduced editorial identifiers,
    # not safe generic numeric article candidates. Its original metadata stays.
    if numac == "1967101058":
        counts["unsupported"] += len(article_ids)
        counts["unsupported_format:judicial_annex_editorial"] += len(article_ids)
        counts["duplicate_active"] = 0
        article_ids = ()
    try:
        doc = CatalogDocument(
            source=SYNTHETIC_SOURCE if synthetic else LAWCODEX_SOURCE,
            commit="0" * 40 if synthetic else LAWCODEX_COMMIT,
            blob_sha256=hashlib.sha256(blob).hexdigest(),
            path=path,
            numac=numac,
            eli=eli,
            language=language,
            jurisdiction=jurisdiction,
            document_type=doc_type,
            signature_date=signature,
            title=title,
            snapshot_date=LAWCODEX_SNAPSHOT_DATE,
            published_date=published,
            last_amended=amended,
            act=act,
            subdivision=subdivision,
            region=region,
            mirror_status=status,
        )
        entry = CatalogEntry(doc, article_ids)
    except ValueError as exc:
        raise FullLawCodexError("catalog_metadata_validation_failed") from exc
    missing = tuple(
        key for key in ("eli", "published", "last_amended") if not fields.get(key)
    )
    return FullImportResult(
        entry, counts["structural"], counts["unsupported"], counts["regional_variant"],
        counts["empty_or_repealed"], counts["duplicate_active"], counts["out_of_book"], missing,
        tuple(sorted((key.removeprefix("unsupported_format:"), count) for key, count in counts.items()
                     if key.startswith("unsupported_format:") and count)),
    )
