"""Inspect an operator-supplied Fisconet article-history observation, entirely offline.

Deliberately narrow: the four witnessed pairs are metadata, not approved
statutory editions, law text, or permission to fetch anything. New UUIDs
require separate publisher identity review; no arbitrary links are emitted.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Final

_ORIGIN: Final = "https://www.minfin.fgov.be/myminfin-web/pages/public/fisconet/document/"
_OBSERVED: Final = {
    ("49", "fr"): "b7d01f64-3a6a-424a-bc8a-1ea600acd4dd",
    ("49", "nl"): "aa62cf01-5424-4125-9916-3d63d70f7014",
    ("344", "fr"): "c07c1f4b-748e-4f88-b3d1-023eb46451ed",
    ("344", "nl"): "cf4c8914-9910-451a-b1ed-ae42c55acdbd",
}
_ACT_LANGUAGE: Final = {("CIR92", "fr"), ("WIB92", "nl")}
_BASE: Final = {"edition": "NOT_ESTABLISHED", "verified": False}
_SCHEMA: Final = "caseproof-fisconet-history-locators-v1"


def _invalid(reason: str) -> dict[str, object]:
    return {**_BASE, "status": "NOT_EXAMINED", "reason_code": reason}


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def inspect_fisconet_record(
    payload: bytes, *, expected_sha256: str, act: str, article: str, language: str,
) -> dict[str, object]:
    """Look up one exact CIR/WIB 92 article. No external API or authority step."""
    if (type(act) is not str or type(language) is not str
            or (act, language) not in _ACT_LANGUAGE):
        return _invalid("unestablished_tax_act_language_pair")
    if type(article) is not str or (article, language) not in _OBSERVED:
        return _invalid("outside_observed_tax_article_scope")
    if (type(payload) is not bytes or not 1 <= len(payload) <= 8192
            or type(expected_sha256) is not str or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256)
            or hashlib.sha256(payload).hexdigest() != expected_sha256):
        return _invalid("observation_digest_or_size_invalid")
    try:
        doc = json.loads(payload.decode("utf-8"), object_pairs_hook=_unique_pairs)
        if (type(doc) is not dict or set(doc) != {"schema", "records"} or doc["schema"] != _SCHEMA
                or type(doc["records"]) is not list or not 1 <= len(doc["records"]) <= len(_OBSERVED)):
            return _invalid("observation_manifest_invalid")
        seen: set[tuple[str, str]] = set()
        for row in doc["records"]:
            if (type(row) is not dict or set(row) != {"article", "language", "guid", "official_title"}
                    or not all(type(v) is str for v in row.values())):
                return _invalid("observation_record_invalid")
            art, lang = row["article"], row["language"]
            key = (art, lang)
            if key not in _OBSERVED or key in seen or row["guid"] != _OBSERVED[key]:
                return _invalid("observation_identity_invalid")
            title = f"Article {art}, CIR 92 (historique)" if lang == "fr" else f"Artikel {art}, WIB 92 (historisch)"
            if row["official_title"] != title:
                return _invalid("observation_identity_invalid")
            seen.add(key)
    except (UnicodeError, ValueError, RecursionError):
        return _invalid("observation_manifest_invalid")
    if (article, language) not in seen:
        return _invalid("not_in_pinned_observation")
    return {
        **_BASE, "status": "RESEARCH_ONLY", "reason_code": "official_article_history_collection",
        "collection": "CIR92_WIB92", "act": act, "article": article, "language": language,
        "official_url": _ORIGIN + _OBSERVED[(article, language)], "document_class": "article_history_collection",
    }
