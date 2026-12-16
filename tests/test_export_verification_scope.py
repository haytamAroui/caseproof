"""Exercise the exported scope and detached Word binding, not a model verdict."""

import hashlib
import html
import io
import json
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from application.litigation.corpus import CorpusError
from application.litigation.offline_legal_pack import _report, verify_legal_pack
from apps.api.offline_docx_check import check_offline_docx
from scripts.verify_offline_legal_pack import main
from tests.signed_composed_rig import docx_without_custom_xml
from tests.test_legal_reference_adversarial import DERIVED, corpus


def checked_pack(tmp_path: Path) -> tuple[Path, bytes, str]:
    original = tmp_path / "brief.docx"
    original.write_bytes(docx_without_custom_xml([
        f"Article 8.5 du Code civil : \u00ab {DERIVED} \u00bb",
        "Cet article impose un delai de trente jours.",
    ]))
    raw, checkpoint = check_offline_docx(docx=original, corpus=corpus(tmp_path))
    return original, raw, checkpoint


def repack(body: dict, report: bytes) -> tuple[bytes, str]:
    payload = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    target = io.BytesIO()
    with ZipFile(target, "w") as archive:
        archive.writestr("review.json", payload)
        archive.writestr("report.html", report)
    return target.getvalue(), hashlib.sha256(payload).hexdigest()


def test_literal_pass_does_not_clear_the_argument_in_the_reopened_view(tmp_path):
    original, raw, checkpoint = checked_pack(tmp_path)
    body = verify_legal_pack(raw, expected_sha256=checkpoint, original_docx=original.read_bytes())
    assert body["references"][0]["status"] == "PASS"
    assert body["reading_view_version"] == 2
    with ZipFile(io.BytesIO(raw)) as archive:
        assert set(archive.namelist()) == {"review.json", "report.html"}
        report = archive.read("report.html").decode()
    coverage = html.unescape(report.split("<h2>Couverture</h2>", 1)[1].split("<article>", 1)[0])
    assert "Le soutien des arguments n'a pas \u00e9t\u00e9 \u00e9valu\u00e9" in coverage
    assert "pas les arguments ni les affirmations sans r\u00e9f\u00e9rence" in coverage
    assert "Le DOCX original n'est pas inclus" in coverage
    assert "argument non v\u00e9rifi\u00e9" in report.split("<article>", 1)[1]
    stale_html = report.replace("argument non v\u00e9rifi\u00e9", "argument valid\u00e9")
    changed, same_checkpoint = repack(body, stale_html.encode())
    assert same_checkpoint == checkpoint
    with pytest.raises(CorpusError):
        verify_legal_pack(changed, expected_sha256=checkpoint)


def test_detached_word_must_match_bytes_and_the_review_snapshot(tmp_path):
    original, raw, checkpoint = checked_pack(tmp_path)
    variant = io.BytesIO(original.read_bytes())
    with ZipFile(variant, "a") as docx:
        # Same Word document XML, different ZIP bytes.
        docx.comment = b"Different file bytes"
    with pytest.raises(CorpusError):
        verify_legal_pack(raw, expected_sha256=checkpoint, original_docx=variant.getvalue())

    body = verify_legal_pack(raw, expected_sha256=checkpoint)
    body["review"]["input_binding"]["input_sha256"] = hashlib.sha256(variant.getvalue()).hexdigest()
    forged, wrong_checkpoint = repack(body, _report(body))
    with pytest.raises(CorpusError):
        verify_legal_pack(forged, expected_sha256=wrong_checkpoint, original_docx=variant.getvalue())
    body["reading_view_version"] = 99
    unknown, unknown_checkpoint = repack(body, _report(body))
    with pytest.raises(CorpusError):
        verify_legal_pack(unknown, expected_sha256=unknown_checkpoint)


def test_old_view_replays_without_rewriting_its_html(tmp_path):
    _, raw, checkpoint = checked_pack(tmp_path)
    body = verify_legal_pack(raw, expected_sha256=checkpoint)
    del body["reading_view_version"]
    legacy_html = _report(body)
    assert b"Le soutien des arguments" not in legacy_html
    legacy, legacy_checkpoint = repack(body, legacy_html)
    assert verify_legal_pack(legacy, expected_sha256=legacy_checkpoint) == body


def test_cli_reports_what_it_actually_compared(tmp_path, monkeypatch, capsys):
    original, raw, checkpoint = checked_pack(tmp_path)
    pack = tmp_path / "review.zip"
    pack.write_bytes(raw)
    argv = ["verify_offline_legal_pack", str(pack), "--expected-sha256", checkpoint]
    monkeypatch.setattr(sys, "argv", argv)
    main()
    unchecked = json.loads(capsys.readouterr().out)
    assert unchecked["claim_support"] == "not_assessed"
    assert unchecked["original_docx_integrity"] == "not_checked"
    monkeypatch.setattr(sys, "argv", [*argv, "--original-docx", str(original)])
    main()
    assert json.loads(capsys.readouterr().out)["original_docx_integrity"] == "sha256_matched"
