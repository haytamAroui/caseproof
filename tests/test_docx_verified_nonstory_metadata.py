"""A template receipt is not a story, proof of legal recall, or a verdict."""
from io import BytesIO
from typing import Any
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document
from docx.enum.style import WD_STYLE_TYPE

from infrastructure.parsers.docx_package_metadata import _PARTS
from infrastructure.parsers.docx_region_inventory import WORD_NS, inventory_docx_regions
from infrastructure.parsers.docx_text_regions import extract_docx_text_regions
from infrastructure.parsers.safe_docx_xml import parse_docx_xml

W = WORD_NS
CT = "[Content_Types].xml"
RELS = "word/_rels/document.xml.rels"


def save(d: Any) -> bytes:
    buf = BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def template() -> dict[str, bytes]:
    d = Document()
    d.add_paragraph("art. 8.5 C. civ.")
    with ZipFile(BytesIO(save(d))) as z:
        return {name: z.read(name) for name in z.namelist()}


def package(parts: dict[str, bytes]) -> bytes:
    buf = BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as z:
        for name, value in parts.items():
            z.writestr(name, value)
    return buf.getvalue()


def test_reviewed_template_records_all_seven_metadata_parts_and_their_roots(template):
    assert len(_PARTS) == 7
    for name, spec in _PARTS.items():
        assert parse_docx_xml(template[name]).tag == spec.root
    actual = extract_docx_text_regions(package(template), include_paragraphs=True)
    assert actual.coverage_complete
    assert actual.unscanned_parts == ()
    assert actual.manifest["non_story_metadata_parts"] == sorted(_PARTS)
    assert actual.manifest["regions_scanned"] == 1
    assert actual.manifest["reference_recall_measured"] is False
    assert actual.regions[0].text == "art. 8.5 C. civ."
    assert actual.regions[0].paragraph_spans == ((1, 0, 16),)


@pytest.mark.parametrize("part", _PARTS)
def test_xml_with_story_content_is_not_excused_by_correct_binding_and_root(template, part):
    root = parse_docx_xml(template[part])
    ET.SubElement(ET.SubElement(root, W + "p"), W + "t").text = "art. 848 C. jud."
    r = extract_docx_text_regions(package({**template, part: ET.tostring(root)}))
    assert not r.coverage_complete
    assert part in r.unscanned_parts
    assert all("848" not in region.text for region in r.regions)


@pytest.mark.parametrize("mut", ("absent-mime", "wrong-mime", "duplicate-mime", "wrong-role", "wrong-target",
                                 "wrong-mode", "duplicate-role", "conflicting-target", "wrong-owner", "wrong-root"))
def test_name_alone_does_not_make_a_nonstory_receipt(template, mut):
    parts = dict(template)
    name = "word/settings.xml"
    ct, rel = map(parse_docx_xml, (parts[CT], parts[RELS]))
    ov = next(x for x in ct if x.get("PartName") == "/" + name)
    bind = next(x for x in rel if x.get("Target") == "settings.xml")
    if mut == "absent-mime":
        ct.remove(ov)
    elif mut == "wrong-mime":
        ov.set("ContentType", "application/xml")
    elif mut == "duplicate-mime":
        ct.append(ET.fromstring(ET.tostring(ov)))
    elif mut == "wrong-role":
        bind.set("Type", "http://example.invalid/looks-like/settings")
    elif mut == "wrong-target":
        bind.set("Target", "../word/set%74ings.xml")
    elif mut == "wrong-mode":
        bind.set("TargetMode", "External")
    elif mut in ("duplicate-role", "conflicting-target"):
        alt = ET.fromstring(ET.tostring(bind))
        alt.set("Id", "uniqueId")
        if mut == "conflicting-target":
            alt.set("Type", "http://example.invalid/another")
            alt.set("Target", "./%73ettings.xml")
        rel.append(alt)
    elif mut == "wrong-owner":
        owner = parse_docx_xml(parts["_rels/.rels"])
        next(x for x in owner if x.get("Target") == "word/document.xml").set("Target", "x.xml")
        parts["_rels/.rels"] = ET.tostring(owner)
    elif mut == "wrong-root":
        parts[name] = b"<notSettings/>"
    parts[CT], parts[RELS] = ET.tostring(ct), ET.tostring(rel)
    actual = extract_docx_text_regions(package(parts))
    assert not actual.coverage_complete
    if mut == "wrong-owner":
        assert actual.manifest["coverage_unknown"] and not actual.regions
    else:
        assert name in actual.unscanned_parts


@pytest.mark.parametrize("part", (CT, RELS, "word/fontTable.xml"))
def test_broken_metadata_xml_is_never_certified(template, part):
    source = dict(template)
    source[part] = b"<invalid"
    r = extract_docx_text_regions(package(source))
    assert not r.coverage_complete
    assert r.regions == ()


def test_generated_label_is_not_filed_body_text(template):
    name = "word/numbering.xml"
    tree = parse_docx_xml(template[name])
    next(tree.iter(W + "lvlText")).set(W + "val", "article 848 C. jud.")
    r = extract_docx_text_regions(package({**template, name: ET.tostring(tree)}))
    assert not r.coverage_complete and name in r.unscanned_parts
    assert r.regions[0].text == "art. 8.5 C. civ."


def test_hidden_style_inheritance_does_not_leak_citations_and_does_not_lose_visible_text():
    d = Document()
    d.add_paragraph("Visible article 8.5")
    for mode in ("run", "paragraph"):
        typ = WD_STYLE_TYPE.CHARACTER if mode == "run" else WD_STYLE_TYPE.PARAGRAPH
        parent = d.styles.add_style("parent" + mode, typ)
        parent.font.hidden = True
        derived = d.styles.add_style("derived" + mode, typ)
        derived.base_style = parent
        if mode == "run":
            d.add_paragraph().add_run("Hidden article 8.8", style=derived)
        else:
            d.add_paragraph("Hidden article 8.9", style=derived)
    result = extract_docx_text_regions(save(d))
    assert not result.coverage_complete
    assert "word/document.xml#hidden" in result.unscanned_parts
    assert result.regions[0].text == "Visible article 8.5"


def test_hidden_default_causes_visible_story_to_remain_unexamined(template):
    root = parse_docx_xml(template["word/styles.xml"])
    props = root.find("./" + W + "docDefaults/" + W + "rPrDefault/" + W + "rPr")
    ET.SubElement(props, W + "vanish")
    r = extract_docx_text_regions(package({**template, "word/styles.xml": ET.tostring(root)}))
    assert not r.coverage_complete and r.regions == ()
    assert "word/document.xml" in r.unscanned_parts


@pytest.mark.parametrize("name", ("word/glossary/document.xml", "word/newPurpose.xml", "word/comments.xml"))
def test_real_template_still_abstains_for_unscanned_parts(template, name):
    payload = package({**template, name: f'<w:p xmlns:w="{W[1:-1]}"/>'.encode()})
    assert not extract_docx_text_regions(payload).coverage_complete
    assert name in extract_docx_text_regions(payload).unscanned_parts


def test_running_another_revision_does_not_reuse_the_previous_coverage(template):
    regular = package(template)
    broken = package({**template, "word/settings.xml": b"<invalid/>"})
    assert not inventory_docx_regions(regular).coverage_unknown
    assert extract_docx_text_regions(regular).coverage_complete
    assert not extract_docx_text_regions(broken).coverage_complete
    assert extract_docx_text_regions(regular).coverage_complete


def test_unrecognized_lookalike_parts_are_not_admitted_as_headers(template):
    for name in ("word/headerCatalog.xml", "word/extra.XML"):
        result = extract_docx_text_regions(package({**template, name: b"<root/>"}))
        assert not result.coverage_complete
        assert name in result.unscanned_parts


def test_wrong_story_root_remains_unprocessed(template):
    result = extract_docx_text_regions(package({**template, "word/header1.xml": b"<root/>"}))
    assert not result.coverage_complete and "word/header1.xml" in result.unscanned_parts


def test_visible_following_paragraph_keeps_its_physical_ordinal():
    d = Document()
    d.add_paragraph("Visible first")
    style = d.styles.add_style("unseen", WD_STYLE_TYPE.PARAGRAPH)
    style.font.hidden = True
    d.add_paragraph("Invisible", style=style)
    d.add_paragraph("Visible third")
    r = extract_docx_text_regions(save(d), include_paragraphs=True)
    assert r.regions[0].text == "Visible first\nVisible third"
    assert [row[0] for row in r.regions[0].paragraph_spans] == [1, 3]
    assert r.paragraphs_encountered == 3 and not r.coverage_complete


def test_removed_declared_styles_are_not_reclassified_as_plain_body(template):
    parts = dict(template)
    del parts["word/styles.xml"]
    actual = extract_docx_text_regions(package(parts))
    assert not actual.coverage_complete and not actual.regions
    assert "word/styles.xml" in actual.unscanned_parts


def test_removed_declared_settings_are_reported_but_unaffected_text_remains(template):
    parts = dict(template)
    del parts["word/settings.xml"]
    actual = extract_docx_text_regions(package(parts))
    assert not actual.coverage_complete and actual.regions[0].text == "art. 8.5 C. civ."
    assert "word/settings.xml" in actual.unscanned_parts


def test_main_mime_is_not_inferred_from_its_filename(template):
    parts = dict(template)
    ct = parse_docx_xml(parts[CT])
    next(x for x in ct if x.get("PartName") == "/word/document.xml").set("ContentType", "application/xml")
    parts[CT] = ET.tostring(ct)
    actual = extract_docx_text_regions(package(parts))
    assert not actual.coverage_complete and not actual.regions
    assert actual.manifest["coverage_unknown"] and actual.manifest["reason"] == "MAIN_BINDING_UNRESOLVED"


def test_nonstock_safely_formatted_docx_is_accepted_without_any_stock_part_bytes(template):
    # Re-serialize all seven parts (prefix spelling no longer matches), then
    # change non-content settings, font metadata and theme. Not a hash-only
    # allowlist: each XML tree must pass the positive structural checks.
    parts = dict(template)
    for name in _PARTS:
        root = parse_docx_xml(parts[name])
        if name.endswith("/fontTable.xml"):
            root.find(W + "font").set(W + "name", "Fictional Serif")
        if name.endswith("/settings.xml"):
            root.find(W + "defaultTabStop").set(W + "val", "500")
        if name.endswith("/theme1.xml"):
            root.set("name", "Cabinet Theme")
        parts[name] = ET.tostring(root, encoding="utf-8")
        assert parts[name] != template[name]
    actual = extract_docx_text_regions(package(parts))
    assert actual.coverage_complete and not actual.unscanned_parts
    assert actual.manifest["non_story_metadata_parts"] == sorted(_PARTS)


def test_user_defined_plain_character_style_and_text_are_not_mistaken_for_unscanned_story():
    d = Document()
    style = d.styles.add_style("CabinetReference", WD_STYLE_TYPE.CHARACTER)
    style.font.italic = True
    d.add_paragraph().add_run("art. 848 C. jud.", style=style)
    r = extract_docx_text_regions(save(d))
    assert r.coverage_complete and r.regions[0].text == "art. 848 C. jud."


@pytest.mark.parametrize("change", ["text", "foreign", "bad-parent", "attribute", "unsupported"])
def test_correct_root_cannot_hide_unknown_content_in_structural_fallback(template, change):
    name = "word/settings.xml"
    root = parse_docx_xml(template[name])
    if change == "text":
        root.find(W + "zoom").text = "art. 848 C. jud."
    elif change == "foreign":
        ET.SubElement(root, "{urn:lookalike}zoom")
    elif change == "bad-parent":
        # Both elements exist in the known vocabulary, but not nested.
        ET.SubElement(root.find(W + "zoom"), W + "rsids")
    elif change == "attribute":
        root.find(W + "zoom").set("{urn:unknown}story", "art. 848")
    else:
        ET.SubElement(root, W + "altChunk")
    r = extract_docx_text_regions(package({**template, name: ET.tostring(root)}))
    assert not r.coverage_complete and name in r.unscanned_parts


def test_standard_list_paragraph_does_not_certify_an_unextracted_generated_label():
    d = Document()
    d.add_paragraph("Legal citation in a list", style="List Number")
    r = extract_docx_text_regions(save(d))
    assert not r.coverage_complete
    assert "word/document.xml#numbering" in r.unscanned_parts
    assert r.regions[0].text == "Legal citation in a list"


def test_numbered_paragraph_style_inheritance_is_partial():
    d = Document()
    s = d.styles.add_style("Cabinet-numbered", WD_STYLE_TYPE.PARAGRAPH)
    s.base_style = d.styles["List Number"]
    d.add_paragraph("Unnumbered transcript", style=s)
    r = extract_docx_text_regions(save(d))
    assert not r.coverage_complete
    assert "word/document.xml#numbering" in r.unscanned_parts


def test_alternate_renderings_neither_duplicate_legal_citations_nor_count_as_covered(template):
    root = parse_docx_xml(template["word/document.xml"])
    body = root.find(W + "body")
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    alt = ET.SubElement(body, mc + "AlternateContent")
    for tag, text in (("Choice", "Article 37"), ("Fallback", "Article 38")):
        branch = ET.SubElement(alt, mc + tag)
        ET.SubElement(ET.SubElement(ET.SubElement(branch, W + "p"), W + "r"), W + "t").text = text
    r = extract_docx_text_regions(package({**template, "word/document.xml": ET.tostring(root)}))
    assert not r.coverage_complete and "word/document.xml#markup" in r.unscanned_parts
    assert r.regions[0].text == "art. 8.5 C. civ."


@pytest.mark.parametrize("kind", ["foreign-text", "foreign-wrapper", "foreign-attribute-only"])
def test_foreign_content_is_not_coerced_to_word_text(template, kind):
    root = parse_docx_xml(template["word/document.xml"])
    p = ET.SubElement(root.find(W + "body"), W + "p")
    extension = ET.SubElement(p, "{urn:custom-cabinet}extension")
    if kind == "foreign-wrapper":
        ET.SubElement(ET.SubElement(extension, W + "r"), W + "t").text = "article 42"
    elif kind == "foreign-text":
        extension.text = "article 42"
    else:
        extension.set("format-version", "1")
    r = extract_docx_text_regions(package({**template, "word/document.xml": ET.tostring(root)}))
    assert r.coverage_complete is (kind == "foreign-attribute-only")
    assert r.regions[0].text == "art. 8.5 C. civ."


@pytest.mark.parametrize(("tag", "separator"), [("tab", "\t"), ("br", "\n"), ("cr", "\n"),
                                               ("noBreakHyphen", None), ("sym", None),
                                               ("softHyphen", None), ("ptab", None)])
def test_inline_controls_cannot_fabricate_article_85(template, tag, separator):
    parts = dict(template)
    root = parse_docx_xml(parts["word/document.xml"])
    p = ET.SubElement(root.find(W + "body"), W + "p")
    run = ET.SubElement(p, W + "r")
    ET.SubElement(run, W + "t").text = "art. 8"
    ET.SubElement(run, W + tag)
    ET.SubElement(run, W + "t").text = "5 C. civ."
    parts["word/document.xml"] = ET.tostring(root)
    raw = package(parts)
    result = extract_docx_text_regions(raw)
    actual = result.regions[0].text
    assert "art. 85" not in actual
    # Smoke the actual discovery adapter, not an independent regex oracle.
    from application.litigation.dossier_legal_check import build_dossier_legal_check
    from apps.api.dossier_legal_discovery import _locations

    by_part = {r.part: r.text for r in result.regions}
    report = {"legal_check": build_dossier_legal_check(by_part, None)}
    locations, _ = _locations(report, raw, catalog=True)
    assert all(loc.anchor.article != "85" for loc in locations)
    if separator is None:
        assert actual == "art. 8.5 C. civ." and not result.coverage_complete
        assert "word/document.xml#markup" in result.unscanned_parts
    else:
        assert actual.endswith("art. 8" + separator + "5 C. civ.")
        assert result.coverage_complete


@pytest.mark.parametrize("conditional", ["sdt", "subDoc", "contentPart"])
def test_conditional_container_never_emits_cached_text_as_a_certain_citation(template, conditional):
    parts = dict(template)
    root = parse_docx_xml(parts["word/document.xml"])
    block = ET.SubElement(root.find(W + "body"), W + conditional)
    p = ET.SubElement(ET.SubElement(block, W + "sdtContent"), W + "p")
    ET.SubElement(ET.SubElement(p, W + "r"), W + "t").text = "stale article 37"
    parts["word/document.xml"] = ET.tostring(root)
    r = extract_docx_text_regions(package(parts))
    assert not r.coverage_complete and r.regions[0].text == "art. 8.5 C. civ."


def test_real_opc_package_with_noncanonical_main_never_scans_a_decoy(template):
    # All optional metadata parts are absent. The package still has an
    # authoritative officeDocument relationship; a named decoy cannot win.
    parts = {k: v for k, v in template.items() if k not in _PARTS}
    owner = parse_docx_xml(parts["_rels/.rels"])
    main = next(r for r in owner if r.get("Target") == "word/document.xml")
    main.set("Target", "different.xml")
    parts["_rels/.rels"] = ET.tostring(owner)
    parts["different.xml"] = parts["word/document.xml"].replace(b"art. 8.5", b"art. 37")
    for rels_present in (True, False):
        variant = dict(parts)
        if not rels_present:
            del variant[RELS]
        result = extract_docx_text_regions(package(variant))
        assert not result.coverage_complete and result.regions == ()
        assert result.manifest["coverage_unknown"]


def test_suppressed_sdt_does_not_renumber_the_following_word_paragraph(template):
    root = parse_docx_xml(template["word/document.xml"])
    body = root.find(W + "body")
    block = ET.SubElement(body, W + "sdt")
    p = ET.SubElement(ET.SubElement(block, W + "sdtContent"), W + "p")
    ET.SubElement(ET.SubElement(p, W + "r"), W + "t").text = "unknown"
    p = ET.SubElement(body, W + "p")
    ET.SubElement(ET.SubElement(p, W + "r"), W + "t").text = "otherwise visible"
    r = extract_docx_text_regions(package({**template, "word/document.xml": ET.tostring(root)}),
                                  include_paragraphs=True)
    assert r.paragraphs_encountered == 3 and not r.coverage_complete
    assert [s[0] for s in r.regions[0].paragraph_spans] == [1, 3]


def test_real_header_requires_exact_opc_link_and_active_section_reference():
    d = Document()
    d.add_paragraph("art. 8.5 C. civ.")
    d.sections[0].header.paragraphs[0].text = "art. 37 C. civ."
    with ZipFile(BytesIO(save(d))) as z:
        pkg = {n: z.read(n) for n in z.namelist()}
    r = extract_docx_text_regions(package(pkg))
    assert r.coverage_complete
    assert {s.part: s.text for s in r.regions}["word/header1.xml"] == "art. 37 C. civ."
    main = parse_docx_xml(pkg["word/document.xml"])
    sect = next(main.iter(W + "sectPr"))
    sect.remove(sect.find(W + "headerReference"))
    pkg["word/document.xml"] = ET.tostring(main)
    r = extract_docx_text_regions(package(pkg))
    assert not r.coverage_complete and "word/header1.xml" in r.unscanned_parts
    assert all("37" not in s.text for s in r.regions)


def test_missing_referenced_footer_does_not_disappear_when_no_part_is_present():
    d = Document()
    d.add_paragraph("art. 8.5 C. civ.")
    d.sections[0].footer.paragraphs[0].text = "footer"
    with ZipFile(BytesIO(save(d))) as z:
        pkg = {n: z.read(n) for n in z.namelist() if n != "word/footer1.xml"}
    r = extract_docx_text_regions(package(pkg))
    assert not r.coverage_complete and "word/document.xml#missing-story" in r.unscanned_parts


def test_conflicting_package_path_aliases_do_not_select_a_source(template):
    r = extract_docx_text_regions(package({**template, "word/StyLes.xml": b"<alternate/>"}))
    assert not r.regions and not r.coverage_complete
    assert r.manifest["reason"] == "AMBIGUOUS_PACKAGE_PATH"


def test_separable_block_story_does_not_stitch_siblings_or_drop_paragraph(template):
    root = parse_docx_xml(template["word/document.xml"])
    body = root.find(W + "body")
    p = ET.SubElement(body, W + "p")
    ET.SubElement(ET.SubElement(p, W + "r"), W + "t").text = "art. 8"
    box = ET.SubElement(p, W + "txbxContent")
    bp = ET.SubElement(box, W + "p")
    ET.SubElement(ET.SubElement(bp, W + "r"), W + "t").text = "boxed 99"
    ET.SubElement(ET.SubElement(p, W + "r"), W + "t").text = "5 C. civ."
    p_after = ET.SubElement(body, W + "p")
    ET.SubElement(ET.SubElement(p_after, W + "r"), W + "t").text = "after"
    r = extract_docx_text_regions(package({**template, "word/document.xml": ET.tostring(root)}),
                                  include_paragraphs=True)
    assert not r.coverage_complete
    assert "word/document.xml#structured" in r.unscanned_parts
    text = r.regions[0].text
    assert "art. 85" not in text
    assert "boxed 99" not in text
    assert "art. 8\n5 C. civ." in text
    assert [s[0] for s in r.regions[0].paragraph_spans] == [1, 2, 4]
