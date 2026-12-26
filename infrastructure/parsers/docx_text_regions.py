"""Bounded text extraction for selected DOCX regions with explicit omissions.

Not a malware sandbox. Does not claim full document-wide reference recall.
"""
from dataclasses import dataclass, field
from io import BytesIO
from xml.etree.ElementTree import Element, ParseError
from zipfile import ZipFile

from defusedxml.common import DefusedXmlException  # type: ignore[import-untyped]

from infrastructure.parsers.docx_package_metadata import WordMetadata
from infrastructure.parsers.docx_region_inventory import (
    INLINE_WORD_CHARS,
    MAX_PACKAGE_BYTES,
    MAX_PART_BYTES,
    MAX_PARTS,
    MAX_TOTAL_UNCOMPRESSED,
    SEPARABLE_BLOCK_STORY,
    WORD_NS,
    has_unreadable_story_content,
    inventory_docx_regions,
    word_on_off_enabled,
)
from infrastructure.parsers.safe_docx_xml import parse_docx_xml

_BLOCKED = {WORD_NS + tag for tag in ("txbxContent", "drawing", "pict", "object", "altChunk", "fldSimple", "instrText",
                                      "sdt", "subDoc", "contentPart", "ruby")}
MAX_PARAGRAPH_ROWS = 256
PARAGRAPH_PREVIEW_CHARS = 96


@dataclass(frozen=True, slots=True)
class ParagraphPreview:
    part: str
    ordinal: int
    preview: str
    clipped: bool


@dataclass(frozen=True)
class TextRegion:
    part: str
    text: str
    paragraph_spans: tuple[tuple[int, int, int], ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class DocxTextExtraction:
    regions: tuple[TextRegion, ...]
    unscanned_parts: tuple[str, ...]
    coverage_complete: bool
    manifest: dict[str, object] = field(default_factory=dict)
    paragraph_rows: tuple[ParagraphPreview, ...] = ()
    paragraphs_encountered: int = 0


def _exclude_node(node: Element, metadata: WordMetadata) -> bool:
    if node.tag in _BLOCKED or not node.tag.startswith(WORD_NS):
        return True
    if metadata.hidden_styles and node.tag in _STYLE_PATH:
        style = node.find(_STYLE_PATH[node.tag])
        if style is not None and metadata.hides(style):
            return True
    if node.tag == _R:
        properties = node.find(WORD_NS + "rPr")
        return properties is not None and any(
            prop.tag in _HIDE and word_on_off_enabled(prop) for prop in properties)
    return False


_P, _R, _TABLE = (WORD_NS + key for key in ("p", "r", "tbl"))
_HIDE = {WORD_NS + key for key in ("vanish", "webHidden", "specVanish")}
_STYLE_PATH = {
    _P: WORD_NS + "pPr/" + WORD_NS + "pStyle",
    _R: WORD_NS + "rPr/" + WORD_NS + "rStyle",
    _TABLE: WORD_NS + "tblPr/" + WORD_NS + "tblStyle",
}


def extract_docx_text_regions(
    payload: bytes, *, include_paragraphs: bool = False, count_paragraphs: bool = False,
) -> DocxTextExtraction:
    coverage = inventory_docx_regions(payload)
    if coverage.coverage_unknown or coverage.metadata.package_issue or len(payload) > MAX_PACKAGE_BYTES:
        return DocxTextExtraction((), ("COVERAGE_UNKNOWN",), False, {"coverage_unknown": True, "reason": coverage.reason or coverage.metadata.package_issue, "regions": [], "regions_discovered": 0, "regions_scanned": 0})
    extracted: list[TextRegion] = []
    unscanned: list[str] = []
    main_rows: list[ParagraphPreview] = []
    other_rows: list[ParagraphPreview] = []
    paragraphs_encountered = 0
    with ZipFile(BytesIO(payload)) as archive:
        # Re-validate package identity before reading XML; inventory alone is not a parser sandbox.
        infos = archive.infolist()
        if len(infos) > MAX_PARTS or sum(i.file_size for i in infos) > MAX_TOTAL_UNCOMPRESSED:
            return DocxTextExtraction((), ("LIMIT_EXCEEDED",), False)
        for region in coverage.regions:
            if region.kind not in {"MAIN_BODY", "HEADER", "FOOTER", "FOOTNOTE", "ENDNOTE"}:
                unscanned.append(region.part)
                continue
            if region.status.value != "UNPROCESSED_REGION":
                unscanned.append(region.part)
                continue
            info = archive.getinfo(region.part)
            if info.file_size > MAX_PART_BYTES:
                unscanned.append(region.part)
                continue
            xml = archive.read(info)
            if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                unscanned.append(region.part)
                continue
            try:
                root = parse_docx_xml(xml)
            except (ParseError, DefusedXmlException, ValueError):
                unscanned.append(region.part)
                continue
            # Only plain paragraph text. Nested tables are traversed by paragraph order.
            # Hyperlink text is included; field results, revisions and shapes are not certified.
            paragraphs: list[str] = []
            ordinal = 0
            retained_spans: list[tuple[int, int, int]] = []
            region_offset = 0
            paragraph_rows = main_rows if region.kind == "MAIN_BODY" else other_rows
            pending = [root]
            while pending:
                node = pending.pop()
                if node.tag != _P and _exclude_node(node, coverage.metadata):
                    # Suppressing a styled table must not renumber later Word
                    # paragraphs. None of its contents enter text or previews.
                    omitted = sum(1 for _ in node.iter(_P))
                    ordinal += omitted
                    if include_paragraphs or count_paragraphs:
                        paragraphs_encountered += omitted
                    continue
                if node.tag == WORD_NS + "p":
                    fragments: list[str] = []
                    # Never stitch the text on two sides of an unrendered
                    # glyph/conditional branch into a different legal citation.
                    # Separable block stories (e.g. anchored textboxes/drawings)
                    # are skipped with a newline boundary instead of wiping
                    # sibling paragraph runs.
                    opaque = has_unreadable_story_content(node, include_block_stories=False)
                    children = [] if opaque else [node]
                    skipped_block_paragraphs = 0
                    while children:
                        child = children.pop()
                        if child.tag in SEPARABLE_BLOCK_STORY:
                            skipped_block_paragraphs += sum(1 for _ in child.iter(_P))
                            if fragments and not fragments[-1].endswith("\n"):
                                fragments.append("\n")
                            continue
                        if _exclude_node(child, coverage.metadata):
                            continue
                        if child.tag in {WORD_NS + "rPr", WORD_NS + "pPr"}:
                            continue  # formatting tabs are not run characters
                        if child.tag in INLINE_WORD_CHARS:
                            fragments.append(INLINE_WORD_CHARS[child.tag])
                        elif child.tag == WORD_NS + "t":
                            fragments.append(child.text or "")
                        else:
                            children.extend(reversed(list(child)))
                    while fragments and fragments[-1] == "\n":
                        fragments.pop()
                    paragraph = "".join(fragments)
                    ordinal += 1
                    if fragments:
                        paragraphs.append(paragraph)
                        if include_paragraphs:
                            retained_spans.append((ordinal, region_offset, region_offset + len(paragraph)))
                        region_offset += len(paragraph) + 1
                    if include_paragraphs or count_paragraphs:
                        paragraphs_encountered += 1
                        if include_paragraphs and len(paragraph_rows) < MAX_PARAGRAPH_ROWS:
                            paragraph_rows.append(ParagraphPreview(
                                region.part, ordinal, paragraph[:PARAGRAPH_PREVIEW_CHARS],
                                len(paragraph) > PARAGRAPH_PREVIEW_CHARS,
                            ))
                    if opaque:
                        nested = sum(1 for _ in node.iter(_P)) - 1
                        ordinal += nested
                        if include_paragraphs or count_paragraphs:
                            paragraphs_encountered += nested
                    elif skipped_block_paragraphs:
                        ordinal += skipped_block_paragraphs
                        if include_paragraphs or count_paragraphs:
                            paragraphs_encountered += skipped_block_paragraphs
                else:
                    pending.extend(reversed(list(node)))
            extracted.append(TextRegion(region.part, "\n".join(paragraphs), tuple(retained_spans)))
    # A parsed paragraph stream is not proof that all Word story content was read.
    # Unknown/structured parts, revisions and an absent main body must keep
    # reference-discovery coverage explicitly incomplete.
    scanned_main = any(region.part == "word/document.xml" for region in extracted)
    complete = scanned_main and not unscanned and not coverage.coverage_unknown
    scanned = {r.part for r in extracted}
    ledger = [{"part": r.part, "kind": r.kind,
               "status": "SCANNED" if r.part in scanned else r.status.value,
               "reason": "TEXT_SCANNED_RECALL_UNMEASURED" if r.part in scanned else r.reason}
              for r in coverage.regions]
    manifest: dict[str, object] = {
        "coverage_unknown": False, "regions_discovered": len(ledger),
        "regions_scanned": len(scanned), "regions_supported": sum(r.kind in {
            "MAIN_BODY", "HEADER", "FOOTER", "FOOTNOTE", "ENDNOTE"} for r in coverage.regions),
        "regions_unprocessed": sum(r["status"] in {"UNPROCESSED_REGION", "REVISION_STATE_UNRESOLVED"} for r in ledger),
        "regions_unsupported": sum(r["status"] == "UNSUPPORTED_REGION" for r in ledger),
        "non_story_metadata_parts": sorted(coverage.metadata.excluded),
        "regions": ledger, "text_coverage_complete": complete, "reference_recall_measured": False,
    }
    return DocxTextExtraction(
        tuple(extracted), tuple(unscanned), complete, manifest,
        tuple(main_rows + other_rows[: MAX_PARAGRAPH_ROWS - len(main_rows)]),
        paragraphs_encountered,
    )
