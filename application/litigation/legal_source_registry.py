"""Trusted operator registry for *public legislation* acquisition, never a dossier lookup."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

SCHEMA = "caseproof-public-source-registry-v1"
DEFAULT_REGISTRY = Path(__file__).resolve().parents[2] / "docs/legal-sources/registry.v1.json"
HOST = "www.ejustice.just.fgov.be"
OPERATIONS = frozenset(
    {
        "acquire",
        "store",
        "extract",
        "ocr",
        "display",
        "export_citation",
        "export_excerpt",
        "export_original",
        "provider_transfer",
        "promote",
    }
)
REJECTED_IDENTIFIERS = frozenset({"2019041141", "2022031987"})
_ID = re.compile(r"[a-z0-9]+(?:[.-][a-z0-9]+)*")
_NUMBER = re.compile(r"[0-9]{4}[0-9A-Z][0-9]{5}")
_CATALOG = {  # Stable internal namespace, not a closed list of Belgian legal authorities.
    "civil.book5": ("belgium:code-civil", "book-5"),
    "civil.book8": ("belgium:code-civil", "book-8"),
    "judicial.part1": ("belgium:code-judiciaire", "part-1"),
    "judicial.part4": ("belgium:code-judiciaire", "part-4"),
}


_RECORDS = {
    ("civil.book5", "justel"): "2022/04/28/2022A32058",
    ("civil.book5", "enactment"): "2022/04/28/2022032058",
    ("civil.book8", "justel"): "2019/04/13/2019A12168",
    ("civil.book8", "enactment"): "2019/04/13/2019012168",
    ("judicial.part1", "justel"): "1967/10/10/1967101052",
    ("judicial.part4", "justel"): "1967/10/10/1967101055",
}


class RegistryError(ValueError):
    """Sanitized operator diagnostic. Never interpolate captured content into logs."""


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise RegistryError("duplicate_registry_field")
        obj[key] = val
    return obj


def _date(value: object) -> date:
    if type(value) is not str:
        raise RegistryError("invalid_date")
    try:
        day = date.fromisoformat(value)
    except ValueError as exc:
        raise RegistryError("invalid_date") from exc
    if day.isoformat() != value:
        raise RegistryError("invalid_date")
    return day


def _strings(raw: object) -> tuple[str, ...]:
    if not isinstance(raw, list) or not all(isinstance(s, str) and s.strip() for s in raw):
        raise RegistryError("invalid_registry_list")
    if len(set(raw)) != len(raw):
        raise RegistryError("duplicate_registry_item")
    return tuple(raw)


def public_url(url: str) -> bool:
    # Deliberately narrow: no credentials, arbitrary hosts, ports, fragments, escapes,
    # whitespace, traversal, backslashes, or an accidental referrer/query from a matter.
    if len(url) > 1024 or not re.fullmatch(r"https://[A-Za-z0-9./_&=?-]+", url):
        return False
    parsed = urlsplit(url)
    return (
        parsed.netloc == HOST
        and parsed.path.startswith("/")
        and "//" not in parsed.path
        and all(seg not in {".", ".."} for seg in parsed.path.split("/"))
    )


@dataclass(frozen=True)
class RegisteredSource:
    resource_id: str
    act: str
    subdivision: str
    language: str
    publisher: str
    representation: str
    document_id: str
    title: str
    url: str
    approved_redirects: tuple[str, ...]
    allowed_operations: frozenset[str]
    denied_operations: frozenset[str]
    rights_evidence: str
    reviewed_on: date
    expires_on: date | None

    def permitted(self, operation: str, *, on: date | None = None) -> bool:
        day = on or date.today()
        return (
            operation in OPERATIONS
            and operation in self.allowed_operations
            and self.reviewed_on <= day
            and (self.expires_on is None or day <= self.expires_on)
        )

    def accepts_url(self, url: str) -> bool:
        return public_url(url) and url in (self.url, *self.approved_redirects)


def _entry(raw: dict[str, Any]) -> RegisteredSource:
    keys = {
        "resource_id",
        "act",
        "subdivision",
        "language",
        "publisher",
        "representation",
        "document_id",
        "title",
        "url",
        "approved_redirects",
        "allowed_operations",
        "denied_operations",
        "rights_evidence",
        "reviewed_on",
        "expires_on",
    }
    if set(raw) != keys:
        raise RegistryError("invalid_registry_fields")
    for key in (
        "resource_id",
        "act",
        "subdivision",
        "language",
        "publisher",
        "representation",
        "document_id",
        "title",
        "url",
        "rights_evidence",
    ):
        if not isinstance(raw[key], str) or not raw[key].strip() or len(raw[key]) > 1024:
            raise RegistryError("invalid_registry_value")
    rid, lang, url, doc = (raw[k] for k in ("resource_id", "language", "url", "document_id"))
    parts = rid.split(".")
    if (
        not _ID.fullmatch(rid)
        or len(parts) != 5
        or parts[0] != "be"
        or parts[3] != lang
        or lang not in {"fr", "nl"}
        or _CATALOG.get(".".join(parts[1:3])) != (raw["act"], raw["subdivision"])
    ):
        raise RegistryError("invalid_resource_identity")
    kinds = {"justel": "consolidated_text", "enactment": "enacting_law_record"}
    if (
        parts[4] not in kinds
        or kinds[parts[4]] != raw["representation"]
        or raw["publisher"] != "SPF Justice / FOD Justitie"
    ):
        raise RegistryError("invalid_representation")
    if not _NUMBER.fullmatch(doc) or doc in REJECTED_IDENTIFIERS or not public_url(url):
        raise RegistryError("unapproved_source_identity")
    segment = "loi" if lang == "fr" else "wet"
    if (
        not re.fullmatch(rf"/eli/{segment}/[0-9]{{4}}/[0-9]{{2}}/[0-9]{{2}}/{doc}/justel", urlsplit(url).path)
        or urlsplit(url).query
    ):
        raise RegistryError("identity_url_mismatch")
    redirects = _strings(raw["approved_redirects"])
    if url in redirects or not all(public_url(x) for x in redirects):
        raise RegistryError("unapproved_redirect")
    allowed, denied = map(
        frozenset, (_strings(raw["allowed_operations"]), _strings(raw["denied_operations"]))
    )
    if (allowed | denied) - OPERATIONS or allowed & denied:
        raise RegistryError("invalid_permissions")
    reviewed = _date(raw["reviewed_on"])
    expiry = _date(raw["expires_on"]) if raw["expires_on"] is not None else None
    if (
        allowed
        and (raw["rights_evidence"].strip().lower() in {"unknown", "pending"} or expiry is None)
        or expiry is not None
        and expiry < reviewed
    ):
        raise RegistryError("invalid_rights_review")
    record = _RECORDS.get((".".join(parts[1:3]), parts[4]))
    if record is None or url != f"https://{HOST}/eli/{segment}/{record}/justel":
        raise RegistryError("wrong_act_or_subdivision")
    return RegisteredSource(
        rid,
        raw["act"],
        raw["subdivision"],
        lang,
        raw["publisher"],
        raw["representation"],
        doc,
        raw["title"],
        url,
        redirects,
        allowed,
        denied,
        raw["rights_evidence"],
        reviewed,
        expiry,
    )


@dataclass(frozen=True)
class SourceRegistry:
    sources: Mapping[str, RegisteredSource]

    @classmethod
    def from_file(cls, path: Path = DEFAULT_REGISTRY) -> SourceRegistry:
        # The registry is operator-controlled code/config, not an uploaded dossier artifact.
        if path.stat().st_size > 512_000:
            raise RegistryError("registry_too_large")
        return cls.from_json(path.read_text(encoding="utf-8"))

    @classmethod
    def from_json(cls, payload: str) -> SourceRegistry:
        try:
            raw = json.loads(payload, object_pairs_hook=_unique_pairs)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise RegistryError("invalid_registry_json") from exc
        if not isinstance(raw, dict) or set(raw) != {"schema", "resources"} or raw["schema"] != SCHEMA:
            raise RegistryError("invalid_registry_schema")
        if not isinstance(raw["resources"], list) or not 1 <= len(raw["resources"]) <= 512:
            raise RegistryError("invalid_registry_size")
        entries: dict[str, RegisteredSource] = {}
        urls: set[str] = set()
        for row in raw["resources"]:
            if not isinstance(row, dict):
                raise RegistryError("invalid_registry_entry")
            src = _entry(row)
            target_urls = {src.url, *src.approved_redirects}
            if src.resource_id in entries or urls & target_urls:
                raise RegistryError("duplicate_registry_identity")
            entries[src.resource_id] = src
            urls.update(target_urls)
        return cls(MappingProxyType(entries))

    def require(self, resource_id: str) -> RegisteredSource:
        if resource_id not in self.sources:
            raise RegistryError("unknown_resource_id")
        return self.sources[resource_id]
