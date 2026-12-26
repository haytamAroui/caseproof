"""Recognize *non-story* Word template parts, not arbitrary XML by filename.

The seven SHA-256 receipts are for uncompressed XML bytes from python-docx
1.2.0's reviewed default template. They bind each part to its complete XML
tree (including its root), not to a document or a scanned verdict. A custom
or future template is not trusted just because it has the same root. The
structural fallback accepts only known formatting/configuration markup; an
unrecognized part remains in the ordinary unsupported-region inventory.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from io import BytesIO
from pathlib import PurePosixPath
from posixpath import normpath
from re import fullmatch
from urllib.parse import unquote
from xml.etree.ElementTree import Element
from zipfile import BadZipFile, ZipFile

from infrastructure.parsers.safe_docx_xml import parse_docx_xml

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_CT = "{http://schemas.openxmlformats.org/package/2006/content-types}"
_ROLE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml."


@dataclass(frozen=True)
class _Part:
    mime: str
    role: str
    root: str
    reviewed_digest: str


_PARTS = {
    "word/styles.xml": _Part(_MIME + "styles+xml", _ROLE + "styles", _W + "styles",
        "02d71a68ddb92c055e84526d6a9e45700be3872781ababf759241694bc30e384"),
    "word/stylesWithEffects.xml": _Part("application/vnd.ms-word.stylesWithEffects+xml",
        "http://schemas.microsoft.com/office/2007/relationships/stylesWithEffects", _W + "styles",
        "463ae0928cf0d84775dbf8cf18d6c3029f6707c81bf590f6d6dd8757a5e93f15"),
    "word/settings.xml": _Part(_MIME + "settings+xml", _ROLE + "settings", _W + "settings",
        "51a0d348fe85965c66e4748a03c3c0d055d78455514f03cb121c334af7d73689"),
    "word/webSettings.xml": _Part(_MIME + "webSettings+xml", _ROLE + "webSettings", _W + "webSettings",
        "349d36de7434d09f86987ff671d8814964a0588c1e630c06e562cda7e75e9f95"),
    "word/fontTable.xml": _Part(_MIME + "fontTable+xml", _ROLE + "fontTable", _W + "fonts",
        "79385fb7f60247507ecaffc292e9ebd52ea0657b8634f629ba6fccc54011d6bb"),
    "word/theme/theme1.xml": _Part("application/vnd.openxmlformats-officedocument.theme+xml",
        _ROLE + "theme", _A + "theme",
        "e3a8ab7db9ca7afca56f5f2820a56e8b660016c647773555b060b0a02ac76941"),
    "word/numbering.xml": _Part(_MIME + "numbering+xml", _ROLE + "numbering", _W + "numbering",
        "70976f19cbcd896e51890859fe6ecb3467a5a7ad0c040160fedc5a1993cb09ce"),
}
_STYLE_PARTS = {"word/styles.xml", "word/stylesWithEffects.xml"}
_HIDE = {_W + key for key in ("vanish", "webHidden", "specVanish")}
_STYLE_REFS = {_W + key for key in ("pStyle", "rStyle", "tblStyle")}


# Three serialized default XML parts differ bytewise from the bundled OOXML
# template (namespace/serializer differences). These pin the grammar input.
_RESOURCE_DIGESTS = {
    "word/styles.xml": "09e350b95e121e7b63841485a6adacf2facd496c189297b2dba634bbb2898a88",
    "word/settings.xml": "31522d2d3c366aec5714c921ce556b4838ca7faa33fa795a66dc32575c710b27",
    "word/numbering.xml": "ca605d64e9ba232fd8ff401d700669f7b5c4351865b1c16b91fd5a4aac9be249",
}


@dataclass(frozen=True)
class _Rules:
    edges: frozenset[tuple[str, str]]
    attributes: frozenset[tuple[str, frozenset[str]]]


@lru_cache(maxsize=7)
def _reference_rules(name: str) -> _Rules | None:
    """Immutable schema constants only. Never cache input XML, hashes or verdicts."""
    spec = _PARTS[name]
    try:
        # Fixed package resource only; no document name/URL can select a file.
        template = files("docx").joinpath("templates/default.docx")
        with template.open("rb") as src:
            buf = src.read(1_000_001)
        if len(buf) > 1_000_000:
            return None
        with ZipFile(BytesIO(buf)) as z:
            xml = _read(z, name, 1_000_000)
        if sha256(xml).hexdigest() != _RESOURCE_DIGESTS.get(name, spec.reviewed_digest):
            return None
        root = parse_docx_xml(xml)
        if root.tag != spec.root:
            return None
        edges = frozenset((e.tag, ch.tag) for e in root.iter() for ch in e)
        attrs = frozenset((e.tag, frozenset(e.attrib)) for e in root.iter())
        return _Rules(edges, attrs)
    except (OSError, KeyError, ImportError, ValueError, BadZipFile):
        return None  # unavailable/different reference -> no exemption


def _configuration_only(root: Element, name: str) -> bool:
    """Recognize technical/configuration structures without interpreting prose.

    Shapes are QName pairs and *exact* local attribute signatures, not names
    stripped of namespace. Elements never present in the trusted reference
    (including sdt/field/drawing/alternate-content/hidden markup), arbitrary
    text nodes, or custom numbering formats must not silently disappear.
    """
    rules = _reference_rules(name)
    if rules is None:
        return False
    style_ids: set[str] = set()
    for node in root.iter():
        if ((node.text or "").strip() or (node.tail or "").strip() or
                (node.tag, frozenset(node.attrib)) not in rules.attributes or
                any((node.tag, child.tag) not in rules.edges for child in node)):
            return False
        if node.tag in _HIDE:
            return False
        if node.tag == _W + "style":
            ident = node.get(_W + "styleId")
            if not ident or ident in style_ids:
                return False
            style_ids.add(ident)
        if node.tag == _W + "lvl":
            fmt, text = node.findall(_W + "numFmt"), node.findall(_W + "lvlText")
            if len(fmt) != 1 or len(text) != 1:
                return False
            kind, label = fmt[0].get(_W + "val"), text[0].get(_W + "val", "")
            # Non-template numbered/bulleted lists may have generated prose;
            # only ordinary decimal placeholders and a few neutral bullets.
            if not ((kind == "decimal" and fullmatch(r"%[1-9](?:\.%[1-9])*[.)]?", label))
                    or (kind == "bullet" and label in {"•", "·", "\uf0b7"})):
                return False
    return True


def _on(node: Element) -> bool:
    return node.get(_W + "val", "true").strip().casefold() not in {"0", "false", "off"}


@dataclass(frozen=True)
class WordMetadata:
    excluded: frozenset[str] = frozenset()
    hidden_styles: frozenset[str] = frozenset()
    uncertain_visibility: bool = False
    missing: frozenset[str] = frozenset()
    numbered_styles: frozenset[str] = frozenset()
    default_numbering: bool = False
    package_issue: str | None = None
    unbound_stories: frozenset[str] = frozenset()
    missing_story_reference: bool = False

    def hides(self, node: Element) -> bool:
        return node.tag in _STYLE_REFS and node.get(_W + "val") in self.hidden_styles


def _style_visibility(root: Element) -> tuple[set[str], bool]:
    """Conservative transitive closure over paragraph, run and linked styles.

    Do not implement Word's toggle/override cascade: a potentially hidden
    definition wins. A hidden default or unowned property has unknown scope.
    """
    hides = {n for n in root.iter() if n.tag in _HIDE and _on(n)}
    if not hides:
        return set(), False
    hidden: set[str] = set()
    seen: set[str] = set()
    defaults: set[str] = set()
    dependent: dict[str, set[str]] = defaultdict(set)
    styles = root.findall(_W + "style")
    if len(styles) != sum(1 for _ in root.iter(_W + "style")):
        return set(), True
    for style in styles:
        ident = style.get(_W + "styleId", "")
        if not ident or ident in seen:
            return set(), True
        seen.add(ident)
        if style.get(_W + "default", "").casefold() in {"true", "1", "on"}:
            defaults.add(ident)
        for tag in ("basedOn", "link"):
            for parent in style.findall(_W + tag):
                dependent[parent.get(_W + "val", "")].add(ident)
        own = hides.intersection(style.iter())
        if own:
            hidden.add(ident)
            hides.difference_update(own)
    if hides:
        return set(), True
    queue = deque(hidden)
    while queue:
        for child in dependent[queue.popleft()] - hidden:
            hidden.add(child)
            queue.append(child)
    return hidden, bool(defaults & hidden)


# IDs known to bind to numbering in the reviewed python-docx default styles.
_STOCK_NUMBERED_STYLES = frozenset({"ListBullet", "ListBullet2", "ListBullet3",
                                    "ListNumber", "ListNumber2", "ListNumber3"})


def _numbered_styles(root: Element) -> tuple[set[str], bool]:
    """Track list labels generated by Word, including style inheritance."""
    direct: set[str] = set()
    default_refs: set[str] = set()
    parents: dict[str, set[str]] = defaultdict(set)
    for style in root.findall(_W + "style"):
        ident = style.get(_W + "styleId", "")
        if any(n.get(_W + "val") != "0" for n in style.iter(_W + "numId")):
            direct.add(ident)
        for tag in ("basedOn", "link"):
            for parent in style.findall(_W + tag):
                parents[parent.get(_W + "val", "")].add(ident)
        if style.get(_W + "default", "").casefold() in {"true", "1", "on"}:
            default_refs.add(ident)
    q = deque(direct)
    while q:
        for child in parents[q.popleft()] - direct:
            direct.add(child)
            q.append(child)
    return direct, bool(direct & default_refs or root.find(".//" + _W + "docDefaults//" + _W + "numId") is not None)


def _path_key(s: str) -> str:
    """Only for detecting conflicting spellings; never open a normalized path."""
    return normpath(unquote(s).replace("\\", "/")).casefold()


def _read(archive: ZipFile, name: str, limit: int) -> bytes:
    info = archive.getinfo(name)
    if info.file_size > limit:
        raise ValueError("metadata XML part exceeds budget")
    return archive.read(info)


def _rels_ok(root: Element) -> bool:
    ids = [r.get("Id") for r in root]
    return (root.tag == _REL + "Relationships" and all(r.tag == _REL + "Relationship" for r in root)
            and all(ids) and len(set(ids)) == len(ids))


def _bound(rels: Element, owner: str, role: str, target: str) -> bool:
    expected = str(PurePosixPath(owner) / target)
    rows = [r for r in rels if r.get("Type") == role or
            _path_key("/" + str(PurePosixPath(owner) / r.get("Target", ""))) == _path_key("/" + expected) or
            _path_key(r.get("Target", "")) == _path_key("/" + expected)]
    return (len(rows) == 1 and rows[0].get("Type") == role and
            rows[0].get("Target") in {target, "/" + expected} and
            rows[0].get("TargetMode", "Internal") == "Internal")


_DOCREL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_REF_TAGS = {_W + key + "Reference": key for key in ("header", "footer", "footnote", "endnote")}
_OPAQUE = {_W + key for key in ("sdt", "subDoc", "contentPart", "txbxContent", "drawing", "altChunk",
                                "ins", "del", "moveFrom", "moveTo", "sectPrChange", "pPrChange", "rPrChange")}


def _auxiliary(archive: ZipFile, names: set[str], ct: Element, rels: Element,
               limit: int) -> tuple[frozenset[str], bool]:
    """An XML file in the ZIP is not necessarily a story the document uses."""
    # Read the bounded main XML, even with no registered auxiliary files:
    # unresolved IDs in the document cannot disappear from the inventory.
    main = parse_docx_xml(_read(archive, "word/document.xml", limit))
    refs: dict[str, set[str]] = defaultdict(set)
    pending = [(main, "")]
    while pending:
        node, parent = pending.pop()
        if not node.tag.startswith(_W) or node.tag in _OPAQUE:
            continue
        if node.tag in _REF_TAGS:
            k = _REF_TAGS[node.tag]
            if k in {"header", "footer"} and parent == _W + "sectPr":
                refs[k].add(node.get(_DOCREL_ID, ""))
            elif k in {"footnote", "endnote"} and parent == _W + "r":
                refs[k].add(node.get(_W + "id", ""))
        pending.extend((ch, node.tag) for ch in node)
    by_target: dict[str, list[Element]] = defaultdict(list)
    by_part: dict[str, list[Element]] = defaultdict(list)
    for rel in rels:
        target = rel.get("Target", "")
        key = _path_key(target if target.startswith("/") else "/word/" + target)
        by_target[key].append(rel)
    for row in ct:
        if row.tag == _CT + "Override":
            by_part[_path_key(row.get("PartName", ""))].append(row)
    unused: set[str] = set()
    resolved: dict[str, set[str]] = defaultdict(set)
    for name in names:
        match = fullmatch(r"word/(?:(header|footer)[0-9]+|(footnote|endnote)s)\.xml", name)
        if not match:
            continue
        k = match[1] or match[2]
        role = k if match[1] else k + "s"
        key = _path_key("/" + name)
        overrides, links = by_part[key], by_target[key]
        if (len(overrides) != 1 or overrides[0].get("PartName") != "/" + name
                or overrides[0].get("ContentType") != _MIME + role + "+xml"
                or len(links) != 1 or links[0].get("Type") != _ROLE + role
                or links[0].get("Target") not in {name.removeprefix("word/"), "/" + name}
                or links[0].get("TargetMode", "Internal") != "Internal"):
            unused.add(name)
            continue
        if match[1]:
            rel_id = links[0].get("Id", "")
            if rel_id not in refs[k]:
                unused.add(name)
            else:
                resolved[k].add(rel_id)
            continue
        # Reject the entire notes story rather than publishing orphaned note
        # text or guessing which same-ID note was filed.
        note_root = parse_docx_xml(_read(archive, name, limit))
        ids: set[str] = set()
        bad = note_root.tag != _W + role
        for n in note_root:
            ident = n.get(_W + "id", "")
            if n.tag != _W + k or not ident:
                bad = True
            if n.get(_W + "type", "normal") in {"separator", "continuationSeparator"}:
                if any((e.text or "").strip() for e in n.iter()):
                    bad = True
                continue
            if ident in ids or ident not in refs[k] or n.get(_W + "type", "normal") != "normal":
                bad = True
            ids.add(ident)
        if bad:
            unused.add(name)
        else:
            resolved[k].update(ids)
    return frozenset(unused), any(ids - resolved[k] for k, ids in refs.items())


def inspect_word_metadata(archive: ZipFile, limit: int) -> WordMetadata:
    names = set(archive.namelist())
    parts = names & _PARTS.keys()
    if len({_path_key(n) for n in names}) != len(names):
        return WordMetadata(package_issue="AMBIGUOUS_PACKAGE_PATH")
    ct = parse_docx_xml(_read(archive, "[Content_Types].xml", limit))
    owner_path = "_rels/.rels"
    rels_path = "word/_rels/document.xml.rels"
    # Preserve the explicitly minimal, relationship-free input used by the
    # offline reader. It cannot conceal an alternate OPC entry point.
    if (ct.tag == "Types" and not ct.attrib and not len(ct) and not (ct.text or "").strip()
            and not any(n.endswith(".rels") for n in names)
            and all(n == "[Content_Types].xml" or n.startswith("word/") for n in names)):
        return WordMetadata(uncertain_visibility=bool(parts & _STYLE_PARTS))
    if owner_path not in names:
        # Legacy measurement fixtures use a namespaced main declaration but no
        # relationship file. Inventory omission markers can still be counted;
        # that is not authority to return any text from an unbound main part.
        legacy = (not parts and not any(n.endswith(".rels") for n in names)
                  and all(n == "[Content_Types].xml" or n.startswith("word/") for n in names)
                  and ct.tag == _CT + "Types")
        return WordMetadata(package_issue="LEGACY_MAIN_UNBOUND" if legacy else "MAIN_BINDING_UNRESOLVED")
    if ct.tag != _CT + "Types":
        return WordMetadata(package_issue="MAIN_BINDING_UNRESOLVED")
    owner = parse_docx_xml(_read(archive, owner_path, limit))
    if not _rels_ok(owner) or not _bound(owner, "", _ROLE + "officeDocument", "word/document.xml"):
        return WordMetadata(package_issue="MAIN_BINDING_UNRESOLVED")
    if rels_path in names:
        rels = parse_docx_xml(_read(archive, rels_path, limit))
        if not _rels_ok(rels):
            return WordMetadata(package_issue="MAIN_BINDING_UNRESOLVED")
    else:
        rels = Element(_REL + "Relationships")  # legal if there are no dependent parts
    main_overrides = [row for row in ct if row.tag == _CT + "Override"
                      and _path_key(row.get("PartName", "")) == "/word/document.xml"]
    if (len(main_overrides) != 1 or main_overrides[0].get("PartName") != "/word/document.xml"
            or main_overrides[0].get("ContentType") != _MIME + "document.main+xml"):
        return WordMetadata(package_issue="MAIN_BINDING_UNRESOLVED")
    # A missing/differently located declared part must not turn a broken
    # package into a clean one just because there is no file to inventory.
    missing = {name for name, spec in _PARTS.items() if name not in names and (
        any(row.get("Type") == spec.role for row in rels)
        or any(_path_key(row.get("PartName", "")) == _path_key("/" + name) for row in ct))}
    excluded: set[str] = set()
    hidden: set[str] = set()
    numbered: set[str] = set()
    default_numbering = False
    uncertain = bool(missing & _STYLE_PARTS)
    for name in sorted(parts):
        part = _PARTS[name]
        overrides = [c for c in ct if c.tag == _CT + "Override"
                     and _path_key(c.get("PartName", "")) == _path_key("/" + name)]
        declared = (len(overrides) == 1 and overrides[0].get("PartName") == "/" + name
                    and overrides[0].get("ContentType") == part.mime)
        if not declared or not _bound(rels, "word", part.role, name.removeprefix("word/")):
            uncertain |= name in _STYLE_PARTS
            continue
        xml = _read(archive, name, limit)
        # Exact byte equality to a separately inspected template part proves
        # its root and contents without constructing a 10k-node styles tree.
        if sha256(xml).hexdigest() == part.reviewed_digest:
            excluded.add(name)
            if name in _STYLE_PARTS or name == "word/numbering.xml":
                numbered.update(_STOCK_NUMBERED_STYLES)
            continue
        root = parse_docx_xml(xml)
        if root.tag != part.root:
            uncertain |= name in _STYLE_PARTS
            continue
        if name in _STYLE_PARTS:
            style_ids, default = _numbered_styles(root)
            numbered.update(style_ids)
            default_numbering |= default
        if name == "word/numbering.xml":
            numbered.update(n.get(_W + "val", "") for n in root.iter(_W + "pStyle"))
        if _configuration_only(root, name):
            excluded.add(name)
            continue
        if name in _STYLE_PARTS:
            ids, unknown = _style_visibility(root)
            hidden.update(ids)
            uncertain |= unknown
        # Other non-default layouts, generated numbering text and unfamiliar
        # markup are never excused solely by a matching name/MIME/XML root.
    unbound, missing_ref = _auxiliary(archive, names, ct, rels, limit)
    return WordMetadata(frozenset(excluded), frozenset(hidden), uncertain,
                        frozenset(missing), frozenset(numbered), default_numbering,
                        unbound_stories=unbound, missing_story_reference=missing_ref)
