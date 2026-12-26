"""Known real publisher metadata; no statutory wording, permissions or dossier are fixtures."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from datetime import date
from typing import Any
from unittest import TestCase

from infrastructure.legal_sources.regional import codex_version_diagnostic as d


def listing() -> dict[str, Any]:
    rows = []
    for ident, start, end in (
        (1357216, "2019-01-01", "2021-07-16"),
        (1428903, "2021-07-17", "2022-12-10"),
        (1460388, "2022-12-11", None),
    ):
        rows.append({"StartDatum": start + "T00:00:00", "EindDatum": end + "T00:00:00" if end else None,
                     "StartDatumConditie": "SpecifiedDate", "EindDatumConditie": "SpecifiedDate",
                     "ArtikelType": "ART", "ArtikelNummer": "I.2.",
                     "Link": {"Rel": "self", "Href": f"{d.API}/WetgevingArtikelVersie/{ident}"}, "Id": ident})
    return {"TotaalAantal": len(rows), "ResultatenLijst": rows}


def packed(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()


class CodexDiagnosticTests(TestCase):
    def test_publisher_vector(self) -> None:
        raw = packed(listing())
        self.assertEqual(len(raw), 942)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), d.OBSERVED_SHA256)
        for when, expected in (("2018-12-31", None), ("2019-01-01", 1357216), ("2021-07-16", 1357216),
                               ("2021-07-17", 1428903), ("2022-12-10", 1428903), ("2022-12-11", 1460388),
                               ("2026-12-25", 1460388), ("2026-12-26", None)):
            with self.subTest(when=when):
                result = d.inspect_versions(raw, source_url=d.SOURCE_URL, expected_sha256=d.OBSERVED_SHA256, requested_date=when)
                self.assertEqual(result["article_version_id"], expected)
                self.assertEqual(result["status"], "RESEARCH_LEAD" if expected else "NOT_EXAMINED")
                self.assertIs(result["verified"], False)
                self.assertEqual(result["edition"], "NOT_ESTABLISHED")
                self.assertNotIn("text", result)

    def test_untrusted_or_changed_source_never_admitted(self) -> None:
        raw = packed(listing())
        changed = raw.replace(b"2021-07-17", b"2021-07-18")
        for data, url, pin, when, reason in (
            (raw, d.SOURCE_URL + "?foo", d.OBSERVED_SHA256, "2020-05-04", "source_url_or_article_not_bound"),
            (raw, d.SOURCE_URL.replace("1249132", "1249133"), d.OBSERVED_SHA256, "2020-05-04", "source_url_or_article_not_bound"),
            (raw, d.SOURCE_URL, "a" * 64, "2020-05-04", "detached_digest_mismatch"),
            (changed, d.SOURCE_URL, hashlib.sha256(changed).hexdigest(), "2020-05-04", "snapshot_not_bound_to_article"),
            (raw, d.SOURCE_URL, d.OBSERVED_SHA256, "", "explicit_iso_date_required"),
            (raw, d.SOURCE_URL, d.OBSERVED_SHA256, "20200504", "explicit_iso_date_required"),
        ):
            with self.subTest(reason=reason):
                result = d.inspect_versions(data, source_url=url, expected_sha256=pin, requested_date=when)
                self.assertEqual(result["reason"], reason)
                self.assertIsNone(result["article_version_id"])

    def test_future_registration_rejects_bad_intervals_and_identity(self) -> None:
        for index, key, value, reason in (
            (0, "StartDatumConditie", "DateDependentOnExternalEvent", "conditional_date_unresolved"),
            (0, "EindDatumConditie", "DateToBeDeterminedByKing", "conditional_date_unresolved"),
            (0, "EindDatum", None, "overlapping_version_intervals"),
            (1, "StartDatum", "2021-07-16T00:00:00", "overlapping_version_intervals"),
            (1, "StartDatum", "2027-01-15T00:00:00", "version_interval_invalid"),
            (1, "StartDatum", None, "version_interval_invalid"),
            (2, "ArtikelNummer", "I.3.", "article_identity_mismatch"),
            (0, "Link", {"Rel":"self","Href":"https://example.invalid"}, "version_identity_mismatch"),
            (1, "Id", True, "version_identity_mismatch"),
        ):
            with self.subTest(key=key, val=value):
                obj = deepcopy(listing())
                obj["ResultatenLijst"][index][key] = value
                result = d._select(obj, date(2021, 7, 17), d._HELD)
                self.assertEqual(result["reason"], reason)
                self.assertIs(result["verified"], False)
        obj = listing()
        obj["ResultatenLijst"].pop()
        self.assertEqual(d._select(obj, date(2021, 7, 17), d._HELD)["reason"], "incomplete_version_inventory")

    def test_distinct_explicit_provision_binding_is_not_assumed(self) -> None:
        alternative = replace(d._HELD, article="II.4", publisher_article_id=999)
        obj = listing()
        self.assertEqual(d._select(obj, date(2021, 7, 17), alternative)["reason"], "article_identity_mismatch")
        for row in obj["ResultatenLijst"]:
            row["ArtikelNummer"] = "II.4."
        res = d._select(obj, date(2021, 7, 17), alternative)
        self.assertEqual(res["article"], "II.4")
        self.assertEqual(res["source_url"], alternative.source_url)
        self.assertIs(res["verified"], False)
        raw = packed(obj)
        res = d.inspect_versions(raw, source_url=alternative.source_url, expected_sha256=hashlib.sha256(raw).hexdigest(),
                                 requested_date="2021-07-17")
        self.assertEqual(res["status"], "NOT_EXAMINED")
