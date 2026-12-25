"""Read the Constitutional Court's flat FR/NL annual judgment list, offline.

A caller must establish permission and provenance of its input separately. This module
never fetches a list or PDF, persists personal information, or evaluates legal text.
Published schema and citation format: https://en.const-court.be/apis and
https://fr.const-court.be/rule/referencing-judgments .
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Final, Literal

MAX_PAYLOAD_BYTES: Final = 8 * 1024 * 1024
MAX_JUDGMENTS: Final = 2048
_LANGUAGE_PATHS: Final = {"fr": "f", "nl": "n"}
_ECLI: Final = re.compile(r"ECLI:BE:GHCC:([0-9]{4}):ARR\.([0-9]{3})")
_DATE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_Status = Literal["CANDIDATE", "NOT_FOUND", "NOT_EXAMINED", "AMBIGUOUS"]


@dataclass(frozen=True)
class JudgmentMetadata:
    ecli: str
    language: str
    decision_date: str
    permalink: str
    metadata_source: str

    def to_dict(self) -> dict[str, str]:
        return {
            "court": "BE:GHCC",
            "ecli": self.ecli,
            "language": self.language,
            "decision_date": self.decision_date,
            "permalink": self.permalink,
            "metadata_source": self.metadata_source,
        }


@dataclass(frozen=True)
class CourtMetadataLookup:
    status: _Status
    reason_code: str
    judgment: JudgmentMetadata | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "verified": False,
            "edition": "NOT_ESTABLISHED",
            "judgment": self.judgment.to_dict() if self.judgment else None,
        }


def judgment_list_url(language: str, year: int) -> str:
    """Return a known annual list URL, never a caller-controlled remote destination."""
    if (
        not isinstance(language, str)
        or language not in _LANGUAGE_PATHS
        or type(year) is not int
        or not 1985 <= year <= 9999
    ):
        raise ValueError("unsupported judgment list scope")
    return f"https://{language}.const-court.be/api/v2/juris/judgments?lang={language}&flat=1&year={year}"


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> object:
    raise ValueError("not a JSON number")


def _number_from_identity(row: object, year: int, language: str) -> int | None:
    if not isinstance(row, dict):
        return None
    ecli = row.get("ecli")
    identity = _ECLI.fullmatch(ecli) if isinstance(ecli, str) else None
    if identity is None or identity[1] != str(year):
        return None
    number = int(identity[2])
    if not number or row.get("pdfLang") != language:
        return None
    # Contemporary publisher numbering ("31/2025") and old sequential numbering ("7").
    if row.get("nr") not in (str(number), f"{number}/{year}"):
        return None
    return number


def lookup_judgment_metadata(payload: bytes, *, language: str, year: int, number: int) -> CourtMetadataLookup:
    """Match exact court+number+year+language; never imply an unlisted case doesn't exist."""
    try:
        feed_url = judgment_list_url(language, year)
    except ValueError:
        return CourtMetadataLookup("NOT_EXAMINED", "UNSUPPORTED_QUERY_SCOPE")
    if type(number) is not int or not 1 <= number <= 999:
        return CourtMetadataLookup("NOT_EXAMINED", "UNSUPPORTED_QUERY_SCOPE")
    if not isinstance(payload, bytes) or len(payload) > MAX_PAYLOAD_BYTES:
        return CourtMetadataLookup("NOT_EXAMINED", "INVALID_SNAPSHOT_SIZE")
    try:
        rows: object = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=_unique_pairs,
            parse_constant=_reject_constant,
        )
    except (ValueError, RecursionError):
        return CourtMetadataLookup("NOT_EXAMINED", "INVALID_SNAPSHOT_JSON")
    if not isinstance(rows, list) or not 0 < len(rows) <= MAX_JUDGMENTS:
        return CourtMetadataLookup("NOT_EXAMINED", "INVALID_ANNUAL_LIST")

    found: list[dict[str, object]] = []
    for row in rows:
        number_seen = _number_from_identity(row, year, language)
        if number_seen is None:
            # Unknown row might be the target or represent a wrong-language/list response.
            return CourtMetadataLookup("NOT_EXAMINED", "SNAPSHOT_IDENTITY_OR_SCOPE_MISMATCH")
        if number_seen == number:
            found.append(row)
    if not found:
        return CourtMetadataLookup("NOT_FOUND", "NOT_IN_SUPPLIED_ANNUAL_LIST")
    if len(found) != 1:
        return CourtMetadataLookup("AMBIGUOUS", "DUPLICATE_JUDGMENT_IDENTITY")

    hit = found[0]
    stem = f"{year}-{number:03}"
    suffix = _LANGUAGE_PATHS[language]
    if (
        hit.get("fileName") != stem
        or hit.get("path") != f"{year}/{stem}{suffix}.pdf"
        or hit.get("filePath") != f"/public/{suffix}/{year}/{stem}{suffix}.pdf"
    ):
        return CourtMetadataLookup("NOT_EXAMINED", "JUDGMENT_LOCATOR_MISMATCH")
    day = hit.get("judgmentDateISO")
    if not isinstance(day, str) or not _DATE.fullmatch(day):
        return CourtMetadataLookup("NOT_EXAMINED", "JUDGMENT_DATE_UNUSABLE")
    try:
        actual_date = date.fromisoformat(day)
    except ValueError:
        return CourtMetadataLookup("NOT_EXAMINED", "JUDGMENT_DATE_UNUSABLE")
    if actual_date.year != year:
        return CourtMetadataLookup("NOT_EXAMINED", "JUDGMENT_DATE_UNUSABLE")

    # Use the publisher's documented stable card rather than exposing record-supplied URLs.
    # Do NOT derive a legal text or its status from a metadata record or a PDF filename.
    return CourtMetadataLookup(
        "CANDIDATE",
        "OFFICIAL_ANNUAL_LIST_METADATA_ONLY",
        JudgmentMetadata(
            ecli=f"ECLI:BE:GHCC:{year}:ARR.{number:03}",
            language=language,
            decision_date=day,
            permalink=f"https://{language}.const-court.be/ARR/{number}/{year}",
            metadata_source=feed_url,
        ),
    )
