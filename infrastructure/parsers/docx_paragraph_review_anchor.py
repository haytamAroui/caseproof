"""Read-only locator preparation for later review of preserved Word paragraphs."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from uuid import UUID
from xml.etree.ElementTree import Element
from zipfile import ZipFile

from infrastructure.parsers.docx_region_inventory import MAX_PACKAGE_BYTES, WORD_NS
from infrastructure.parsers.docx_text_regions import (
    MAX_PARAGRAPH_ROWS,
    PARAGRAPH_PREVIEW_CHARS,
    ParagraphPreview,
    extract_docx_text_regions,
)
from infrastructure.parsers.safe_docx_xml import parse_docx_xml

MAIN_PART = "word/document.xml"
ANCHOR_PROFILE = "caseproof-main-plain-paragraph-v1"
_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")
_REVISION_TAGS = {
    WORD_NS + name for name in ("ins", "del", "moveFrom", "moveTo", "pPrChange", "rPrChange", "sectPrChange")
}


@dataclass(frozen=True, slots=True)
class ParagraphReviewAnchor:
    """Derived text locator, not evidence of human review or authorization."""

    snapshot_sha256: str
    draft_version_id: UUID
    draft_sha256: str
    part: str
    ordinal: int
    text_sha256: str
    profile: str = ANCHOR_PROFILE


def resolve_paragraph_review_anchor(
    original: bytes,
    *,
    snapshot_sha256: str,
    draft_version_id: UUID,
    expected_draft_sha256: str,
    ordinal: int,
) -> ParagraphReviewAnchor:
    """Reconstruct metadata for one exact roster row; never return text."""
    anchor, _ = _resolve_paragraph(original, snapshot_sha256=snapshot_sha256,
                                   draft_version_id=draft_version_id, expected_draft_sha256=expected_draft_sha256,
                                   ordinal=ordinal)
    return anchor


MAX_INSPECTION_CHARS = 4_096


def inspect_paragraph(
    original: bytes, *, snapshot_sha256: str, draft_version_id: UUID,
    expected_draft_sha256: str, ordinal: int,
) -> tuple[ParagraphReviewAnchor, str]:
    """Preview a bounded complete derived paragraph, not a Word rendering or decision."""
    anchor, paragraph = _resolve_paragraph(
        original, snapshot_sha256=snapshot_sha256, draft_version_id=draft_version_id,
        expected_draft_sha256=expected_draft_sha256, ordinal=ordinal,
    )
    if not paragraph.strip() or len(paragraph) > MAX_INSPECTION_CHARS:
        raise ValueError("paragraph unavailable for inspection")
    return anchor, paragraph


def _resolve_paragraph(
    original: bytes, *, snapshot_sha256: str, draft_version_id: UUID,
    expected_draft_sha256: str, ordinal: int,
) -> tuple[ParagraphReviewAnchor, str]:
    """Only simple direct body paragraphs in the exact original bytes."""
    if (
        not isinstance(draft_version_id, UUID)
        or not _HEX_SHA256.fullmatch(snapshot_sha256)
        or not _HEX_SHA256.fullmatch(expected_draft_sha256)
        or type(ordinal) is not int
        or not 1 <= ordinal <= MAX_PARAGRAPH_ROWS
        or len(original) > MAX_PACKAGE_BYTES
    ):
        raise ValueError("invalid paragraph scope")
    draft_sha256 = hashlib.sha256(original).hexdigest()
    if draft_sha256 != expected_draft_sha256:
        raise ValueError("draft digest mismatch")
    paragraphs, roster = _verified_main_body(original)
    if ordinal > len(paragraphs) or ordinal not in roster:
        raise ValueError("paragraph not in scanned roster")
    text = _text_with_roster_parity(paragraphs[ordinal - 1], roster[ordinal])
    return ParagraphReviewAnchor(
        snapshot_sha256, draft_version_id, draft_sha256, MAIN_PART, ordinal,
        hashlib.sha256(text.encode("utf-8")).hexdigest(),
    ), text


def comparable_main_paragraphs(original: bytes) -> tuple[str, ...]:
    """Full bounded main-body text, or unavailable; never compare a partial roster."""
    if len(original) > MAX_PACKAGE_BYTES:
        raise ValueError("Word original too large")
    paragraphs, roster = _verified_main_body(original)
    if not 1 <= len(paragraphs) <= MAX_PARAGRAPH_ROWS or len(paragraphs) != len(roster):
        raise ValueError("main body comparison is out of scope")
    result = tuple(_text_with_roster_parity(item, roster[i]) for i, item in enumerate(paragraphs, 1))
    if any(len(text) > MAX_INSPECTION_CHARS for text in result) or not any(text.strip() for text in result):
        raise ValueError("paragraph comparison is out of scope")
    return result


def _verified_main_body(original: bytes) -> tuple[list[Element], dict[int, ParagraphPreview]]:
    extraction = extract_docx_text_regions(original, include_paragraphs=True)
    if any(part == MAIN_PART or part.startswith(MAIN_PART + "#") for part in extraction.unscanned_parts):
        raise ValueError("main body contains unscanned content")
    roster = {row.ordinal: row for row in extraction.paragraph_rows if row.part == MAIN_PART}
    if not roster:
        raise ValueError("no scanned main-body roster")
    # The roster parser already bounded and validated this same immutable ZIP.
    with ZipFile(io.BytesIO(original)) as archive:
        root = parse_docx_xml(archive.read(MAIN_PART))
    bodies = root.findall(WORD_NS + "body")
    if (
        root.tag != WORD_NS + "document"
        or len(bodies) != 1
        or any(node.tag in _REVISION_TAGS or node.tag == WORD_NS + "webHidden" for node in bodies[0].iter())
    ):
        raise ValueError("unresolved body structure")
    body = bodies[0]
    if any(child.tag not in {WORD_NS + "p", WORD_NS + "sectPr"} for child in body):
        raise ValueError("unsupported body structure")
    paragraphs = body.findall(WORD_NS + "p")
    if list(root.iter(WORD_NS + "p")) != paragraphs:
        raise ValueError("ambiguous body paragraph order")
    return paragraphs, roster


def _text_with_roster_parity(target: Element, row: ParagraphPreview) -> str:
    chunks: list[str] = []
    for child in target:
        if child.tag == WORD_NS + "pPr":
            continue
        if child.tag != WORD_NS + "r":
            raise ValueError("unsupported paragraph content")
        for run_node in child:
            if run_node.tag == WORD_NS + "rPr":
                continue
            if run_node.tag != WORD_NS + "t" or len(run_node):
                raise ValueError("unsupported paragraph content")
            chunks.append(run_node.text or "")
    text = "".join(chunks)
    if text[:PARAGRAPH_PREVIEW_CHARS] != row.preview or (len(text) > PARAGRAPH_PREVIEW_CHARS) != row.clipped:
        raise ValueError("paragraph roster mismatch")
    return text
