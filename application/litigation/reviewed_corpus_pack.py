"""Build an *unpublished* offline candidate from independently pinned input.

Trust boundary: expected_plan_sha256 is delivered by the reviewer, outside this
directory. Hashes prove binding, not that a reviewer or a publisher is genuine.
Rights/publication/temporal checks still apply at release and use.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any, Protocol

from application.litigation.belgian_corpus_pipeline import (
    _ARTICLE_HEAD_RE,
    BelgianSourceBundle,
    ingest_belgian_sources_to_pack,
    split_official_capture,
)
from application.litigation.belgian_corpus_reference import build_belgian_reference_bundles
from application.litigation.consolidation_html import static_html_layer
from application.litigation.corpus import (
    HTML_KIND,
    PDF_KIND,
    CorpusError,
    _ws,
    is_structural_title,
    strip_footers,
)
from application.litigation.legal_references import LegalCorpusConfig
from application.litigation.local_corpus_library import decode_corpus_pack

ALGORITHM = "caseproof-reviewed-pack-v1"
MULTI_ERA = "caseproof-reviewed-pack-v2"
_D = re.compile(r"[a-f0-9]{64}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.:_/-]{0,255}")
_ART = re.compile(r"(?:[IVXLCDM]+\.|[0-9]+\.)?[0-9]+(?:/[0-9]+)?(?:bis|ter|quater)?")
_FIELDS = frozenset(
    {
        "act",
        "subdivision",
        "language",
        "edition_id",
        "resource_id",
        "inventory_sha256",
        "rights_receipt_sha256",
        "acquisition_receipt_sha256",
        "original_sha256",
        "source_uri",
        "provisions",
    }
)
# An approved provision is still only a claim about a preserved source; no legal opinion.
_INC = frozenset(
    {"article", "provision_id", "state", "article_sha256", "review_receipt_sha256", "publication_digests"}
)
_SKIPPED = frozenset({"article", "provision_id", "state", "reason"})
_MAX_COMPONENTS = 64
_MAX_PROVISIONS = 10000
_MAX_EVIDENCE_OBJECT_BYTES = 40 * 1024 * 1024


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical(obj: object) -> bytes:
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def _unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(items)
    if len(result) != len(items):
        raise CorpusError("duplicate key in reviewed metadata")
    return result


def _parse(raw: bytes, limit: int = 1024 * 1024) -> dict[str, Any]:
    if len(raw) > limit:
        raise CorpusError("reviewed metadata byte bound")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise CorpusError("invalid reviewed JSON") from exc
    if not isinstance(data, dict):
        raise CorpusError("reviewed metadata must be an object")
    return data


def _id(x: object) -> str:
    if not isinstance(x, str) or not _ID.fullmatch(x) or ".." in x or "//" in x:
        raise CorpusError("invalid reviewed identity")
    return x


def _sha(x: object) -> str:
    if not isinstance(x, str) or not _D.fullmatch(x):
        raise CorpusError("exact digest required")
    return x


@lru_cache(maxsize=1)
def _fixture_digests() -> tuple[frozenset[str], frozenset[str]]:
    originals: set[str] = set()
    snippets: set[str] = set()
    for b in build_belgian_reference_bundles(include_practitioner_wer=True):
        originals.add(digest(b.original_bytes))
        spans, _ = split_official_capture(b.original_bytes.decode(), artifact_kind="synthetic")
        snippets.update(digest(x.encode()) for x in spans.values())
    return frozenset(originals), frozenset(snippets)


def _indexed_spans(b: BelgianSourceBundle) -> dict[str, tuple[int, int, str]]:
    """Unicode offsets in exact original text or exact reviewed PDF layout; no inferred OCR."""
    text = b.original_text_layer if b.source_artifact_kind == PDF_KIND else b.original_bytes.decode("utf-8")
    if b.source_artifact_kind == HTML_KIND:
        try:
            text = static_html_layer(b.original_bytes, b.language)
        except ValueError as exc:
            raise CorpusError("HTML layout requires independent review") from exc
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    result: dict[str, tuple[int, int, str]] = {}
    i = 0
    while i < len(lines):
        match = _ARTICLE_HEAD_RE.match(lines[i])
        if match is None:
            i += 1
            continue
        article = match.group(1)
        j = i + 1
        while j < len(lines) and not _ARTICLE_HEAD_RE.match(lines[j]) and not is_structural_title(lines[j]):
            j += 1
        if article in result:
            raise CorpusError("ambiguous repeated publisher heading")
        start, end = offsets[i], offsets[j]
        result[article] = (start, end, text[start:end])
        i = j
    return result


@dataclass(frozen=True)
class ReviewedCandidate:
    pack_bytes: bytes
    manifest_bytes: bytes

    @property
    def manifest_sha256(self) -> str:
        return digest(self.manifest_bytes)


class RegistryResource(Protocol):
    @property
    def document_id(self) -> str: ...
    @property
    def act(self) -> str: ...
    @property
    def subdivision(self) -> str: ...
    @property
    def language(self) -> str: ...
    @property
    def url(self) -> str: ...
    @property
    def representation(self) -> str: ...
    def permitted(self, operation: str, *, on: date) -> bool: ...


def build_reviewed_candidate(
    bundles: Sequence[BelgianSourceBundle],
    *,
    plan_bytes: bytes,
    expected_plan_sha256: str,
    read_evidence: Callable[[str], bytes],
    resolve_resource: Callable[[str], RegistryResource],
) -> ReviewedCandidate:
    """No networking, installation or activation. A complete source is preserved for every excerpt."""
    if digest(plan_bytes) != _sha(expected_plan_sha256):
        raise CorpusError("independent reviewed plan digest mismatch")
    plan = _parse(plan_bytes)
    multiera = plan.get("schema") == "caseproof-reviewed-input-v2"
    fields = {"schema", "pack_version", "components"} | ({"chosen_versions"} if multiera else set())
    if set(plan) != fields or (not multiera and plan["schema"] != "caseproof-reviewed-input-v1"):
        raise CorpusError("unknown reviewed input schema")
    chosen = plan.get("chosen_versions", {})
    if not isinstance(chosen, dict) or (multiera and not chosen):
        raise CorpusError("explicit act edition required")
    defaults = {_id(act): _id(version) for act, version in chosen.items()}
    pack_version = _id(plan["pack_version"])
    components = plan["components"]
    if not isinstance(components, list) or not 1 <= len(components) <= _MAX_COMPONENTS:
        raise CorpusError("component inventory bound")
    if len(bundles) > _MAX_COMPONENTS:
        raise CorpusError("source count bound")
    sources: dict[tuple[str, str, str, str], BelgianSourceBundle] = {
        (b.act, b.book, b.language, b.version): b for b in bundles
    }
    review_day = datetime.now(UTC).date()
    if len(sources) != len(bundles):
        raise CorpusError("duplicate input source identity")

    evidence_cache: dict[str, bytes] = {}
    evidence_bytes = 0

    def read(raw_digest: object) -> bytes:
        nonlocal evidence_bytes
        d = _sha(raw_digest)
        if d in evidence_cache:
            return evidence_cache[d]
        try:
            data = read_evidence(d)
        except (KeyError, OSError) as exc:
            raise CorpusError("evidence object missing") from exc
        if not isinstance(data, bytes) or len(data) > _MAX_EVIDENCE_OBJECT_BYTES or digest(data) != d:
            raise CorpusError("evidence object missing or changed")
        evidence_bytes += len(data)
        if evidence_bytes > 128 * 1024 * 1024 or len(evidence_cache) >= 50000:
            raise CorpusError("aggregate evidence bound")
        evidence_cache[d] = data
        return data

    selected: list[BelgianSourceBundle] = []
    coverage: list[dict[str, Any]] = []
    verified: list[dict[str, Any]] = []
    pins: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()
    editions_seen: set[tuple[str, str, str, str]] = set()
    scopes_by_resource: dict[str, tuple[str, str, str]] = {}
    bilingual: dict[tuple[str, str, str], dict[str, set[str]]] = {}
    identity_ids: dict[tuple[str, str, str], str] = {}
    keys_by_pid: dict[str, tuple[str, str, str]] = {}
    seen_id_by_lang: set[tuple[str, str, str]] = set()
    original_langs: dict[str, str] = {}
    known_blobs, known_articles = _fixture_digests()
    total = 0
    for c in components:
        if not isinstance(c, dict) or set(c) != (_FIELDS | ({"record_version"} if multiera else set())):
            raise CorpusError("invalid component plan")
        act, sub, lang, edition, resource = (
            _id(c[k]) for k in ("act", "subdivision", "language", "edition_id", "resource_id")
        )
        version = _id(c["record_version"]) if multiera else pack_version
        component_key = (act, sub, lang, version)
        edition_key = (act, sub, lang, edition)
        if (
            lang not in ("fr", "nl")
            or component_key in seen
            or edition_key in editions_seen
            or resource in scopes_by_resource
            and (not multiera or scopes_by_resource[resource] != (act, sub, lang))
        ):
            raise CorpusError("ambiguous or duplicate source component")
        seen.add(component_key)
        editions_seen.add(edition_key)
        scopes_by_resource[resource] = (act, sub, lang)
        b = sources.pop((act, sub, lang, edition), None)
        provisions = c["provisions"]
        if (
            not isinstance(provisions, list)
            or not provisions
            or (total := total + len(provisions)) > _MAX_PROVISIONS
        ):
            raise CorpusError("provision inventory bound")
        inv = _parse(read(c["inventory_sha256"]))
        locator = {k: c[k] for k in ("act", "subdivision", "language", "edition_id", "resource_id")}
        expected = inv.get("expected_articles")
        if (
            set(inv) != {*locator, "schema", "expected_articles", "table_of_contents_sha256", "reviewer"}
            or inv.get("schema") != "caseproof-reviewed-inventory-v1"
            or not all(inv[k] == v for k, v in locator.items())
            or not isinstance(expected, list)
            or len(expected) != len(provisions)
            or not _id(inv["reviewer"])
        ):
            raise CorpusError("independent inventory not bound to complete component")
        if not read(inv["table_of_contents_sha256"]):
            raise CorpusError("empty independent table of contents")
        states = [p.get("state") for p in provisions if isinstance(p, dict)]
        if len(states) != len(provisions):
            raise CorpusError("malformed provision")
        articles = [p.get("article") for p in provisions]
        if (
            any(not isinstance(a, str) or not _ART.fullmatch(a) for a in articles + expected)
            or len(set(articles)) != len(articles)
            or sorted(articles) != sorted(expected)
        ):
            raise CorpusError("review plan and independent inventory disagree")
        active = "include" in states
        if active and b is None:
            raise CorpusError("reviewed source missing")
        spans: dict[str, tuple[int, int, str]] = {}
        if b is not None:
            if (
                b.parser_aliases
                or b.article_overrides
                or b.included_articles is not None
                or b.effective_from
                or b.effective_to
                or b.amendment_history
                or b.eli_uri not in ("", b.source_uri)
            ):
                raise CorpusError("unapproved selectors, temporal metadata or provenance override")
            if not active:
                raise CorpusError("unnecessary unapproved source supplied")
            original_sha = digest(b.original_bytes)
            if (
                not b.original_bytes
                or len(b.original_bytes) > 32 * 1024 * 1024
                or b.consolidated is not True
                or b.source_artifact_kind not in ("official_text_capture", PDF_KIND, HTML_KIND)
                or original_sha in known_blobs
                or "OFFLINE VERIFICATION FIXTURE" in b.source_notes.upper()
            ):
                raise CorpusError("fixture or unsupported source cannot become reviewed legislation")
            if (
                c["original_sha256"] != original_sha
                or b.source_uri != c["source_uri"]
                or not b.source_uri.startswith("https://")
            ):
                raise CorpusError("source edition, URI or original bytes do not match review")
            if original_langs.setdefault(original_sha, lang) != lang:
                raise CorpusError("shared FR/NL source needs independent language-specific extracts")
            expected_binding = {**locator, "source_uri": b.source_uri, "original_sha256": original_sha}
            acquisition = _parse(read(c["acquisition_receipt_sha256"]))
            rights = _parse(read(c["rights_receipt_sha256"]))
            if (
                acquisition.get("schema") != "caseproof-reviewed-acquisition-v1"
                or not all(acquisition.get(k) == v for k, v in expected_binding.items())
                or acquisition.get("basis") not in {"publisher_https", "local_import"}
                or not _id(acquisition.get("reviewer"))
            ):
                raise CorpusError("provenance review unbound")
            registered = resolve_resource(resource)
            if (
                (registered.act, registered.subdivision, registered.language, registered.url)
                != (act, sub, lang, b.source_uri)
                or registered.representation != "consolidated_text"
                or not all(registered.permitted(op, on=review_day) is True for op in ("store", "extract"))
            ):
                raise CorpusError("registry scope or operations not authorized for candidate preparation")
            capture = _parse(read(acquisition.get("capture_receipt_sha256")))
            expected_capture = {
                "schema": "caseproof-public-source-acquisition-v1",
                "resource_id": resource,
                "document_id": registered.document_id,
                "method": acquisition["basis"],
                "language": lang,
                "source_uri": registered.url,
                "sha256": original_sha,
                "byte_count": len(b.original_bytes),
                "acquired_at": b.acquired_at,
                "status": "identity_matched_pending_review",
                "eligible_for_publication": False,
            }
            expected_media = {
                HTML_KIND: "text/html",
                PDF_KIND: "application/pdf",
                "official_text_capture": "text/plain",
            }[b.source_artifact_kind]
            if capture.get("media_type") != expected_media:
                raise CorpusError("source media type cannot be treated as plain legal text")
            if not all(capture.get(k) == v for k, v in expected_capture.items()):
                raise CorpusError(
                    "acquisition does not bind the preserved bytes, language or document identity"
                )
            if (
                rights.get("schema") != "caseproof-reviewed-pack-build-rights-v1"
                or not all(rights.get(k) == v for k, v in expected_binding.items())
                or rights.get("prepare_unpublished_candidate") is not True
                or not _id(rights.get("reviewer"))
            ):
                raise CorpusError("candidate preparation not expressly permitted")
            if not read(rights.get("decision_evidence_sha256")):
                raise CorpusError("missing rights evidence")
            spans = _indexed_spans(b)
            if set(spans) - set(expected):
                raise CorpusError("parsed headings absent from independent inventory")
        elif any(
            c[k] is not None
            for k in ("rights_receipt_sha256", "acquisition_receipt_sha256", "original_sha256", "source_uri")
        ):
            raise CorpusError("pending-only component cannot claim reviewed source")
        counts: Counter[str] = Counter()
        missing: list[dict[str, str]] = []
        included: list[str] = []
        for p in provisions:
            state = p["state"]
            if state not in {"include", "excluded", "repealed", "pending_review"}:
                raise CorpusError("unsupported provision state")
            a, pid = p["article"], _id(p["provision_id"])
            if (
                identity_ids.setdefault((act, sub, a), pid) != pid
                or (pid, lang, version) in seen_id_by_lang
                or keys_by_pid.setdefault(pid, (act, sub, a)) != (act, sub, a)
            ):
                raise CorpusError("ambiguous bilingual provision identity")
            seen_id_by_lang.add((pid, lang, version))
            bilingual.setdefault((act, sub, version), {}).setdefault(lang, set()).add(pid)
            counts[state] += 1
            if state != "include":
                if set(p) != _SKIPPED:
                    raise CorpusError("missing explicit exclusion")
                missing.append(
                    {"article": a, "state": state, "reason": _id(p["reason"]), "provision_id": pid}
                )
                continue
            if b is None or set(p) != _INC or a not in spans:
                raise CorpusError("reviewed article absent or not bound")
            start, end, span = spans[a]
            if re.search(r"(?m)^[ \t]*(?:\[\d+\]|\(\d+\))\s|  {3,}(?:Art\.|Article|Artikel)\s+\d", span):
                raise CorpusError("ambiguous footnote or bilingual column requires reviewed separate source")
            article_text = _ws(strip_footers(span) if b.source_artifact_kind == PDF_KIND else span)
            article_sha = digest(article_text.encode())
            if article_sha in known_articles:
                raise CorpusError("reference summary cannot become reviewed legislation")
            if _sha(p["article_sha256"]) != article_sha:
                raise CorpusError("article hash mismatch")
            pub = p["publication_digests"]
            if (
                not isinstance(pub, list)
                or len(pub) > 32
                or any(not _D.fullmatch(str(x)) for x in pub)
                or len(set(pub)) != len(pub)
            ):
                raise CorpusError("invalid publication evidence links")
            for d in pub:
                if not read(d):
                    raise CorpusError("missing publication evidence")
            reviewer = _parse(read(p["review_receipt_sha256"]))
            if (
                reviewer.get("schema") != "caseproof-reviewed-span-v1"
                or not _id(reviewer.get("reviewer"))
                or not all(
                    reviewer.get(k) == v
                    for k, v in {
                        **locator,
                        "original_sha256": c["original_sha256"],
                        "article_sha256": article_sha,
                        "article": a,
                        "provision_id": pid,
                        "start": start,
                        "end": end,
                        "span_sha256": digest(span.encode()),
                        "publication_digests": pub,
                    }.items()
                )
            ):
                raise CorpusError("review not bound to exact source span")
            included.append(a)
            verified.append(
                {
                    **locator,
                    "pack_version": version,  # Record key; for v1 this was the common pack label.
                    **({"record_version": version} if multiera else {}),
                    "article": a,
                    "provision_id": pid,
                    "original_sha256": c["original_sha256"],
                    "article_sha256": article_sha,
                    "publication_digests": sorted(pub),
                    "review_receipt_sha256": p["review_receipt_sha256"],
                    "start": start,
                    "end": end,
                    "span_sha256": digest(span.encode()),
                    "span_basis": "pdf_layout_layer"
                    if b.source_artifact_kind == PDF_KIND
                    else ("static_html_layer" if b.source_artifact_kind == HTML_KIND else "utf8_capture"),
                    "basis": "consolidation_only",
                    "rights_receipt_sha256": c["rights_receipt_sha256"],
                }
            )
        if b is not None:
            selected.append(replace(b, version=version, included_articles=tuple(sorted(included))))
        pins.append({k: c[k] for k in c if k != "provisions"})
        coverage.append(
            {
                **locator,
                **({"record_version": version} if multiera else {}),
                "expected": len(expected),
                "loaded": counts["include"],
                "excluded": counts["excluded"],
                "repealed": counts["repealed"],
                "pending_review": counts["pending_review"],
                "not_included": sorted(missing, key=lambda x: x["article"]),
            }
        )
    if sources or not selected:
        raise CorpusError("unplanned source or empty candidate")
    if multiera:
        # Never choose "latest". Every known book has an explicit default inventory in both languages;
        # a missing translation is a declared pending/excluded row, never a sibling-language fallback.
        if set(defaults) != {a for a, _, _ in bilingual} or set(defaults.items()) - {
            (b.act, b.version) for b in selected
        }:
            raise CorpusError("act default absent from acquired editions")
        for (act, sub, _), pair in bilingual.items():
            if pair.keys() != {"fr", "nl"} or pair["fr"] != pair["nl"]:
                raise CorpusError("explicit bilingual provision inventory required for each edition")
            if (act, sub, defaults[act]) not in bilingual:
                raise CorpusError("act default does not account for every subdivision")
    packed = ingest_belgian_sources_to_pack(selected, chosen_versions=defaults)
    actual = {(r.act, r.language, r.article, r.version): r.derived_sha256 for r in packed.config.records}
    expected_hashes = {
        (r["act"], r["language"], r["article"], r["pack_version"]): r["article_sha256"] for r in verified
    }
    if len(expected_hashes) != len(verified) or actual != expected_hashes:
        raise CorpusError("serialized corpus changed reviewed coverage")
    manifest = {
        "schema": MULTI_ERA if multiera else ALGORITHM,
        **({"chosen_versions": defaults} if multiera else {}),
        "state": "unpublished_candidate",
        "pack_version": pack_version,
        "reviewed_input_sha256": expected_plan_sha256,
        "parser_build": "be-line-binding-v2",
        "logical_pack_sha256": packed.pack_sha256,
        "serialized_pack_sha256": digest(packed.pack_bytes),
        "components": sorted(pins, key=canonical),
        "coverage": sorted(coverage, key=canonical),
        "provisions": sorted(verified, key=canonical),
    }
    return ReviewedCandidate(packed.pack_bytes, canonical(manifest))


def read_candidate_manifest(candidate: ReviewedCandidate, *, trusted_manifest_sha256: str) -> dict[str, Any]:
    """Read pinned metadata only; do not extract source bytes before checking current use rights."""
    if digest(candidate.manifest_bytes) != _sha(trusted_manifest_sha256):
        raise CorpusError("candidate manifest does not match external pin")
    m = _parse(candidate.manifest_bytes, 16 * 1024 * 1024)
    if (
        m.get("schema") not in (ALGORITHM, MULTI_ERA)
        or m.get("state") != "unpublished_candidate"
        or not isinstance(m.get("provisions"), list)
        or not m["provisions"]
    ):
        raise CorpusError("invalid candidate metadata")
    return m


def check_pack_declarations(manifest: dict[str, Any], config: LegalCorpusConfig) -> None:
    """The reviewed choice must describe exactly what the frozen verifier will use."""
    if manifest.get("schema") == MULTI_ERA and (
        manifest.get("chosen_versions") != dict(config.chosen_versions)
        or any(p.get("record_version") != p.get("pack_version") for p in manifest["provisions"])
    ):
        raise CorpusError("multi-era default or reviewed record not bound to transport")


def reopen_reviewed_candidate(
    candidate: ReviewedCandidate, *, trusted_manifest_sha256: str
) -> dict[str, Any]:
    m = read_candidate_manifest(candidate, trusted_manifest_sha256=trusted_manifest_sha256)
    if m.get("serialized_pack_sha256") != digest(candidate.pack_bytes):
        raise CorpusError("candidate transport or logical identity mismatch")
    config = decode_corpus_pack(candidate.pack_bytes)
    if m.get("logical_pack_sha256") != config.pack_sha256:
        raise CorpusError("candidate transport or logical identity mismatch")
    check_pack_declarations(m, config)
    return m
