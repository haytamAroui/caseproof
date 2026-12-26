"""Inline controls affect offsets but do not expand editable run support."""
from io import BytesIO
from zipfile import ZipFile

import pytest

from infrastructure.parsers.docx_correction_anchor import correction_anchor
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions


@pytest.mark.parametrize("control", ["tab", "br", "cr"])
def test_inline_control_preserves_other_targets(control: str) -> None:
    stream = BytesIO()
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        '<w:p><w:r><w:t>First</w:t></w:r></w:p>'
        f'<w:p><w:r><w:t>Mixed</w:t><w:{control}/><w:t>run</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Last</w:t></w:r></w:p></w:body></w:document>'
    )
    with ZipFile(stream, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", xml)
    source = stream.getvalue()
    text = extract_docx_text_regions(source).regions[0].text

    def anchor(literal: str) -> int:
        start = text.index(literal)
        return correction_anchor(source, {
            "region": "word/document.xml", "literal": literal,
            "offsets": {"start": start, "end": start + len(literal)},
        })

    assert anchor("First") == 0
    assert anchor("Last") == 2
    with pytest.raises(ValueError, match="unsupported target run"):
        anchor("Mixed")


def test_page_break_paragraph_is_skipped_like_extractor() -> None:
    stream = BytesIO()
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        '<w:p><w:r><w:t>First</w:t></w:r></w:p>'
        '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'
        '<w:p><w:r><w:t>Last</w:t></w:r></w:p></w:body></w:document>'
    )
    with ZipFile(stream, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", xml)
    source = stream.getvalue()
    text = extract_docx_text_regions(source).regions[0].text
    start = text.index("Last")
    assert correction_anchor(source, {
        "region": "word/document.xml", "literal": "Last",
        "offsets": {"start": start, "end": start + len("Last")},
    }) == 2
