"""Offline exhibit reference resolution and file-byte coverage. A coverage aid, NOT evidence review.

What it does: finds "Pièce n°" / "Stuk nr." references in the brief text, resolves each number
against a local bordereau, and reads the actual files to record SHA-256, size, PDF page count and
whether text can be read. What it never does: compare an exhibit's CONTENT to what the brief
says. Every resolved reference stays UNDETERMINED: located, content not compared.
Declared hashes are never trusted: they are only checked against the bytes read.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import tomllib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from application.litigation.corpus import CorpusError
from application.litigation.legal_references import LegalReferenceObservation
from application.litigation.rule_results import RuleStatus

BORDEREAU_FORMAT = "caseproof-bordereau-v1"
MAX_PIECES = 200
MAX_PIECE_BYTES = 30 * 1024 * 1024
_SUPPORTED = (".pdf", ".docx", ".txt")

R_LOCATED = "exhibit_located_by_number_bytes_read_content_not_compared"
R_ABSENT = "exhibit_number_absent_from_bordereau"
R_MISSING = "exhibit_listed_but_file_missing_check_impossible"
R_UNREADABLE = "exhibit_file_has_no_readable_text_check_impossible"
R_RANGE = "exhibit_range_endpoints_not_integers_not_expanded"
R_PAGE = "exhibit_page_reference_not_checked_pdf_page_vs_printed_number_unresolved"
from application.litigation.exhibit_page_location import (  # noqa: E402  (reason registry)
    R_AMBIGUOUS,
    R_NOT_FOUND,
    R_ON_CITED_PAGE,
    R_OTHER_PAGE,
    R_UNREADABLE as R_PAGE_UNREADABLE,
)

EXHIBIT_REASONS = frozenset({
    R_LOCATED, R_ABSENT, R_MISSING, R_UNREADABLE, R_RANGE, R_PAGE,
    R_ON_CITED_PAGE, R_OTHER_PAGE, R_NOT_FOUND, R_AMBIGUOUS, R_PAGE_UNREADABLE,
})

_HEAD = re.compile(
    r"(?i)\b(?P<word>pi[èe]ces?|stuk(?:ken)?)\s*(?:n(?:°|º|o|r|rs)s?\.?\s*|nummers?\s*|numéros?\s*)?(?=\d)")
_NUM = re.compile(r"\d+(?:\s?(?:bis|ter|quater))?[A-Za-z]?(?![\w])")
_SEP = re.compile(r"(?i)\s*(?P<sep>,|;|\bet\b|\ben\b|\bà\b|\btot en met\b|\bt/m\b|\btot\b|[-–])\s*(?=\d)")
# A brief names the page space it means: "p. 1", "PDF p. 1", "p. 1 du PDF", "blz. 2".
# The file word in front is part of the citation, not noise, so it is matched too.
_PAGE = re.compile(
    r"(?i)^[\s,;(]*(?:(?:pdf|fichier|bestand)\s*)?(?:pp?\.|pages?|blz\.?|pagina'?s?)\s*\d+"
)
_MONTH = re.compile(r"(?i)^\s*(?:janv|f[ée]vr|mars|avr|mai|juin|juil|ao[uû]t|sept|oct|nov|d[ée]c|januari|februari|maart|april|juni|juli|augustus|september|oktober|november|december)")
_RANGE_SEPS = {"à", "tot en met", "t/m", "tot", "-", "–"}


def load_exhibit_set(directory: Path, docx_text: Callable[[bytes], str] | None = None) -> dict[str, Any]:
    """Read bordereau.toml and the real files. Fail closed on any inconsistency; never trust declared hashes."""
    root = directory.resolve()
    manifest_path = root / "bordereau.toml"
    if not manifest_path.is_file():
        raise CorpusError("bordereau.toml required in the exhibit directory")
    data = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    if data.get("format") != BORDEREAU_FORMAT:
        raise CorpusError("unknown bordereau format")
    rows = data.get("piece", [])
    if not isinstance(rows, list) or not rows or len(rows) > MAX_PIECES:
        raise CorpusError(f"bordereau needs 1 to {MAX_PIECES} pieces")
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for row in rows:
        number = str(row.get("number", "")).strip()
        label, name = str(row.get("label", "")).strip(), str(row.get("file", "")).strip()
        if not number or not label or not name or number in seen:
            raise CorpusError("bordereau entry needs a unique number, a label and a file (ambiguous duplicate refused)")
        seen.add(number)
        path = (root / name)
        entry: dict[str, Any] = {"number": number, "label": label, "file": name, "language": row.get("language"),
                                 "present": False, "sha256": None, "size": None, "pages": None, "readable": None}
        if path.is_symlink() or root not in path.resolve().parents:
            raise CorpusError("exhibit file must be a regular file inside the exhibit directory")
        if path.is_file():
            raw = path.read_bytes()
            if len(raw) > MAX_PIECE_BYTES:
                raise CorpusError("exhibit file too large")
            digest = hashlib.sha256(raw).hexdigest()
            declared = row.get("declared_sha256")
            if declared is not None and str(declared).lower() != digest:
                raise CorpusError(f"declared hash does not match the file bytes for piece {number}")
            entry.update(present=True, sha256=digest, size=len(raw))
            entry["pages"], entry["readable"] = _inspect(name, raw, docx_text)
            # Bounded page text travels with the confirmed set so the cited-page
            # comparison replays from the manifest itself instead of re-reading files
            # the reviewer already confirmed.
            entry["page_texts"] = _page_texts(name, raw)
        out.append(entry)
    return {"format": BORDEREAU_FORMAT, "pieces": out, "set_sha256": _set_hash(out)}


def _inspect(name: str, raw: bytes, docx_text: Callable[[bytes], str] | None) -> tuple[int | None, bool | None]:
    suffix = Path(name).suffix.lower()
    try:
        if suffix == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(raw))
            pages = len(reader.pages)
            return pages, any((p.extract_text() or "").strip() for p in reader.pages[:50])
        if suffix == ".docx" and docx_text is not None:
            return None, bool(docx_text(raw).strip())
        if suffix == ".txt":
            return None, bool(raw.decode("utf-8", "replace").strip())
    except Exception:  # noqa: BLE001 - an unreadable file is a visible finding, not a crash
        return None, False
    return None, None


_MAX_PAGE_TEXT = 8_000
_MAX_PAGES = 20


def _page_texts(name: str, raw: bytes) -> list[str]:
    if not name.lower().endswith(".pdf"):
        return []
    from application.litigation.exhibit_page_location import pdf_page_texts

    return [page[:_MAX_PAGE_TEXT] for page in pdf_page_texts(raw)[:_MAX_PAGES]]


def _set_hash(pieces: Sequence[Mapping[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(list(pieces), sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def validate_manifest(exhibits: Mapping[str, Any]) -> list[dict[str, Any]]:
    pieces = exhibits.get("pieces")
    if exhibits.get("format") != BORDEREAU_FORMAT or not isinstance(pieces, list) or _set_hash(pieces) != exhibits.get("set_sha256"):
        raise CorpusError("exhibit manifest invalid or altered")
    return pieces


def find_references(text: str) -> list[dict[str, Any]]:
    """Every numbered exhibit mention: lists and integer ranges expanded to one entry per number."""
    found: list[dict[str, Any]] = []
    for head in _HEAD.finditer(text):
        word = head.group("word").lower()
        pos = head.end()
        tokens: list[tuple[str, int, int, str | None]] = []
        sep: str | None = None
        while True:
            m = _NUM.match(text, pos)
            if not m or (tokens and sep in {",", ";"} and (len(m.group(0)) > 3 or _MONTH.match(text[m.end():m.end() + 12]))):
                break
            tokens.append((m.group(0), m.start(), m.end(), sep))
            pos = m.end()
            s = _SEP.match(text, pos)
            if not s:
                break
            sep, pos = s.group("sep").lower(), s.end()
        # The cited page NUMBER matters: the location check compares it with the page
        # the quotation is actually on. A bare "there is a page reference" flag loses
        # exactly the fact the reviewer needs.
        _page_match = _PAGE.match(text[pos:pos + 40]) if tokens else None
        page = int(re.search(r"\d+", _page_match.group(0)).group()) if _page_match else None
        # Which page space did the brief name? Only an explicit PDF page can be compared
        # with a PDF page index. "p. 1" or "blz. 1" alone may be the printed page, which
        # is a different number, so it stays a page question rather than becoming an index.
        _explicit_pdf = bool(_page_match and re.match(r"(?i)^[\s,;(]*(?:pdf|fichier|bestand)\s", _page_match.group(0)))
        page_space = ("pdf" if _explicit_pdf else "unnamed") if _page_match else None
        for i, (num, a, b, via) in enumerate(tokens):
            nums, reason = [re.sub(r"\s+", "", num).lower()], None
            if via in _RANGE_SEPS and i > 0:
                lo, hi = tokens[i - 1][0], num
                if lo.isdigit() and hi.isdigit() and 0 < int(hi) - int(lo) <= MAX_PIECES:
                    nums = [str(k) for k in range(int(lo) + 1, int(hi) + 1)]
                else:
                    reason = R_RANGE
            for n in nums:
                found.append({"number": n, "start": a, "end": b, "word": "Stuk" if word.startswith("stuk") else "Pièce",
                              "page": page if (page and i == len(tokens) - 1) else None,
                              "page_space": page_space if (page and i == len(tokens) - 1) else None,
                              "reason": reason})
    return found


def exhibit_observations(text: str, exhibits: Mapping[str, Any], first_id: int) -> list[LegalReferenceObservation]:
    pieces = {str(p["number"]).lower(): p for p in validate_manifest(exhibits)}
    out: list[LegalReferenceObservation] = []
    n = first_id
    for ref in find_references(text):
        piece = pieces.get(ref["number"])
        quote = None
        if ref["reason"]:
            status, reason = RuleStatus.UNDETERMINED, ref["reason"]
        elif piece is None:
            status, reason = RuleStatus.UNVERIFIED, R_ABSENT
        else:
            quote = f"{piece['label']} · {piece['file']} · " + (f"SHA-256 {piece['sha256']}" if piece["present"] else "fichier absent")
            if not piece["present"]:
                status, reason = RuleStatus.UNDETERMINED, R_MISSING
            elif piece["readable"] is False:
                status, reason = RuleStatus.UNDETERMINED, R_UNREADABLE
            elif ref["page"]:
                located = _cited_page(text, ref, piece)
                status, reason = RuleStatus.UNDETERMINED, located["reason"]
                if located.get("note"):
                    quote = located["note"]
            else:
                status, reason = RuleStatus.UNDETERMINED, R_LOCATED
        out.append(LegalReferenceObservation(
            reference_id=f"legal-ref-{n:02d}", raw_text=f"{ref['word']} {ref['number']}", start=ref["start"], end=ref["end"],
            act_code=None, article=None, language=None, status=status, reason=reason, quote=quote))
        n += 1
    return out


def _cited_page(text: str, ref: Mapping[str, Any], piece: Mapping[str, Any]) -> dict[str, Any]:
    """Is the cited quotation on the PDF page the brief names? Location only."""
    from application.litigation.exhibit_page_location import cited_page_result, quote_after

    pages = piece.get("page_texts") or []
    quote = quote_after(text, int(ref["end"]))
    if quote is None or not pages:
        return {"reason": R_PAGE, "note": None}
    if ref.get("page_space") != "pdf":
        # The brief named a page without saying it is a PDF page. Printed and bundle
        # page spaces differ from the PDF index, so comparing would be a guess.
        return {"reason": R_PAGE, "note": f"{piece['label']} · {piece['file']} · page nommée sans espace PDF"}
    result = cited_page_result(int(ref["page"]), quote, pages)
    note = (f"{piece['label']} · {piece['file']} · page citée {result['cited_page']}"
            + (f" · page trouvée {result['actual_page']}" if result.get("actual_page") else ""))
    return {"reason": str(result["reason"]), "note": note}


def coverage(text: str, exhibits: Mapping[str, Any]) -> dict[str, Any]:
    pieces = validate_manifest(exhibits)
    cited = {r["number"] for r in find_references(text)}
    return {"listed": len(pieces), "cited_numbers": sorted(cited),
            "unreferenced": [p["number"] for p in pieces if str(p["number"]).lower() not in cited],
            "missing_files": [p["number"] for p in pieces if not p["present"]],
            "unreadable": [p["number"] for p in pieces if p["present"] and p["readable"] is False]}
