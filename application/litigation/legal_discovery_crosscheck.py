"""Offline, metadata-only cross-checks of pinned *non-authoritative* mirrors.

These observations must not seed the discovery index, verified corpus, legal
verdicts, or AI context. A matching article marker is not a verified source.
The operator must authorize acquiring and reading the specific source bytes;
this module grants no rights, fetches no URL and retains no article text.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Literal
from urllib.parse import urlsplit

Mirror = Literal["hypered/iterata-md", "legalize-dev/legalize-be", "openjusticebe/be_laws_fr"]
MIRROR_PINS = MappingProxyType({
    "hypered/iterata-md": "3fa7d94e4ab631ff2d23f8d8649b565929c9628c",
    "legalize-dev/legalize-be": "da37dfb18b17b06f8f8dc74c0d724cca22292bee",
    "openjusticebe/be_laws_fr": "8818eb544dc38f2d1d8200fc1cf0907d4ea2953f",
})
MAX_BYTES = 8 * 1024 * 1024
MAX_HEADER_LINES = 200
MAX_MARKERS = 20_000
_NUMAC = re.compile(r"[0-9]{4}[0-9A-Z][0-9]{5}\Z", re.ASCII)
_ARTICLE = (
    r"(?:1er|1e|[1-9][0-9]{0,3}(?:[./-][0-9]{1,4})*"
    r"(?:[ \t]?(?:bis|ter|quater|quinquies|sexies|septies|octies|novies|decies))?"
    r"(?:/[0-9]{1,4})*)"
)
_QUERY_KEY = re.compile(_ARTICLE + r"\Z", re.IGNORECASE | re.ASCII)
_BOLD = re.compile(rf"^\*\*(?:Art\.|Article)[ \t]+({_ARTICLE})\.?\*\*[ \t]*(.*)$", re.IGNORECASE)
_HEADING = re.compile(
    rf"^#{{2,6}}[ \t]+(?:Art\.|Article)[ \t]+({_ARTICLE})(?:\.?[ \t]*$|\.[ \t]+(.*)$)",
    re.IGNORECASE,
)
_ARTICLE_LIKE = re.compile(r"^(?:#{1,6}[ \t]+|\*\*)(?:Art\.|Article)(?:[ \t]|$)", re.IGNORECASE)
_BOUNDARY = re.compile(r"^(?:#{1,6}[ \t]+|(?:\*{3,}|-{3,}|_{3,})[ \t]*$)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_TOMBSTONE = re.compile(r"^(?:abrog[ée]|supprim[ée]|opgeheven|vervallen)\b", re.IGNORECASE)
_LOCATOR = re.compile(
    r"/eli/(loi|constitution)/([0-9]{4})/([0-9]{2})/([0-9]{2})/([0-9]{4}[0-9A-Z][0-9]{5})/justel\Z",
    re.ASCII,
)
_CONSTITUTION_NUMACS = frozenset({"1831020701", "1994021048"})

Status = Literal[
    "MARKER_PRESENT", "MARKER_NOT_FOUND", "MARKER_AMBIGUOUS", "REPEALED_MARKER",
    "EMPTY_MARKER", "FILE_UNAVAILABLE", "LANGUAGE_UNSUPPORTED", "SOURCE_REJECTED",
]


@dataclass(frozen=True, slots=True)
class CrosscheckObservation:
    """An operator diagnostic, intentionally incompatible with DiscoveryRecord."""

    source: Mirror
    commit: str
    numac: str
    language: str
    article: str
    status: Status
    reason: str
    path: str | None = None
    blob_sha256: str | None = None
    locator: str | None = None
    exact_markers: int = 0
    edition: Literal["NOT_ESTABLISHED"] = "NOT_ESTABLISHED"
    verified: Literal[False] = False

    def __post_init__(self) -> None:
        if self.edition != "NOT_ESTABLISHED" or self.verified is not False:
            raise CrosscheckError("crosscheck_cannot_establish_edition_or_verification")


class CrosscheckError(ValueError):
    """Only a fixed diagnostic code, never mirror content."""


def _article_key(article: str) -> str:
    if type(article) is not str or len(article) > 64 or not _QUERY_KEY.fullmatch(article):
        raise CrosscheckError("invalid_article_key")
    key = re.sub(r"[ \t]", "", article).lower()
    return "1" if key in {"1er", "1e"} else key


def _path_matches(source: Mirror, path: str, numac: str) -> bool:
    if type(path) is not str or len(path) > 300 or not path.isascii():
        return False
    if source == "hypered/iterata-md":
        return path == f"texts/{numac[:4]}/{numac[4:6]}/{numac}.md"
    if source == "legalize-dev/legalize-be":
        return path == f"be/{numac}.md"
    path_kind = "constitution" if numac in _CONSTITUTION_NUMACS else "loi"
    return re.fullmatch(
        rf"{numac[:4]}/{path_kind}-[0-9]{{2}}-[0-9]{{2}}-[0-9]{{4}}-fra-[a-z0-9-]+-{numac}\.md",
        path, re.ASCII,
    ) is not None


def _fields(lines: list[str], keys: frozenset[str]) -> tuple[dict[str, str], list[str]]:
    if not lines or lines[0] != "---":
        raise CrosscheckError("missing_frontmatter")
    fields: dict[str, str] = {}
    for i, line in enumerate(lines[1:MAX_HEADER_LINES], 1):
        if line == "---":
            return fields, lines[i + 1:]
        match = re.fullmatch(r"([a-zA-Z_]+):[ \t]*(.*)", line)
        if match is None or match[1] not in keys:
            continue
        key, value = match[1], match[2].strip()
        if key in fields:
            raise CrosscheckError("duplicate_metadata_key")
        if value.startswith('"'):
            try:
                value = json.loads(value)
            except (ValueError, RecursionError) as exc:
                raise CrosscheckError("invalid_metadata_value") from exc
        if type(value) is not str or not value.isascii() or not 1 <= len(value) <= 256:
            raise CrosscheckError("invalid_metadata_value")
        fields[key] = value
    raise CrosscheckError("unterminated_frontmatter")


def _locator(source: Mirror, fields: dict[str, str], numac: str) -> str:
    if source == "legalize-dev/legalize-be":
        if fields.get("identifier") != numac or fields.get("language") != "fr":
            raise CrosscheckError("metadata_identity_or_language_mismatch")
        locator = fields.get("source", "")
    elif source == "openjusticebe/be_laws_fr":
        if fields.get("number") != numac or fields.get("lang") != "fra":
            raise CrosscheckError("metadata_identity_or_language_mismatch")
        locator = fields.get("url", "")
    else:
        if fields.get("number") != numac:
            raise CrosscheckError("metadata_identity_or_language_mismatch")
        locator = fields.get("url", "")
    try:
        url = urlsplit(locator)
        match = _LOCATOR.fullmatch(url.path)
        schemes = {"http", "https"} if source == "openjusticebe/be_laws_fr" else {"https"}
        if (
            url.scheme not in schemes or url.netloc not in {"www.ejustice.just.fgov.be", "ejustice.just.fgov.be"}
            or url.query or url.fragment or not match or match[5] != numac
            or match[1] != ("constitution" if numac in _CONSTITUTION_NUMACS else "loi")
            or locator != f"{url.scheme}://{url.netloc}{url.path}"
        ):
            raise ValueError
        act_date = date.fromisoformat(f"{match[2]}-{match[3]}-{match[4]}").isoformat()
        if source == "hypered/iterata-md" and fields.get("date") != act_date:
            raise ValueError
    except ValueError as exc:
        raise CrosscheckError("invalid_or_mismatched_official_locator") from exc
    # Preserve the locator as actually recorded, including an old HTTP scheme.
    # This is unverified metadata only, not a clickable or fetched URL.
    return locator


def _scan(source: Mirror, lines: list[str], article: str) -> tuple[Status, str, int]:
    matched: list[tuple[bool, bool]] = []
    active = False
    content = False
    repealed = False
    in_comment = False
    fence: str | None = None
    total = 0

    def finish() -> None:
        nonlocal active, content, repealed
        if active:
            matched.append((content, repealed))
        active = content = repealed = False

    def consume(body: str) -> None:
        nonlocal content, repealed
        normalized = html.unescape(body).strip().lstrip("`<([{*_ ")
        if normalized and _TOMBSTONE.match(normalized):
            repealed = True
        elif normalized and not body.startswith(("    ", "\t", ">")):
            content = True

    for line in lines:
        if in_comment:
            in_comment = "-->" not in line
            continue
        if "<!--" in line:
            in_comment = "-->" not in line
            continue
        match = _FENCE.fullmatch(line)
        if match:
            mark = match[1]
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence) and not match[2].strip():
                fence = None
            continue
        if fence is not None:
            continue
        if source == "legalize-dev/legalize-be":
            marker = _HEADING.fullmatch(line)
        else:
            marker = _BOLD.fullmatch(line)
        if marker:
            finish()
            total += 1
            if total > MAX_MARKERS:
                raise CrosscheckError("marker_count_limit")
            active = _article_key(marker[1]) == article
            if active:
                consume(marker[2] or "")
        elif _ARTICLE_LIKE.match(line) or _BOUNDARY.match(line):
            # Regional/historical variants are not silently reduced to a bare key.
            finish()
        elif active:
            consume(line)
    finish()
    count = len(matched)
    if count > 1:
        return "MARKER_AMBIGUOUS", "multiple_exact_structural_markers", count
    if not count:
        return "MARKER_NOT_FOUND", "no_exact_marker_in_this_file", count
    if matched[0][1]:
        return "REPEALED_MARKER", "explicit_repeal_tombstone", count
    if not matched[0][0]:
        return "EMPTY_MARKER", "no_detectable_body_for_marker", count
    return "MARKER_PRESENT", "exact_structural_marker_only", count


def crosscheck_markers(
    source: Mirror, commit: str, path: str | None, blob: bytes | None, *,
    numac: str, article: str, language: str,
) -> CrosscheckObservation:
    """Check only an explicitly scoped local file from a pinned French mirror.

    The source pin is checked as an identity, not proof of byte authenticity;
    the operator must obtain the bytes from the pinned commit. The resulting
    digest is a reproducibility receipt and not a publisher-authentication seal.
    """
    if source not in MIRROR_PINS or commit != MIRROR_PINS[source]:
        raise CrosscheckError("unapproved_source_or_commit_pin")
    if type(numac) is not str or not _NUMAC.fullmatch(numac):
        raise CrosscheckError("invalid_numac")
    key = _article_key(article)
    if language not in {"fr", "nl"}:
        raise CrosscheckError("invalid_language")
    if language == "nl":
        return CrosscheckObservation(source, commit, numac, language, key,
                                     "LANGUAGE_UNSUPPORTED", "mirror_is_french_only")
    if path is not None and not _path_matches(source, path, numac):
        # Do not echo an attacker-controlled path.
        return CrosscheckObservation(source, commit, numac, language, key,
                                     "SOURCE_REJECTED", "unexpected_mirror_path")
    if blob is None:
        return CrosscheckObservation(source, commit, numac, language, key,
                                     "FILE_UNAVAILABLE", "file_unavailable_at_pin", path)
    if path is None or type(blob) is not bytes or len(blob) > MAX_BYTES:
        return CrosscheckObservation(source, commit, numac, language, key,
                                     "SOURCE_REJECTED", "missing_path_or_blob_limit", path)
    digest = hashlib.sha256(blob).hexdigest()
    try:
        lines = blob.decode("utf-8", errors="strict").splitlines()
        keys = {
            "hypered/iterata-md": frozenset({"url", "date", "number"}),
            "legalize-dev/legalize-be": frozenset({"identifier", "language", "source"}),
            "openjusticebe/be_laws_fr": frozenset({"number", "lang", "url"}),
        }[source]
        fields, body = _fields(lines, keys)
        locator = _locator(source, fields, numac)
        status, reason, count = _scan(source, body, key)
    except UnicodeDecodeError:
        return CrosscheckObservation(source, commit, numac, language, key,
                                     "SOURCE_REJECTED", "source_not_utf8", path, digest)
    except CrosscheckError as exc:
        return CrosscheckObservation(source, commit, numac, language, key,
                                     "SOURCE_REJECTED", str(exc), path, digest)
    return CrosscheckObservation(source, commit, numac, language, key, status, reason, path, digest,
                                 locator, count)
