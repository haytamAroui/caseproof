"""Synthetic DOCX control cases; no route, durable review or signed authorization."""

import io
from hashlib import sha256
from uuid import uuid4

import pytest
from docx import Document
from docx.oxml import OxmlElement

from infrastructure.parsers.docx_paragraph_review_anchor import resolve_paragraph_review_anchor


def _save(doc) -> bytes:
    stream = io.BytesIO()
    doc.save(stream)
    return stream.getvalue()


def _anchor(payload, *, ordinal=1, snapshot="a" * 64, draft_digest=None, version=None):
    return resolve_paragraph_review_anchor(
        payload,
        snapshot_sha256=snapshot,
        draft_version_id=version or uuid4(),
        expected_draft_sha256=draft_digest or sha256(payload).hexdigest(),
        ordinal=ordinal,
    )


@pytest.mark.parametrize("line", ["Pièce à contrôler.", "Stuk bij de conclusies."])
def test_full_text_not_preview_and_repeated_rows_are_distinct(line):
    doc = Document()
    long_text = ("x" * 96) + line
    doc.add_paragraph(long_text)
    doc.add_paragraph(long_text)
    doc.add_paragraph()
    payload = _save(doc)
    version = uuid4()
    first = _anchor(payload, version=version)
    again = _anchor(payload, version=version)
    second = _anchor(payload, version=version, ordinal=2)
    blank = _anchor(payload, version=version, ordinal=3)
    assert first == again
    assert first.part == "word/document.xml"
    assert first.text_sha256 == second.text_sha256 == sha256(long_text.encode()).hexdigest()
    assert first != second and first.ordinal == 1 and second.ordinal == 2
    assert blank.text_sha256 == sha256(b"").hexdigest()
    assert not hasattr(first, "text")
    assert _anchor(payload, version=version, snapshot="b" * 64) != first
    assert _anchor(payload, version=uuid4()) != first


def test_same_words_different_original_bytes_do_not_reuse_anchor():
    doc = Document()
    paragraph = doc.add_paragraph("Identieke zichtbare woorden.")
    before = _save(doc)
    paragraph.runs[0].bold = True
    after = _save(doc)
    version = uuid4()
    old = _anchor(before, version=version)
    new = _anchor(after, version=version)
    assert old.text_sha256 == new.text_sha256 and old.draft_sha256 != new.draft_sha256
    with pytest.raises(ValueError, match="digest mismatch"):
        _anchor(after, version=version, draft_digest=old.draft_sha256)


@pytest.mark.parametrize("case", ["drawing", "hidden", "revision", "table", "tab", "web_hidden", "nested"])
def test_unscanned_or_structured_content_never_yields_anchor(case):
    doc = Document()
    p = doc.add_paragraph("Controle.")
    if case == "drawing":
        p.runs[0]._r.append(OxmlElement("w:drawing"))
    elif case == "hidden":
        p.runs[0].font.hidden = True
    elif case == "revision":
        p._p.get_or_add_pPr().append(OxmlElement("w:pPrChange"))
    elif case == "table":
        doc.add_table(rows=1, cols=1).cell(0, 0).text = "not a direct body paragraph"
    elif case == "web_hidden":
        p.runs[0]._r.get_or_add_rPr().append(OxmlElement("w:webHidden"))
    elif case == "nested":
        doc._element.body.sectPr.append(OxmlElement("w:p"))
    elif case == "tab":
        p.runs[0].add_tab()
    with pytest.raises(ValueError):
        _anchor(_save(doc))


def test_omitted_rows_and_invalid_scope_never_yield_anchor():
    doc = Document()
    doc.add_paragraph("Een enkele alinea.")
    payload = _save(doc)
    for ordinal in (False, 0, 2, 257):
        with pytest.raises(ValueError):
            _anchor(payload, ordinal=ordinal)
    with pytest.raises(ValueError):
        _anchor(payload, snapshot="not-a-snapshot")
    with pytest.raises(ValueError):
        _anchor(b"not-a-word-file")
