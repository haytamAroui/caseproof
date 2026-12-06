from __future__ import annotations

import hashlib
import io
import json
import re
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document
from pypdf import PdfReader

from scripts.prepare_pleading_holdout import prepare


def test_reviewer_packet_binds_real_files_without_writing_a_review(tmp_path: Path) -> None:
    zip_path = tmp_path / "packet.zip"
    prepare(zip_path, b"a" * 32)
    with ZipFile(zip_path) as z:
        manifest = z.read("manifest.json")
        packet = json.loads(manifest)
        form = json.loads(z.read("empty-submission.json"))
        assert packet["status"] == "UNREVIEWED"
        assert set(packet) == {"cases", "schema", "status"}
        assert form["packet_sha256"] == hashlib.sha256(manifest).hexdigest()
        assert form["reviewer"]["independence_attested"] is False
        assert [row["id"] for row in form["cases"]] == [row["id"] for row in packet["cases"]]
        assert all(not row["observations"] and row["manual_seconds"] is None for row in form["cases"])
        expected = {"REVIEW.md", "manifest.json", "empty-submission.json"}
        scanned = prior = authorities = 0
        for row in packet["cases"]:
            assert set(row) == {"id", "language", "files_sha256"}
            assert re.fullmatch(r"CP-[0-9a-f]{16}", row["id"])
            files = row["files_sha256"]
            assert {"conclusions.docx", "inventory.txt", "exhibit-1.pdf"} <= set(files)
            for name, sha in files.items():
                target = f"{row['id']}/{name}"
                expected.add(target)
                data = z.read(target)
                assert hashlib.sha256(data).hexdigest() == sha
                if name.endswith(".docx"):
                    assert len(Document(io.BytesIO(data)).paragraphs) >= 3
                    prior += name.startswith("prior")
                elif name.endswith(".pdf"):
                    pdf = PdfReader(io.BytesIO(data), strict=True)
                    assert len(pdf.pages) == 1
                    scanned += not pdf.pages[0].extract_text().strip()
                else:
                    assert data.decode().strip()
                    authorities += name.startswith("authority")
        assert Counter(row["language"] for row in packet["cases"]) == {"fr": 4, "nl": 4}
        assert (scanned, prior, authorities) == (2, 2, 4)
        assert set(z.namelist()) == expected

    same = tmp_path / "duplicate.zip"
    prepare(same, b"a" * 32)
    assert same.read_bytes() == zip_path.read_bytes()
    with pytest.raises(FileExistsError):
        prepare(zip_path, b"b" * 32)
    assert same.read_bytes() == zip_path.read_bytes()


def test_rejects_bad_seed_without_creating_packet(tmp_path: Path) -> None:
    target = tmp_path / "packet.zip"
    with pytest.raises(ValueError, match="32 bytes"):
        prepare(target, b"short")
    assert not target.exists()
