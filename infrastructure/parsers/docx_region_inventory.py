"""Fail-closed DOCX story-region inventory. Discovery is not text extraction.

Uses bounded ZIP metadata and defused XML; never executes embedded content.
A discovered region is not marked scanned by this inventory adapter.
"""
from dataclasses import dataclass
from enum import StrEnum
from io import BytesIO
from re import fullmatch
from xml.etree.ElementTree import Element, ParseError
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from defusedxml.common import DefusedXmlException  # type: ignore[import-untyped]

from infrastructure.parsers.docx_package_metadata import WordMetadata, inspect_word_metadata
from infrastructure.parsers.safe_docx_xml import parse_docx_xml

WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
MAX_PACKAGE_BYTES = 25_000_000
MAX_PART_BYTES = 8_000_000
MAX_TOTAL_UNCOMPRESSED = 80_000_000
MAX_PARTS = 1000


def word_on_off_enabled(node: Element | None) -> bool:
    """OOXML on/off: presence defaults on; explicit 0/false/off disables it.

    Unknown values conservatively retain the exclusion; never hide a visible
    citation solely because a valid explicit false property is present.
    """
    return node is not None and node.get(WORD_NS + "val", "true").strip().casefold() not in {"0", "false", "off"}


class RegionStatus(StrEnum):
    UNSCANNED = "UNPROCESSED_REGION"
    UNSUPPORTED = "UNSUPPORTED_REGION"
    REVISION_UNRESOLVED = "REVISION_STATE_UNRESOLVED"


@dataclass(frozen=True)
class DocxRegion:
    part: str
    kind: str
    status: RegionStatus
    reason: str


@dataclass(frozen=True)
class DocxCoverage:
    regions: tuple[DocxRegion, ...]
    coverage_unknown: bool
    reason: str | None = None
    metadata: WordMetadata = WordMetadata()

    @property
    def regions_discovered(self) -> int:
        return len(self.regions)

    @property
    def regions_scanned(self) -> int:
        return 0

    @property
    def full_coverage(self) -> bool:
        return False


_STORY_ROOT = {kind: WORD_NS + local for kind, local in (
    ("MAIN_BODY", "document"), ("HEADER", "hdr"), ("FOOTER", "ftr"), ("FOOTNOTE", "footnotes"),
    ("ENDNOTE", "endnotes"),
)}


def _kind(name: str) -> str | None:
    if name == "word/document.xml":
        return "MAIN_BODY"
    if fullmatch(r"word/header[0-9]+\.xml", name):
        return "HEADER"
    if fullmatch(r"word/footer[0-9]+\.xml", name):
        return "FOOTER"
    if name == "word/footnotes.xml":
        return "FOOTNOTE"
    if name == "word/endnotes.xml":
        return "ENDNOTE"
    if name == "word/comments.xml":
        return "COMMENT_EXCLUDED"
    if name.casefold().startswith("word/") and name.casefold().endswith(".xml"):
        return "UNKNOWN_WORD_PART"
    return None


_ALTERNATE = "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent"


# Only controls with a deterministic textual representation. Page/column
# breaks and display-dependent glyphs are not plain text.
INLINE_WORD_CHARS = {WORD_NS + "tab": "\t", WORD_NS + "br": "\n", WORD_NS + "cr": "\n"}
SEPARABLE_BLOCK_STORY = {WORD_NS + key for key in ("txbxContent", "drawing", "pict", "object", "altChunk")}
_BLOCK_STORY = SEPARABLE_BLOCK_STORY | {
    WORD_NS + key for key in ("fldSimple", "instrText", "sdt", "subDoc", "contentPart", "ruby")
}
_RUN_LITERAL = {WORD_NS + "t", WORD_NS + "rPr", *INLINE_WORD_CHARS}


def _uncertain_run(node: Element) -> bool:
    return any((child.tag not in _RUN_LITERAL
                and (child.tag.startswith(WORD_NS) or _foreign_subtree_has_content(child)))
               or (child.tag == WORD_NS + "br"
                   and child.get(WORD_NS + "type", "textWrapping") != "textWrapping") for child in node)


def _foreign_subtree_has_content(node: Element) -> bool:
    return any(n.tag == _ALTERNATE or n.tag in {WORD_NS + "p", WORD_NS + "t"}
               or (n.text or "").strip() or (n.tail or "").strip() for n in node.iter())


def has_unreadable_story_content(root: Element, *, include_block_stories: bool = True) -> bool:
    # Outermost foreign subtrees are examined once, not once per ancestor.
    # An empty non-Word formatting extension has no textual contribution.
    # The branch Word would render in AlternateContent must never be guessed.
    pending = [root]
    while pending:
        node = pending.pop()
        if not node.tag.startswith(WORD_NS):
            if _foreign_subtree_has_content(node):
                return True
            continue
        if not include_block_stories and node.tag in SEPARABLE_BLOCK_STORY:
            continue
        if node.tag in _BLOCK_STORY or (node.tag == WORD_NS + "r" and _uncertain_run(node)):
            return True
        if (node.text or "").strip() and node.tag not in {WORD_NS + "t", WORD_NS + "instrText", WORD_NS + "delText"}:
            return True  # substantive text not represented by our story reader
        pending.extend(node)
    return False


def inventory_docx_regions(payload: bytes) -> DocxCoverage:
    if len(payload) > MAX_PACKAGE_BYTES:
        return DocxCoverage((), True, "PACKAGE_TOO_LARGE")
    try:
        with ZipFile(BytesIO(payload)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_PARTS:
                return DocxCoverage((), True, "TOO_MANY_PARTS")
            if sum(info.file_size for info in infos) > MAX_TOTAL_UNCOMPRESSED:
                return DocxCoverage((), True, "UNCOMPRESSED_LIMIT")
            names = [info.filename for info in infos]
            if any(info.flag_bits & 1 for info in infos):
                return DocxCoverage((), True, "ENCRYPTED_ZIP_ENTRY")
            if len(set(names)) != len(names):
                return DocxCoverage((), True, "DUPLICATE_ZIP_ENTRY")
            if "word/document.xml" not in names or "[Content_Types].xml" not in names:
                return DocxCoverage((), True, "NOT_DOCX")
            metadata = inspect_word_metadata(archive, MAX_PART_BYTES)
            if metadata.package_issue and metadata.package_issue != "LEGACY_MAIN_UNBOUND":
                return DocxCoverage((), True, metadata.package_issue, metadata=metadata)
            regions: list[DocxRegion] = [DocxRegion(
                part, "UNRESOLVED_METADATA", RegionStatus.UNSUPPORTED, "DECLARED_METADATA_PART_MISSING"
            ) for part in sorted(metadata.missing)]
            if metadata.missing_story_reference:
                regions.append(DocxRegion("word/document.xml#missing-story", "UNBOUND_STORY_REFERENCE",
                                          RegionStatus.UNSUPPORTED, "MISSING_OR_UNBOUND_STORY_REFERENCE"))
            for info in infos:
                name = info.filename
                if name.startswith("/") or "\\" in name or ".." in name.split("/"):
                    return DocxCoverage((), True, "UNSAFE_PART_PATH")
                if name in metadata.excluded:
                    continue
                kind = _kind(name)
                if kind is None:
                    continue
                if info.file_size > MAX_PART_BYTES:
                    return DocxCoverage(tuple(regions), True, "PART_TOO_LARGE")
                if name in metadata.unbound_stories:
                    regions.append(DocxRegion(name, kind, RegionStatus.UNSUPPORTED, "UNBOUND_STORY_MEMBERSHIP"))
                    continue
                if kind == "COMMENT_EXCLUDED":
                    regions.append(DocxRegion(name, kind, RegionStatus.UNSUPPORTED, "EXCLUDED_FROM_FILED_BODY"))
                    continue
                if kind == "UNKNOWN_WORD_PART":
                    regions.append(DocxRegion(name, kind, RegionStatus.UNSUPPORTED, "UNKNOWN_STORY_PART"))
                    continue
                xml = archive.read(info)
                if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                    return DocxCoverage(tuple(regions), True, "DTD_FORBIDDEN")
                root = parse_docx_xml(xml)
                if root.tag != _STORY_ROOT[kind]:
                    regions.append(DocxRegion(name, kind, RegionStatus.UNSUPPORTED, "UNEXPECTED_STORY_ROOT"))
                    continue
                if metadata.uncertain_visibility:
                    regions.append(DocxRegion(name, kind, RegionStatus.UNSUPPORTED, "UNRESOLVED_STYLE_VISIBILITY"))
                    continue
                revisions = any(node.tag in {
                    WORD_NS + "ins", WORD_NS + "del", WORD_NS + "moveFrom", WORD_NS + "moveTo"
                } for node in root.iter())
                if revisions:
                    regions.append(DocxRegion(name, kind, RegionStatus.REVISION_UNRESOLVED, "FROZEN_VIEW_REQUIRED"))
                else:
                    regions.append(DocxRegion(name, kind, RegionStatus.UNSCANNED, "TEXT_NOT_YET_SCANNED"))
                if any((node.tag in {WORD_NS + "vanish", WORD_NS + "webHidden", WORD_NS + "specVanish"}
                        and word_on_off_enabled(node)) or metadata.hides(node) for node in root.iter()):
                    regions.append(DocxRegion(name + "#hidden", "HIDDEN_TEXT_EXCLUDED",
                                              RegionStatus.UNSUPPORTED, "EXCLUDED_HIDDEN_TEXT"))
                structured = any(node.tag in {
                    WORD_NS + "txbxContent", WORD_NS + "altChunk", WORD_NS + "drawing",
                    WORD_NS + "pict", WORD_NS + "object", WORD_NS + "fldChar",
                    WORD_NS + "fldSimple", WORD_NS + "instrText",
                } for node in root.iter())
                if not structured and has_unreadable_story_content(root):
                    regions.append(DocxRegion(name + "#markup", "UNSUPPORTED_STORY_MARKUP", RegionStatus.UNSUPPORTED,
                                              "UNSUPPORTED_OR_CONDITIONAL_STORY_TEXT"))
                if metadata.default_numbering or any(
                    (n.tag == WORD_NS + "numId" and n.get(WORD_NS + "val") != "0")
                    or (n.tag == WORD_NS + "pStyle" and n.get(WORD_NS + "val") in metadata.numbered_styles)
                    for n in root.iter()
                ):
                    regions.append(DocxRegion(name + "#numbering", "GENERATED_LABELS", RegionStatus.UNSUPPORTED,
                                              "GENERATED_LABEL_TEXT_NOT_SCANNED"))
                if structured:
                    regions.append(DocxRegion(name + "#structured", "STRUCTURED_CONTENT", RegionStatus.UNSUPPORTED, "UNSUPPORTED_STRUCTURED_CONTENT"))
            return DocxCoverage(tuple(regions), False, metadata=metadata)
    except (BadZipFile, EOFError, ParseError, DefusedXmlException, OSError, RuntimeError,
            ValueError, NotImplementedError, ZlibError):
        return DocxCoverage((), True, "UNREADABLE_PACKAGE")
