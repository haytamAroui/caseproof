"""Offline FR/NL identity and fail-closed controls; no legislation text or egress."""
from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

from infrastructure.legal_sources.fisconet_discovery import inspect_fisconet_record

_FILE = Path(__file__).resolve().parents[1] / "docs/legal-sources/fisconet-history-observations.proposed.v1.json"
_EXPECT = {
    ("49", "fr"): "b7d01f64-3a6a-424a-bc8a-1ea600acd4dd",
    ("49", "nl"): "aa62cf01-5424-4125-9916-3d63d70f7014",
    ("344", "fr"): "c07c1f4b-748e-4f88-b3d1-023eb46451ed",
    ("344", "nl"): "cf4c8914-9910-451a-b1ed-ae42c55acdbd",
}


class TestFisconetDiscovery(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = _FILE.read_bytes()

    def inspect(
        self, data: bytes, article: str = "49", language: str = "fr", *, act: str | None = None
    ) -> dict[str, object]:
        return inspect_fisconet_record(
            data, expected_sha256=hashlib.sha256(data).hexdigest(),
            act=act if act is not None else ("WIB92" if language == "nl" else "CIR92"),
            article=article, language=language,
        )

    def rejected(self, result: dict[str, object]) -> None:
        self.assertEqual(result["status"], "NOT_EXAMINED")
        self.assertEqual(result["edition"], "NOT_ESTABLISHED")
        self.assertIs(result["verified"], False)
        self.assertNotIn("official_url", result)
        self.assertNotIn("text", result)

    def test_exact_publisher_bindings(self) -> None:
        for (art, lang), guid in _EXPECT.items():
            with self.subTest(article=art, lang=lang):
                r = self.inspect(self.payload, art, lang)
                self.assertEqual(r["status"], "RESEARCH_ONLY")
                self.assertEqual(r["official_url"], "https://www.minfin.fgov.be/myminfin-web/pages/public/fisconet/document/" + guid)
                self.assertEqual((r["article"], r["language"]), (art, lang))
                self.assertEqual(r["act"], "CIR92" if lang == "fr" else "WIB92")
                self.assertIs(r["verified"], False)
                self.assertEqual(r["edition"], "NOT_ESTABLISHED")
                self.assertNotIn("text", r)
                self.assertNotIn("effective_date", r)
                self.assertEqual(r, self.inspect(self.payload, art, lang))

    def test_no_language_or_act_fallback(self) -> None:
        for art, lang in [("049", "fr"), ("49", "de"), ("344 §1", "fr"), ("☃", "nl"), ("49", "FR")]:
            with self.subTest(article=art, language=lang):
                self.rejected(self.inspect(self.payload, art, lang))

    def test_act_language_binding_required(self) -> None:
        for act, lang in [("Code civil", "fr"), ("", "fr"), ("CIR92", "nl"), ("WIB92", "fr")]:
            with self.subTest(act=act, language=lang):
                result = self.inspect(self.payload, "49", lang, act=act)
                self.rejected(result)
                self.assertEqual(result["reason_code"], "unestablished_tax_act_language_pair")

    def test_scope_and_integrity_fences(self) -> None:
        self.rejected(inspect_fisconet_record(
            self.payload, expected_sha256="0" * 64, act="CIR92", article="49", language="fr",
        ))
        for payload in [b"{}", b"null", b"[1]", b"\xff", b" "*8193, b'{"a":1,"a":2}', b"["*3000 + b"]"*3000]:
            with self.subTest(length=len(payload)):
                self.rejected(self.inspect(payload))

    def test_wrong_owner_wrong_language_extra_text_and_dates(self) -> None:
        for patch in ({"guid": _EXPECT["49","nl"]}, {"guid":"00000000-0000-4000-8000-000000000000"},
                      {"official_title":"Article 49 du Code civil"}, {"article":"344"}, {"text":"fictif"},
                      {"effective_date":"2024-01-01"}, {"verified":True}, {"official_url":"https://unrelated.invalid/"}):
            with self.subTest(patch=patch):
                manifest=json.loads(self.payload)
                manifest["records"][0].update(patch)
                self.rejected(self.inspect(json.dumps(manifest).encode()))

    def test_incomplete_or_duplicate_batch(self) -> None:
        manifest=json.loads(self.payload)
        manifest["records"]=manifest["records"][1:]
        self.rejected(self.inspect(json.dumps(manifest).encode()))
        manifest["records"].append(manifest["records"][0])
        self.rejected(self.inspect(json.dumps(manifest).encode(), "49", "nl"))
