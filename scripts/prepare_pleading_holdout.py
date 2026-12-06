"""Write a synthetic, label-free whole-pleading review packet locally."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import textwrap
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from docx import Document
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas  # type: ignore[import-untyped]

from evals.pleading_holdout import CASES


def _json(data: object) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _zip_write(z: ZipFile, path: str, data: bytes) -> None:
    member = ZipInfo(path)
    member.compress_type = ZIP_DEFLATED
    z.writestr(member, data)


def _word(lines: tuple[str, ...]) -> bytes:
    doc = Document()
    for line in lines:
        doc.add_paragraph(line)
    raw = io.BytesIO()
    doc.save(raw)
    normalized = io.BytesIO()
    with ZipFile(raw) as before, ZipFile(normalized, "w") as after:
        for name in sorted(before.namelist()):
            _zip_write(after, name, before.read(name))
    return normalized.getvalue()


def _pdf(text: str, *, scanned: bool = False) -> bytes:
    dst = io.BytesIO()
    pdf = canvas.Canvas(dst, invariant=1, pagesize=(595, 842))
    lines = textwrap.wrap(text, width=67)
    if scanned:
        img = Image.new("RGB", (1488, 960), "white")
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=31)
        for index, line in enumerate(lines):
            draw.text((120, 110 + index * 55), line, fill="black", font=font)
        pdf.drawInlineImage(img, 0, 420, width=595, height=384)
    else:
        for index, line in enumerate(lines):
            pdf.drawString(55, 775 - index * 16, line)
    pdf.showPage()
    pdf.save()
    return dst.getvalue()


_GUIDANCE = """# CaseProof synthetic whole-pleading review

Every document and authority is fictional. Do not use any of them as law.
No labels or CaseProof scores are supplied. Work independently in your
competent language before comparing results with the software or the author.

For each case: identify material assertions and requests, cite the active
draft paragraph and the exact exhibit page or authority edition used, and
record whether the evidence is sufficient, conflicts, is missing, or cannot
be assessed. Record why. When a prior draft is supplied, distinguish a missing
request from a paraphrase; do not infer why wording disappeared. For an
unverified authority edition, leave applicability open. Record manual review
time in seconds before any assisted pass.

Keep reviewer submissions private. Independence and qualification must be
checked separately; the empty form does not attest or certify them. Resolve
disagreement between reviewers before calculating missed issues, false alerts,
correct abstentions, and elapsed-time differences on a frozen version.
"""


def prepare(destination: Path, seed: bytes) -> None:
    if len(seed) != 32:
        raise ValueError("packet seed must be exactly 32 bytes")
    payload: dict[str, bytes] = {"REVIEW.md": _GUIDANCE.encode()}
    cases: list[dict[str, object]] = []
    for index, case in enumerate(CASES):
        opaque = "CP-" + hashlib.sha256(seed + index.to_bytes(4, "big")).hexdigest()[:16]
        material = {"conclusions.docx": _word(case.draft),
                    "inventory.txt": ("\n".join(case.inventory) + "\n").encode()}
        if case.prior:
            material["prior-conclusions.docx"] = _word(case.prior)
        for i, exhibit in enumerate(case.exhibits, 1):
            material[f"exhibit-{i}.pdf"] = _pdf(exhibit, scanned=i in case.scan_exhibits)
        for i, authority in enumerate(case.corpus, 1):
            material[f"authority-{i}.txt"] = (authority + "\n").encode()
        files: dict[str, str] = {}
        for name, data in material.items():
            path = f"{opaque}/{name}"
            payload[path] = data
            files[name] = hashlib.sha256(data).hexdigest()
        cases.append({"id": opaque, "language": case.language, "files_sha256": files})
    cases.sort(key=lambda row: str(row["id"]))
    manifest = _json({"schema": "caseproof-holdout-packet-v1", "status": "UNREVIEWED", "cases": cases})
    payload["manifest.json"] = manifest
    payload["empty-submission.json"] = _json({
        "schema": "caseproof-holdout-review-v1",
        "packet_sha256": hashlib.sha256(manifest).hexdigest(),
        "reviewer": {"name": "", "qualification": "", "languages": [],
                     "independence_attested": False},
        "cases": [{"id": row["id"], "observations": [], "manual_seconds": None,
                   "assisted_seconds": None, "limitations": ""} for row in cases],
    })
    with destination.open("xb") as output, ZipFile(output, "w") as z:
        for name, data in sorted(payload.items()):
            _zip_write(z, name, data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New ZIP path; never overwrites")
    args = parser.parse_args()
    prepare(args.out, os.urandom(32))


if __name__ == "__main__":
    main()
