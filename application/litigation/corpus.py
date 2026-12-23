"""Belgian legal corpus ingestion, task 4 foundations (local, bounded, manual).

Loads a SMALL chosen corpus from a local directory described by a TOML
manifest. No network access, no crawling, no inference: every publication is
added deliberately, with its original preserved byte-identical, its derived
text linked to that original, and its temporal version DECLARED in the
manifest (confirmed by the lawyer), never guessed from dates or hashes.

Design: docs/engineering/lot2-corpus-ingestion-design.md. The Moniteur belge
character text has no legal value and may be incomplete (the publication
image is the authoritative original); Justel consolidations are unofficial.
The model therefore records both artefacts and their relation, and marks the
consolidation status explicitly.

The loader fails closed: any malformed manifest entry, hash mismatch or
missing file is an ingestion failure that surfaces in the metrics, never a
silently skipped article. `IngestionReport` carries the task-4 acceptance
metrics: ingestion failures and ambiguous versions.
"""
from __future__ import annotations

import hashlib
import re
import tomllib
import zlib
from dataclasses import dataclass, field
from datetime import date as _calendar_date
from pathlib import Path
from typing import Any

from application.litigation.consolidation_html import static_html_layer
from application.litigation.suitability_rules import article_key

CORPUS_FORMAT_VERSION = "caseproof-corpus-manifest-v1"
_SHA256 = re.compile(r"[0-9a-f]{64}")
_MAX_TEXT_BYTES = 32 * 1024 * 1024
_MAX_ARTICLES = 10_000


class CorpusError(ValueError):
    """Malformed corpus manifest or corpus content."""



def _ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u00a0", " ")).strip()


_HEADING = r"(?:Art\.|Article|Artikel|Section|Chapitre|Afdeling|Hoofdstuk|Boek|Livre|Titre|Titel)"


def check_derived_binding(artifact_kind: str, original_bytes: bytes, derived_text: str, article: str = "", layer: bool = False) -> None:
    """A text capture's derived article must be the declared article's own span in its original.

    Hashing both files proves nothing about their relation. Occurring somewhere in a large
    capture is not enough either: text lifted from another article, or injected, would pass.
    So the derived text must start with the declared article heading, appear unmodified in
    the preserved capture, contain no other article heading, and end where the next heading
    (or the end of the capture) begins. Other artifact kinds (for example a PDF) need an
    extraction proof not built yet. This binds derivation, not publisher authenticity.
    """
    if artifact_kind != "official_text_capture":
        return
    try:
        original = original_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CorpusError("text capture original is not UTF-8") from exc
    needle, hay = _ws(derived_text), _ws(strip_footers(original) if layer else original)
    if not needle:
        raise CorpusError("derived article text is empty")
    if article and not re.match(rf"(?:Art\.|Article|Artikel)\s*{re.escape(article)}(?:\.|\s)", needle):
        raise CorpusError("derived text does not start with the declared article heading")
    if re.search(r"\b(?:Art\.|Article|Artikel)\s*\d", needle[8:]):
        raise CorpusError("derived text contains another article heading")
    at = hay.find(needle)
    while at != -1:
        tail = hay[at + len(needle):]
        if not tail.strip() or re.match(rf"\s*{_HEADING}(?=[\s\d])", tail) or (layer and _ends_article(tail)):
            return
        # Less common structural titles (e.g. Sous-section/Onderafdeling) are
        # boundaries only at the start of a source line, not in running prose.
        if is_structural_title(tail):
            next_line_start = at + len(needle) + 1
            offset = 0
            for line in (strip_footers(original) if layer else original).splitlines():
                normalized = _ws(line)
                if not normalized:
                    continue
                if offset == next_line_start and is_structural_title(normalized):
                    return
                offset += len(normalized) + 1
                if offset > next_line_start:
                    break
        at = hay.find(needle, at + 1)
    raise CorpusError("derived article text does not occur as that article's own span in its preserved original capture")


_FOOT_LINE = re.compile(
    r"^\s*(?:Page\s+\d+\s+de\s+\d+\s+Copyright\s+Moniteur\s+belge|Bladzijde\s+\d+\s+van\s+\d+\s+Copyright\s+Belgisch\s+Staatsblad)\s+\d{2}-\d{2}-\d{4}\s*$"
)


_FOOT_COMPACT = re.compile(
    r"^(?:Page\d+de\d+CopyrightMoniteurbelge|Bladzijde\d+van\d+CopyrightBelgischStaatsblad)\d{2}-\d{2}-\d{4}$"
)


def strip_footers(text: str) -> str:
    """The publisher's running page footer removed, line by line. Nothing else is touched."""
    return "\n".join(ln for ln in text.splitlines() if not _FOOT_LINE.match(ln))


_FOOTER = re.compile(
    r"\s*(?:Page\s+\d+\s+de\s+\d+\s+Copyright\s+Moniteur\s+belge|Bladzijde\s+\d+\s+van\s+\d+\s+Copyright\s+Belgisch\s+Staatsblad)\s+\d{2}-\d{2}-\d{4}\s*"
)


def _ends_article(tail: str) -> bool:
    """True when what follows the derived text is a structural title, or a page footer that is itself followed by one.

    A footer followed by more running text means the article continues on the next page: the derived text
    would be a truncated article, so it is refused rather than accepted as complete.
    """
    footer = _FOOTER.match(tail)
    if footer is not None:
        rest = tail[footer.end():]
        return not rest.strip() or bool(re.match(rf"\s*{_HEADING}(?=[\s\d])", rest) or _STRUCTURAL.match(rest))
    return bool(_STRUCTURAL.match(tail)) and not re.match(r"\s*Page\s", tail)


PDF_KIND = "official_consolidated_pdf"
HTML_KIND = "official_static_html"
# Lines that end an article's span without being part of it: a page footer or a structural title.
# A footer INSIDE an article is never trimmed: that article then fails to load (fail closed).
_TITLE_PATTERN = r"(?:Livre|Titre|Sous-titre|Chapitre|Section|Sous-section|Boek|Titel|Ondertitel|Hoofdstuk|Afdeling|Onderafdeling)\s+(?:\d+|[IVXLCDM]+)(?:re|er|e|ère)?(?:[\s.:]|$)"
_STRUCTURAL_TITLE = re.compile(r"^\s*" + _TITLE_PATTERN)
_STRUCTURAL = re.compile(
    r"^\s*(?:(?:Page\s+\d+\s+de\s+\d+|Bladzijde\s+\d+\s+van\s+\d+)|" + _TITLE_PATTERN + ")"
)
BASIS_PDF = "publisher_pdf_layout"
_NEXT_HEADING = re.compile(rf"^\s*{_HEADING}(?=[\s\d])")


def is_structural_title(line: str) -> bool:
    """A numbered FR/NL structural title, not a reference inside a sentence."""
    return bool(_STRUCTURAL_TITLE.match(line))


def is_article_span_boundary(line: str) -> bool:
    """A heading or page boundary recognized by both splitter and PDF verifier."""
    return bool(_NEXT_HEADING.match(line) or _STRUCTURAL.match(line))


def _pdf_span(layer: str, derived_text: str, article: str) -> list[str]:
    """Non-blank normalised layout lines from the article's "Art. N." / "Artikel N." line to its last line."""
    lines = strip_footers(layer).splitlines()
    want = _ws(derived_text)
    found: list[list[str]] = []
    for i, line in enumerate(lines):
        if not re.match(rf"\s*(?:Art\.|Article|Artikel)\s*{re.escape(article)}\.", line):
            continue
        j = i + 1
        while j < len(lines) and not is_article_span_boundary(lines[j]):
            j += 1
        if _ws(" ".join(lines[i:j])) == want:
            found.append([_ws(ln) for ln in lines[i:j] if ln.strip()])
    if len(found) != 1 or len(found[0]) < 2:
        raise CorpusError("publisher PDF layout does not give exactly one heading/body boundary")
    return found[0]


def derive_pdf_body_start(layer: str, derived_text: str, article: str, pdf: bytes | None = None) -> str:
    """Body start from the publisher PDF's own rendered lines, never from a declaration.

    The layer is the line-preserving text of the preserved PDF. The article is the lines from its
    "Art. N." heading line up to the next heading line; the derived text must equal exactly that span.
    The body starts on the first line after the heading line. When the PDF bytes are given, that span
    is also re-read from the PDF itself (``pdf_text_layer``): the same lines must occur consecutively
    in the PDF's own text, so a layer edited to move the line break no longer loads. This is the
    publisher's rendering (a heading paragraph, then a body paragraph), not structured markup: a heading
    that wrapped over two lines would shift the boundary into the title.
    """
    span = _pdf_span(layer, derived_text, article)
    if pdf is not None:
        from application.litigation.pdf_text_layer import PdfLayerError, extract_lines
        try:
            extracted = [ln for ln in extract_lines(pdf) if not _FOOT_LINE.match(ln) and not _FOOT_COMPACT.match(ln.replace(" ", ""))]
            real = [ln.replace(" ", "") for ln in extracted]
        except (PdfLayerError, ValueError, KeyError, zlib.error) as exc:
            raise CorpusError(f"publisher PDF text could not be re-read: {exc}") from exc
        mine = [ln.replace(" ", "") for ln in span]
        head = re.compile(rf"(?:Art\.|Article|Artikel)\s*{re.escape(article)}\.")
        # Bind the identified occurrence: exactly one line of the PDF's own text opens this article,
        # the layer's lines must be that occurrence, and a heading, a page footer or the end must
        # follow. Similar lines elsewhere in the PDF prove nothing.
        starts = [k for k, ln in enumerate(extracted) if head.match(ln)]
        if len(starts) != 1:
            raise CorpusError("the PDF does not open this article exactly once")
        k = starts[0]
        after = extracted[k + len(mine)] if k + len(mine) < len(extracted) else ""
        if real[k:k + len(mine)] != mine or (after and not is_article_span_boundary(after)):
            raise CorpusError("text layer lines do not match the preserved PDF's own text")
    want, first = _ws(derived_text), span[1]
    # Shortest word-aligned prefix of that line that identifies the position: a quote that
    # starts at the body start may be shorter than the whole first line.
    start = next((first[:m.end()] for m in re.finditer(r"\S+", first) if m.end() >= 24), first)[:200]
    if want.count(start) != 1 or want.startswith(start):
        raise CorpusError("publisher PDF layout does not give exactly one heading/body boundary")
    return start


@dataclass(frozen=True, slots=True)
class ArticleRecord:
    """One corpus article: identity, declared version, provenance, texts."""

    act: str
    article: str
    language: str
    version: str
    source_uri: str
    acquired_at: str
    consolidated: bool
    original_sha256: str
    derived_text: str
    derived_sha256: str
    original_bytes: bytes | None = field(default=None, repr=False)
    source_artifact_kind: str = "publisher_file"
    source_notes: str = ""
    body_start: str = ""
    original_text_layer: str = field(default="", repr=False)
    original_text_layer_sha256: str = ""
    body_start_basis: str = "declared"
    effective_from: str = ""
    effective_to: str = ""
    eli_uri: str = ""
    amendment_history: tuple[dict[str, str], ...] = ()

    @property
    def key(self) -> str:
        return article_key(self.act, self.article, self.language, self.version)

    @property
    def base_key(self) -> str:
        return article_key(self.act, self.article, self.language)


@dataclass(frozen=True, slots=True)
class IngestionReport:
    """Task-4 acceptance metrics plus the ingested records."""

    records: tuple[ArticleRecord, ...]
    failures: tuple[str, ...]
    ambiguous_versions: tuple[str, ...] = field(default_factory=tuple)

    @property
    def article_keys(self) -> set[str]:
        return {record.key for record in self.records}


def _require_str(value: Any, name: str, limit: int) -> str:
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise CorpusError(f"bounded non-empty string required for {name}")
    return value.strip()


def _require_hash(value: Any, name: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise CorpusError(f"well-formed sha256 required for {name}")
    return value


_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_AMENDMENT_KEYS = frozenset({"date", "act_ref", "moniteur_date", "summary", "source_uri"})


def _validate_iso_date(value: Any, name: str) -> str:
    if value == "" or value is None:
        return ""
    if not isinstance(value, str) or _ISO_DATE_RE.fullmatch(value) is None:
        raise CorpusError(f"ISO YYYY-MM-DD date required for {name}")
    try:
        _calendar_date.fromisoformat(value)
    except ValueError as exc:
        raise CorpusError(f"invalid calendar date for {name}") from exc
    return value


def _validate_eli_uri(value: Any) -> str:
    if value == "" or value is None:
        return ""
    if (
        not isinstance(value, str)
        or len(value) > 512
        or not value.startswith(("https://", "http://"))
        or any(ch.isspace() or ord(ch) < 32 for ch in value)
    ):
        raise CorpusError("eli_uri must be a bounded http(s) URI without whitespace")
    return value


def _validate_amendment_history(value: Any) -> tuple[dict[str, str], ...]:
    if value == () or value == [] or value is None:
        return ()
    if not isinstance(value, (list, tuple)) or len(value) > 50:
        raise CorpusError("amendment_history must be a bounded list of at most 50 entries")
    out: list[dict[str, str]] = []
    for idx, item in enumerate(value):
        if not isinstance(item, dict) or not set(item) <= _AMENDMENT_KEYS:
            raise CorpusError(f"amendment_history[{idx}] has invalid type or unknown keys")
        raw_date = item.get("date")
        if not isinstance(raw_date, str) or not raw_date:
            raise CorpusError(f"amendment_history[{idx}].date required")
        valid_date = _validate_iso_date(raw_date, f"amendment_history[{idx}].date")
        act_ref = _require_str(item.get("act_ref"), f"amendment_history[{idx}].act_ref", 256)
        cleaned: dict[str, str] = {"date": valid_date, "act_ref": act_ref}
        moniteur_date = _validate_iso_date(item.get("moniteur_date", ""), f"amendment_history[{idx}].moniteur_date")
        if moniteur_date:
            cleaned["moniteur_date"] = moniteur_date
        summary = item.get("summary", "")
        if summary:
            if not isinstance(summary, str) or len(summary) > 512:
                raise CorpusError(f"amendment_history[{idx}].summary exceeds 512 chars")
            cleaned["summary"] = summary.strip()
        src_uri = item.get("source_uri", "")
        if src_uri:
            cleaned["source_uri"] = _validate_eli_uri(src_uri)
        out.append(cleaned)
    return tuple(out)


def _load_entry(directory: Path, entry: Any, index: int, blobs: dict[Path, bytes]) -> ArticleRecord:
    if not isinstance(entry, dict):
        raise CorpusError(f"manifest entry {index} is not a table")
    allowed = {"act", "article", "language", "version", "source_uri", "acquired_at",
               "consolidated", "original_file", "original_sha256", "derived_file", "derived_sha256",
               "source_artifact_kind", "source_notes", "body_start",
               "original_text_layer_file", "original_text_layer_sha256",
               "effective_from", "effective_to", "eli_uri", "amendment_history"}
    if not set(entry) <= allowed:
        raise CorpusError(f"manifest entry {index} holds unknown keys: {sorted(set(entry) - allowed)}")
    act = _require_str(entry.get("act"), "act", 256)
    article = _require_str(entry.get("article"), "article", 64)
    language = _require_str(entry.get("language"), "language", 8)
    if language not in ("nl", "fr"):
        raise CorpusError("language is 'nl' or 'fr'")
    version = _require_str(entry.get("version"), "version", 128)
    if any("#" in part for part in (act, article, language, version)):
        raise CorpusError("identity parts must not contain '#'")
    source_uri = _require_str(entry.get("source_uri"), "source_uri", 512)
    acquired_at = _require_str(entry.get("acquired_at"), "acquired_at", 64)
    consolidated = entry.get("consolidated", False)
    if type(consolidated) is not bool:
        raise CorpusError("consolidated is an explicit boolean")

    original_file = _require_str(entry.get("original_file"), "original_file", 256)
    original_sha = _require_hash(entry.get("original_sha256"), "original_sha256")
    derived_file = _require_str(entry.get("derived_file"), "derived_file", 256)
    for name in (original_file, derived_file):
        if name.startswith("/") or "\\" in name or ".." in name.split("/"):
            raise CorpusError(f"unsafe corpus path: {name!r}")
    original_path = directory / original_file
    derived_path = directory / derived_file
    for path in (original_path, derived_path):
        if not path.resolve().is_relative_to(directory.resolve()) or path.is_symlink():
            raise CorpusError("corpus path escapes its pack")
    if not original_path.is_file():
        raise CorpusError(f"missing original publication file: {original_file}")
    if not derived_path.is_file():
        raise CorpusError(f"missing derived text file: {derived_file}")
    if original_path not in blobs:
        if original_path.stat().st_size > _MAX_TEXT_BYTES:
            raise CorpusError("original publication exceeds bounded size")
        blobs[original_path] = original_path.read_bytes()
    original_bytes = blobs[original_path]
    if len(original_bytes) > _MAX_TEXT_BYTES:
        raise CorpusError(f"original publication exceeds bounded size: {original_file}")
    if hashlib.sha256(original_bytes).hexdigest() != original_sha:
        raise CorpusError(f"original publication hash mismatch: {original_file}")
    derived_bytes = derived_path.read_bytes()
    if "derived_sha256" in entry and hashlib.sha256(derived_bytes).hexdigest() != entry["derived_sha256"]:
        raise CorpusError("derived article hash mismatch")
    if len(derived_bytes) > _MAX_TEXT_BYTES:
        raise CorpusError(f"derived text exceeds bounded size: {derived_file}")
    try:
        derived_text = derived_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CorpusError(f"derived text is not valid UTF-8: {derived_file}") from exc

    artifact_kind = entry.get("source_artifact_kind", "publisher_file")
    notes = entry.get("source_notes", "")
    if artifact_kind not in ("publisher_file", "official_text_capture", "synthetic", PDF_KIND, HTML_KIND):
        raise CorpusError("unknown source artifact kind")
    if not isinstance(notes, str) or len(notes) > 4000:
        raise CorpusError("bounded source provenance required")
    layer_text, layer_sha, basis = "", "", "declared"
    if artifact_kind in (PDF_KIND, HTML_KIND):
        if "body_start" in entry:
            raise CorpusError("a publisher PDF entry takes its body start from the PDF layout, not a declaration")
        layer_name = _require_str(entry.get("original_text_layer_file"), "original_text_layer_file", 256)
        layer_sha = _require_hash(entry.get("original_text_layer_sha256"), "original_text_layer_sha256")
        if layer_name.startswith("/") or "\\" in layer_name or ".." in layer_name.split("/"):
            raise CorpusError(f"unsafe corpus path: {layer_name!r}")
        layer_path = directory / layer_name
        if not layer_path.resolve().is_relative_to(directory.resolve()) or layer_path.is_symlink() or not layer_path.is_file():
            raise CorpusError("missing PDF text layer")
        layer_bytes = layer_path.read_bytes()
        if len(layer_bytes) > _MAX_TEXT_BYTES or hashlib.sha256(layer_bytes).hexdigest() != layer_sha:
            raise CorpusError("PDF text layer hash mismatch")
        layer_text = layer_bytes.decode("utf-8")
        if artifact_kind == HTML_KIND:
            try:
                actual = static_html_layer(original_bytes,language)
            except ValueError as exc:
                raise CorpusError("HTML layout requires manual review") from exc
            if actual != layer_text:
                raise CorpusError("HTML text layer not derived from preserved original")
            check_derived_binding("official_text_capture",layer_bytes,derived_text,article)
            basis = "static_html_semantic_text"
        else:
            if not original_bytes.startswith(b"%PDF-"):
                raise CorpusError("publisher PDF original expected")
            check_derived_binding("official_text_capture",layer_bytes,derived_text,article,layer=True)
            entry = {**entry, "body_start": derive_pdf_body_start(layer_text,derived_text,article,original_bytes)}
            basis = BASIS_PDF
    else:
        check_derived_binding(artifact_kind, original_bytes, derived_text, article)
    body_start = entry.get("body_start", "")
    if not isinstance(body_start, str) or len(body_start) > 200:
        raise CorpusError("bounded body_start required")
    if body_start and (_ws(derived_text).count(body_start) != 1 or _ws(derived_text).startswith(body_start)):
        raise CorpusError("body_start must occur exactly once, after the heading, in the derived text")
    effective_from = _validate_iso_date(entry.get("effective_from", ""), "effective_from")
    effective_to = _validate_iso_date(entry.get("effective_to", ""), "effective_to")
    if effective_from and effective_to and effective_from > effective_to:
        raise CorpusError("effective_from must be <= effective_to")
    eli_uri = _validate_eli_uri(entry.get("eli_uri", ""))
    amendment_history = _validate_amendment_history(entry.get("amendment_history", ()))
    return ArticleRecord(
        act=act,
        article=article,
        language=language,
        version=version,
        source_uri=source_uri,
        acquired_at=acquired_at,
        consolidated=consolidated,
        original_sha256=original_sha,
        derived_text=derived_text,
        derived_sha256=hashlib.sha256(derived_bytes).hexdigest(),
        original_bytes=original_bytes,
        source_artifact_kind=artifact_kind, source_notes=notes, body_start=body_start,
        original_text_layer=layer_text, original_text_layer_sha256=layer_sha, body_start_basis=basis,
        effective_from=effective_from, effective_to=effective_to,
        eli_uri=eli_uri, amendment_history=amendment_history,
    )


def load_corpus(directory: Path) -> IngestionReport:
    """Load and validate a manifest-described local corpus; fail closed.

    Returns an IngestionReport even when individual entries fail, so the
    task-4 metrics (failures, ambiguous versions) are always measurable.
    A missing or malformed manifest itself raises CorpusError.
    """
    manifest_path = directory / "corpus-manifest.toml"
    if not manifest_path.is_file():
        raise CorpusError(f"missing corpus manifest: {manifest_path}")
    try:
        data = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise CorpusError(f"invalid corpus manifest: {exc}") from exc
    if not isinstance(data, dict) or data.get("format") != CORPUS_FORMAT_VERSION:
        raise CorpusError(f"manifest format must be {CORPUS_FORMAT_VERSION!r}")
    entries = data.get("publication")
    if not isinstance(entries, list) or not entries:
        raise CorpusError("manifest holds a non-empty [[publication]] list")
    if len(entries) > _MAX_ARTICLES:
        raise CorpusError("the number of corpus articles is bounded")

    records: list[ArticleRecord] = []
    failures: list[str] = []
    seen_keys: set[str] = set()
    blobs: dict[Path, bytes] = {}
    for index, entry in enumerate(entries):
        try:
            record = _load_entry(directory, entry, index, blobs)
        except CorpusError as exc:
            failures.append(f"entry {index}: {exc}")
            continue
        if record.key in seen_keys:
            failures.append(f"entry {index}: duplicate article key {record.key}")
            continue
        seen_keys.add(record.key)
        records.append(record)

    versions_by_base: dict[str, set[str]] = {}
    for record in records:
        versions_by_base.setdefault(record.base_key, set()).add(record.version)
    ambiguous = tuple(sorted(base for base, versions in versions_by_base.items() if len(versions) > 1))

    return IngestionReport(records=tuple(records), failures=tuple(failures),
                           ambiguous_versions=ambiguous)
