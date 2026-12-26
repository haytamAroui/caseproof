"""Strict, offline inspection of EU CELLAR identifier-lookup metadata.

Input is untrusted SPARQL Results JSON from the bounded query below. A matching
work/expression is a research lead only. No fetching, article text, effective
dates, rights, signed corpus activation, or changes to dossier verdicts.
"""

from __future__ import annotations

import json
import re
from datetime import date

MAX_NOTICE_BYTES = 65_536
LANGUAGES = {"fr": "FRA", "nl": "NLD"}
# Deliberately excludes judgments, preparatory acts, treaties and corrigenda.
_CELEX = re.compile(
    r"(?P<sector>[03])(?P<year>[0-9]{4})(?P<kind>[RLD])(?P<n>[0-9]{4})(?:-(?P<day>[0-9]{8}))?", re.ASCII
)
_WORK = re.compile(
    r"http://publications\.europa\.eu/resource/cellar/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.ASCII
)
_LANG_BASE = "http://publications.europa.eu/resource/authority/language/"
_XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"
_VARS = ("work", "expression", "celex", "language")


def _key(celex: str, language: str) -> tuple[str, str | None]:
    m = _CELEX.fullmatch(celex) if isinstance(celex, str) else None
    if not m or not isinstance(language, str) or language not in LANGUAGES:
        raise ValueError("unsupported_identifier_or_language")
    raw = m["day"]
    if (m["sector"] == "0") != bool(raw):
        raise ValueError("undated_consolidation_or_dated_original")
    if raw is not None:
        try:
            return LANGUAGES[language], date(int(raw[:4]), int(raw[4:6]), int(raw[6:])).isoformat()
        except ValueError:
            raise ValueError("invalid_consolidation_date") from None
    return LANGUAGES[language], None


def cellar_notice_query(*, celex: str, language: str) -> str:
    """Fixed lookup template for an operator; never interpolates a citation or case text."""
    code, _ = _key(celex, language)
    return (
        "PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>\n"
        "SELECT DISTINCT ?work ?expression ?celex ?language WHERE {\n"
        "?work <http://www.w3.org/2002/07/owl#sameAs> "
        f"<http://publications.europa.eu/resource/celex/{celex}> ; cdm:resource_legal_id_celex ?celex .\n"
        "?expression cdm:expression_belongs_to_work ?work ; cdm:expression_uses_language ?language .\n"
        f"VALUES ?language {{ <{_LANG_BASE}{code}> }} }} LIMIT 3"
    )


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    record: dict[str, object] = {}
    for key, value in pairs:
        if key in record:
            raise ValueError("duplicate_json_key")
        record[key] = value
    return record


def _forbid_nonjson(value: str) -> object:
    raise ValueError("invalid_json_constant")


def _value(row: dict[str, object], key: str, kind: str) -> str:
    field = row[key]
    if not isinstance(field, dict) or field.get("type") != kind:
        raise ValueError("unexpected_rdf_term")
    allowed = {"type", "value"}
    if kind == "literal" and "datatype" in field:
        allowed.add("datatype")
        if field["datatype"] != _XSD_STRING:
            raise ValueError("invalid_literal_datatype")
    if set(field) != allowed:
        raise ValueError("unexpected_rdf_attributes")
    value = field.get("value")
    if not isinstance(value, str) or len(value) > 256:
        raise ValueError("invalid_rdf_value")
    return value


def inspect_cellar_notice(payload: bytes, *, celex: str, language: str) -> dict[str, object]:
    """Output is always non-authoritative; malformed or substituted notices raise ValueError."""
    code, dated = _key(celex, language)
    if not isinstance(payload, bytes) or not 1 <= len(payload) <= MAX_NOTICE_BYTES:
        raise ValueError("invalid_notice_size")
    try:
        doc = json.loads(
            payload.decode("utf-8"), object_pairs_hook=_unique_pairs, parse_constant=_forbid_nonjson
        )
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("invalid_sparql_json") from None
    if not isinstance(doc, dict) or set(doc) != {"head", "results"}:
        raise ValueError("invalid_sparql_results")
    head, results = doc["head"], doc["results"]
    if not isinstance(head, dict) or set(head) - {"vars", "link"} or head.get("link", []) != []:
        raise ValueError("unexpected_sparql_head")
    vars_ = head.get("vars")
    if (
        not isinstance(vars_, list)
        or not all(isinstance(v, str) for v in vars_)
        or sorted(vars_) != sorted(_VARS)
    ):
        raise ValueError("unexpected_sparql_variables")
    if not isinstance(results, dict) or set(results) - {"bindings", "distinct", "ordered"}:
        raise ValueError("unexpected_sparql_result_keys")
    if any(type(results[k]) is not bool for k in ("distinct", "ordered") if k in results):
        raise ValueError("invalid_result_flags")
    rows = results.get("bindings")
    if not isinstance(rows, list) or len(rows) > 3:
        raise ValueError("invalid_binding_count")
    identities: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(_VARS):
            raise ValueError("unexpected_binding_columns")
        work, expression = _value(row, "work", "uri"), _value(row, "expression", "uri")
        if _value(row, "celex", "literal") != celex or _value(row, "language", "uri") != _LANG_BASE + code:
            raise ValueError("binding_does_not_match_request")
        if (
            not _WORK.fullmatch(work)
            or not expression.startswith(work + ".")
            or not re.fullmatch(r"[0-9]{4}", expression[len(work) + 1 :])
        ):
            raise ValueError("invalid_expression_identity")
        identities.add((work, expression))
    output: dict[str, object] = {
        "status": "NOT_FOUND" if not identities else "AMBIGUOUS" if len(identities) > 1 else "RESEARCH_ONLY",
        "reason": "no_binding_for_requested_expression"
        if not identities
        else "multiple_matching_expressions"
        if len(identities) > 1
        else "identifier_and_language_metadata_only",
        "verified": False,
        "edition": "NOT_ESTABLISHED",
        "celex": celex,
        "language": language,
        "representation": "dated_consolidation_identifier" if dated else "original_act_identifier",
        "identifier_consolidation_date": dated,
        "effective_date": None,
        "article_verified": False,
    }
    if len(identities) == 1:
        work, expression = identities.pop()
        output.update(work_uri=work, expression_uri=expression)
    return output
