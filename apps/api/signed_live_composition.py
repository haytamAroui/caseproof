"""Environment composition for the live signed workbench ports.

Wires LiveSignedBriefPublisher and LiveSignedReviewRecord into the
development app, and the bearer-bound ports (check store, review ledger,
checker, review workspace, source library, original reader) per request,
when, and only when, explicit configuration is present.
Absent configuration returns None so the app keeps its fail-closed 503
development semantics; nothing here creates accounts, keys or data, and the
live RPC surface is only reachable through the pinned transport with a
signed-user bearer. The publishable key is configuration, never a secret:
service keys are rejected by the transport itself.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from application.litigation.legal_decision_contract import RUBRIC_VERSION_V6
from apps.api.litigation_check_service import AuthorizedLitigationChecker
from apps.api.litigation_original_reader import AuthorizedOriginalReader
from apps.api.litigation_review_workspace import ReviewLedger, SignedReviewWorkspace
from apps.api.luna_run_ledger import ReviewRunLedger
from apps.api.requesty_legal_review import (
    Post,
    _transport,
    make_requesty_dossier_advisor,
    make_requesty_transport,
)
from apps.api.requesty_multipass_adapter import (
    DEFAULT_LUNA_TIMEOUT_SECONDS,
    ScopedReleaseLookup,
    make_requesty_luna_multipass_advisor,
    validate_luna_timeout,
)
from apps.api.review_content_grants import ReviewContentGrantStore
from apps.api.signed_supabase_brief_publisher import LiveSignedBriefPublisher
from apps.api.signed_supabase_check_store import LiveMatterCheckStore
from apps.api.signed_supabase_facts import LiveMatterFacts
from apps.api.signed_supabase_flags import LivePassageFlags
from apps.api.signed_supabase_originals import SignedOriginalsStorage
from apps.api.signed_supabase_review_ledger import LiveReviewLedger
from apps.api.signed_supabase_review_record import LiveSignedReviewRecord
from apps.api.signed_supabase_rpc import API_KEY, call_rpc
from apps.api.signed_supabase_source_library import SignedSourceLibrary
from apps.api.supabase_auth_verifier import (
    HttpsSupabaseUserLookup,
    SupabaseAuthUserVerifier,
)
from apps.api.supabase_config import resolve_target, supabase_auth_issuer

if TYPE_CHECKING:
    from application.litigation.legal_references import LegalCorpusConfig

__all__ = [
    "LiveWorkbenchPorts",
    "RequestWorkbench",
    "assemble_live_workbench",
    "assemble_request_workbench",
    "capped_ai_transport",
    "dossier_ai_classification_provider",
    "dossier_ai_eligible_provider",
    "live_signed_ports",
    "packaged_opt_in_deep_review_ports",
]

_PUBLISHABLE_ENV = "CASEPROOF_SUPABASE_PUBLISHABLE_KEY"
# Off by default. "limited-v1" enables the existing resource-limited product parser (pypdf text layer, no OCR) for PDF/DOCX
# previews, so text-layer PDFs get page-anchored text. Without it, PDF/DOCX stay "partial" (parser_lineage_not_integrated).
_PARSER_ENV = "CASEPROOF_SIGNED_SOURCE_PARSER"
_SIGNING_KEY_ENV = "CASEPROOF_REVIEW_RECORD_SIGNING_KEY_HEX"


@dataclass(frozen=True)
class LiveWorkbenchPorts:
    """Ports the live adapters cover, plus those still missing an adapter.

    missing names the port protocols with no live implementation yet; the
    caller must refuse to start rather than silently mix live and disposable
    backends on the same matter.
    """

    publisher: LiveSignedBriefPublisher
    review_record: LiveSignedReviewRecord
    missing: tuple[str, ...]


# Ports assemble_live_workbench cannot build from the environment alone:
# they are bound to one verified request bearer, so they are assembled by
# assemble_request_workbench instead. None remains without a live adapter.
_MISSING_PORTS: tuple[str, ...] = ()


@dataclass(frozen=True)
class RequestWorkbench:
    """Every live port bound to ONE verified request bearer.

    The checker publishes to the exact ledger the workspace records into;
    the store re-derives every digest from verified bytes. Never mix these
    with disposable backends on the same matter.
    """

    store: LiveMatterCheckStore
    ledger: LiveReviewLedger
    checker: AuthorizedLitigationChecker
    workspace: SignedReviewWorkspace
    library: SignedSourceLibrary
    originals: AuthorizedOriginalReader


def legal_corpus_provider(
    environ: Mapping[str, str], *,
    released_selection_for: Callable[[str, Path, str | None], LegalCorpusConfig | None] | None = None,
) -> Callable[[str], LegalCorpusConfig | None]:
    """Per-matter corpus choice, explicit: CASEPROOF_LEGAL_CORPUS_BY_CASE is a
    JSON object mapping a case id to a corpus directory, or
    CASEPROOF_LEGAL_CORPUS_MAP_FILE points to a JSON file with that mapping.
    A matter not listed has no corpus (its articles are reported unchecked);
    there is no default."""
    from application.litigation.corpus import CorpusError
    from application.litigation.edition_resolution import load_reviewed_editions
    from application.litigation.legal_references import load_corpus_config
    from infrastructure.legal_sources.reviewed_access import from_environ

    library = from_environ(environ)
    if library is not None and (released_selection_for is not None or environ.get("CASEPROOF_LEGAL_CORPUS_FIXTURE_MODE")):
        raise ValueError("choose a single governed statutory source provider")
    synthetic_rehearsal = environ.get("CASEPROOF_REVIEWED_LAW_SYNTHETIC_ACCEPTANCE") == "YES"
    if synthetic_rehearsal and resolve_target(environ).profile not in {"development", "disposable-test"}:
        raise ValueError("reviewed synthetic releases are restricted to DEV or disposable-test")

    raw = environ.get("CASEPROOF_LEGAL_CORPUS_BY_CASE", "").strip()
    raw_map_file = environ.get("CASEPROOF_LEGAL_CORPUS_MAP_FILE", "").strip()
    if raw and raw_map_file:
        raise ValueError("choose either CASEPROOF_LEGAL_CORPUS_BY_CASE or CASEPROOF_LEGAL_CORPUS_MAP_FILE")

    mapping: dict[str, str] = {}
    map_path: Path | None = None
    if raw:
        try:
            decoded = json.loads(raw)
        except ValueError:
            raise ValueError("CASEPROOF_LEGAL_CORPUS_BY_CASE must be JSON") from None
        if not isinstance(decoded, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in decoded.items()):
            raise ValueError("CASEPROOF_LEGAL_CORPUS_BY_CASE must map case id to directory")
        mapping = decoded
    elif raw_map_file:
        candidate = Path(raw_map_file)
        if not candidate.is_absolute() or candidate.is_symlink():
            raise ValueError("CASEPROOF_LEGAL_CORPUS_MAP_FILE must be an absolute non-symlink path")
        map_path = candidate

    # Optional operator-approved catalogue hashes. No request parameter, URL or unreviewed
    # file in a corpus directory can activate historical selection. Distinct from dataset consent.
    try:
        edition_pins = json.loads(environ.get("CASEPROOF_EDITION_CATALOG_PINS", "{}"))
    except ValueError:
        raise ValueError("invalid CASEPROOF_EDITION_CATALOG_PINS") from None
    if not isinstance(edition_pins, dict) or not all(
        isinstance(key, str) and key and isinstance(pin, str) and re.fullmatch(r"[a-f0-9]{64}", pin)
        for key, pin in edition_pins.items()
    ):
        raise ValueError("CASEPROOF_EDITION_CATALOG_PINS must map matter IDs to SHA-256 pins")
    fixture = environ.get("CASEPROOF_LEGAL_CORPUS_FIXTURE_MODE", "")
    if fixture and (fixture != "synthetic-only" or resolve_target(environ).profile != "disposable-test"):
        raise ValueError("synthetic corpus mode requires an explicit disposable-test target")


    def _current_map() -> dict[str, str]:
        if map_path is None:
            return mapping
        if map_path.is_symlink():
            raise CorpusError("CASEPROOF_LEGAL_CORPUS_MAP_FILE must not be a symlink")
        if not map_path.exists():
            return {}
        try:
            decoded = json.loads(map_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise CorpusError("CASEPROOF_LEGAL_CORPUS_MAP_FILE must contain valid JSON") from None
        if not isinstance(decoded, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in decoded.items()):
            raise CorpusError("CASEPROOF_LEGAL_CORPUS_MAP_FILE must map case id to directory")
        return decoded

    def provider(case_id: str) -> LegalCorpusConfig | None:
        directory = _current_map().get(str(case_id))
        held = library is not None and case_id in library.pins
        if directory is not None and held:
            raise CorpusError("ambiguous matter release configuration")
        if directory is None and not held:
            if case_id in edition_pins:
                raise CorpusError("dated catalogue has no approved matter release")
            return None
        pin = edition_pins.get(str(case_id))
        if not fixture:
            # A directory, a matching SHA or a dated sidecar is NOT governance approval.
            # The operator's release service must check current authority on every access.
            config: LegalCorpusConfig | None
            if held and library is not None:
                config = library.select(case_id)
            elif released_selection_for is not None and directory is not None:
                config = released_selection_for(str(case_id), Path(directory), pin)
            else:
                raise CorpusError("no approved matter-scoped corpus release")
            if (config is None or config.failures or not config.records
                    or (config.synthetic_test_dataset and not (held and synthetic_rehearsal))
                    or not re.fullmatch(r"[a-f0-9]{64}", config.reviewed_manifest_sha256 or "")
                    or any(r.source_artifact_kind == "synthetic" or r.source_uri.startswith("urn:synthetic:")
                           or r.source_uri.startswith("https://fixture.invalid/")
                           or "offline verification fixture" in r.source_notes.lower() for r in config.records)
                    or (config.edition_catalog.sha256 if config.edition_catalog else None) != pin):
                raise CorpusError("approved corpus release missing or mismatched")
            return config
        # The old file format remains readable only in the explicit disposable fixture lane
        # (or in the dedicated offline tools). It never becomes a publication or pilot release.
        if directory is None:
            raise CorpusError("disposable fixture has no source directory")
        config = load_corpus_config(Path(directory))
        if (config.failures or not config.records or
                not all(r.source_uri.startswith("urn:synthetic:") or r.source_uri.startswith("https://fixture.invalid/")
                        for r in config.records)):
            raise CorpusError("disposable fixture needs explicit synthetic source identities")
        if pin:
            catalog = load_reviewed_editions(Path(directory), expected_sha256=pin, corpus_pack_sha256=config.pack_sha256)
            config = replace(config, edition_catalog=catalog)
        return replace(config, synthetic_test_dataset=True)

    return provider


def assemble_request_workbench(environ: Mapping[str, str], bearer: str) -> RequestWorkbench:
    """Assemble the bearer-bound live ports, refusing silently-mixed boots."""
    publishable = environ.get(_PUBLISHABLE_ENV, "")
    if not publishable:
        raise ValueError(f"{_PUBLISHABLE_ENV} required for the live workbench")
    if not API_KEY.fullmatch(publishable):
        raise ValueError("CASEPROOF_SUPABASE_PUBLISHABLE_KEY must be a publishable key")
    if not isinstance(bearer, str) or not 0 < len(bearer) <= 8192:
        raise ValueError("verified request bearer required")
    target = resolve_target(environ)
    if target != resolve_target():
        raise ValueError("Workbench and process Supabase targets differ")
    project_ref = target.project_ref
    storage = SignedOriginalsStorage(
        publishable_key=publishable, project_ref=project_ref, bucket=target.bucket
    )
    library = SignedSourceLibrary(storage=storage)
    parser_mode = environ.get(_PARSER_ENV, "")
    if parser_mode not in ("", "limited-v1"):
        raise ValueError(f"{_PARSER_ENV} must be empty or limited-v1")
    indexer = None
    if parser_mode == "limited-v1":
        from application.litigation.library import EvidenceIndexer
        from infrastructure.parsers.limited import LimitedDocumentParser
        indexer = EvidenceIndexer(LimitedDocumentParser())
    store = LiveMatterCheckStore(
        call_rpc=call_rpc, publishable_key=publishable, bearer=bearer, library=library, indexer=indexer
    )
    ledger = LiveReviewLedger(
        call_rpc=call_rpc, publishable_key=publishable, bearer=bearer
    )
    verifier = SupabaseAuthUserVerifier(
        project_ref=project_ref,
        user_lookup=HttpsSupabaseUserLookup(
            project_ref=project_ref, publishable_key=publishable
        ),
    )
    checker = AuthorizedLitigationChecker(
        verifier=verifier, store=store,
        issuer=supabase_auth_issuer(project_ref),
        audience="authenticated", publisher=ledger,
        legal_corpus_for=legal_corpus_provider(environ),
        passage_flags_for=lambda b: LivePassageFlags(
            call_rpc=call_rpc, publishable_key=publishable, bearer=b),
        fact_ledger_for=lambda b: LiveMatterFacts(
            call_rpc=call_rpc, publishable_key=publishable, bearer=b),
    )
    # M2LedgerState carries revision+packet and satisfies ReviewState
    # structurally; the ledger keeps its richer return type for callers.
    workspace_ledger = cast(ReviewLedger, ledger)
    return RequestWorkbench(
        store=store,
        ledger=ledger,
        checker=checker,
        workspace=SignedReviewWorkspace(checker, workspace_ledger),
        library=library,
        originals=AuthorizedOriginalReader(checker, storage),
    )


def signed_dev_app_ports(
    environ: Mapping[str, str], *, content_release_lookup: ScopedReleaseLookup | None = None,
    deep_review_post: Post = _transport,
) -> dict[str, Any]:
    """Keyword arguments that install the SIGNED workbench into the dev app.

    Explicit opt-in (CASEPROOF_SIGNED_WORKBENCH_DEV=YES) and a publishable key
    are both required; otherwise nothing is installed. Construction performs no
    network call: every adapter calls Supabase only when a request arrives with
    a verified bearer. Shared DEV credentials are used only by running the app.
    """
    if environ.get("CASEPROOF_SIGNED_WORKBENCH_DEV") != "YES":
        return {}
    key = environ.get("CASEPROOF_DEV_PUBLISHABLE_KEY", "")
    if not key:
        raise ValueError("signed workbench requires CASEPROOF_DEV_PUBLISHABLE_KEY")
    env = {**environ, _PUBLISHABLE_ENV: key}
    ports = live_signed_ports(env)
    if ports is None:
        raise ValueError("signed workbench requires a publishable key")
    publisher, record = ports
    library = SignedSourceLibrary(storage=SignedOriginalsStorage(publishable_key=key))
    from apps.api.signed_live_brief_composer import ComposedSignedBriefPublisher

    return {
        **_signed_deep_review_ports(env, content_release_lookup, deep_review_post),
        "signed_originals": library,
        "signed_brief_publisher": ComposedSignedBriefPublisher(
            library=library, publisher=publisher, publishable_key=key),
        "signed_review_record": record,
        "signed_workbench_factory": lambda bearer: assemble_request_workbench(env, bearer),
    }


_ALLOWED_AI_CLASSIFICATIONS = frozenset(
    {"confidential_client", "synthetic_demo", "approved_anonymized_pilot"}
)
_PERMITTED_AI_CLASSIFICATIONS = frozenset({"synthetic_demo", "approved_anonymized_pilot"})
_AI_CLASSIFICATION_CEILINGS: dict[str, frozenset[str]] = {
    "confidential_client": frozenset(),
    "synthetic_demo": frozenset({"synthetic_demo"}),
    "approved_anonymized_pilot": frozenset({"synthetic_demo", "approved_anonymized_pilot"}),
}
_MAX_CLASSIFICATION_MAP_BYTES = 1_048_576


def _is_canonical_nonzero_uuid(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = UUID(value)
    except (TypeError, ValueError, AttributeError):
        return False
    return str(parsed) == value and parsed.int != 0


def _validate_dossier_classification_map(decoded: object) -> dict[str, str]:
    if not isinstance(decoded, dict):
        raise ValueError("Per-dossier AI classification map must be a JSON object")
    validated: dict[str, str] = {}
    for case_id, level in decoded.items():
        if not _is_canonical_nonzero_uuid(case_id):
            raise ValueError("Per-dossier AI classification keys must be canonical UUIDs")
        if not isinstance(level, str) or level not in _ALLOWED_AI_CLASSIFICATIONS:
            raise ValueError("Per-dossier AI classification value is invalid")
        validated[case_id] = level
    return validated


def _read_classification_map_file(path: Path) -> dict[str, str]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE must be a regular non-symlink file")
    with path.open("rb") as handle:
        raw = handle.read(_MAX_CLASSIFICATION_MAP_BYTES + 1)
    if len(raw) > _MAX_CLASSIFICATION_MAP_BYTES:
        raise ValueError("CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE exceeds 1 MiB limit")
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError):
        raise ValueError("CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE must be valid UTF-8 JSON") from None
    return _validate_dossier_classification_map(decoded)


def dossier_ai_classification_provider(
    environ: Mapping[str, str],
    *,
    deployment_ceiling: str,
) -> Callable[[str], str]:
    """Server-controlled per-dossier AI classification lookup; unlisted cases fail closed."""
    if deployment_ceiling not in _AI_CLASSIFICATION_CEILINGS:
        raise ValueError("Invalid CASEPROOF_AI_DATA_CLASSIFICATION")
    raw_by_case = environ.get("CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE", "").strip()
    raw_map_file = environ.get("CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE", "").strip()
    if raw_by_case and raw_map_file:
        raise ValueError(
            "choose either CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE or "
            "CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE"
        )
    if not raw_by_case and not raw_map_file:
        raise ValueError(
            "Packaged opt-in AI requires per-dossier server classification via "
            "CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE or "
            "CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE"
        )
    static_map: dict[str, str] | None = None
    map_path: Path | None = None
    if raw_by_case:
        try:
            decoded = json.loads(raw_by_case)
        except ValueError:
            raise ValueError("CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE must be valid JSON") from None
        static_map = _validate_dossier_classification_map(decoded)
    else:
        candidate = Path(raw_map_file)
        if not candidate.is_absolute() or candidate.is_symlink():
            raise ValueError(
                "CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE must be an absolute non-symlink path"
            )
        if candidate.exists():
            _read_classification_map_file(candidate)
        map_path = candidate

    def classification_for(case_id: str) -> str:
        if not _is_canonical_nonzero_uuid(case_id):
            return "confidential_client"
        if static_map is not None:
            return static_map.get(case_id, "confidential_client")
        assert map_path is not None
        try:
            current_map = _read_classification_map_file(map_path)
        except (OSError, ValueError):
            return "confidential_client"
        return current_map.get(case_id, "confidential_client")

    return classification_for


def dossier_ai_eligible_provider(
    environ: Mapping[str, str],
    *,
    deployment_ceiling: str,
) -> Callable[[str], bool]:
    """Return True iff the server-assigned dossier class is within the deployment ceiling."""
    classify = dossier_ai_classification_provider(environ, deployment_ceiling=deployment_ceiling)
    allowed = _AI_CLASSIFICATION_CEILINGS[deployment_ceiling]

    def is_eligible(case_id: str) -> bool:
        return classify(case_id) in allowed

    return is_eligible


def capped_ai_transport(
    ledger: ReviewRunLedger,
    post: Post,
    *,
    budget_key: str,
    max_calls: int,
) -> Post:
    """One durable allowance across matters, revisions, models and workers; zero auto-retries."""
    allowance = ledger.budget(budget_key, max_calls, {})

    def send(key: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not allowance.reserve("attempt"):
            raise RuntimeError("combined AI call allowance exhausted")
        return post(key, url, payload)

    return send


def capped_synthetic_transport(ledger: ReviewRunLedger, post: Post) -> Post:
    """One durable allowance across both languages, revisions, models and workers."""
    return capped_ai_transport(ledger, post, budget_key="synthetic-fr-nl-267-v1", max_calls=12)


def _parse_strict_int(raw: str, name: str, *, minimum: int, maximum: int) -> int:
    if not re.fullmatch(r"[0-9]{1,6}", raw):
        raise ValueError(f"{name} must be an integer between {minimum} and {maximum}")
    value = int(raw)
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer between {minimum} and {maximum}")
    return value


def _build_encrypted_opt_in_ledger(env: Mapping[str, str]) -> ReviewRunLedger:
    dsn = env.get("CASEPROOF_LUNA_POSTGRES_DSN", "").strip() or None
    raw_path = env.get("CASEPROOF_LUNA_LEDGER_PATH", "").strip()
    if (dsn is None) == (not raw_path):
        raise ValueError(
            "Packaged opt-in AI requires exactly one of "
            "CASEPROOF_LUNA_POSTGRES_DSN or CASEPROOF_LUNA_LEDGER_PATH"
        )
    ledger_key = env.get("CASEPROOF_LUNA_LEDGER_FERNET_KEY", "").strip().encode()
    if not ledger_key:
        raise ValueError("CASEPROOF_LUNA_LEDGER_FERNET_KEY required for packaged opt-in AI")
    if dsn is not None:
        return ReviewRunLedger(None, ledger_key, postgres_dsn=dsn)
    ledger_path = Path(raw_path)
    if not ledger_path.is_absolute():
        raise ValueError("CASEPROOF_LUNA_LEDGER_PATH must be an absolute path")
    parent = ledger_path.parent
    if not parent.exists() and not parent.is_symlink():
        grandparent = parent.parent
        if grandparent.is_dir() and not grandparent.is_symlink():
            os.mkdir(parent, 0o700)
            os.chmod(parent, 0o700)
    return ReviewRunLedger(ledger_path, ledger_key)


def packaged_opt_in_deep_review_ports(
    environ: Mapping[str, str],
    *,
    profile: str,
    post: Post = _transport,
) -> dict[str, Any]:
    """Build opt-in AI ports for packaged pilot/disposable deployments (ADR 0046).

    Confidential client dossiers fail closed unless separately authorized.
    Defaults remain off (returns empty mapping, zero AI routes mounted).
    """
    mode = environ.get("CASEPROOF_LUNA_DEEP_REVIEW", "").strip()
    classification = (
        environ.get("CASEPROOF_AI_DATA_CLASSIFICATION", "confidential_client").strip()
        or "confidential_client"
    )
    if classification not in _ALLOWED_AI_CLASSIFICATIONS:
        raise ValueError("Invalid CASEPROOF_AI_DATA_CLASSIFICATION")
    if mode in {"", "off"}:
        return {}
    if mode != "opt-in-pilot-v1":
        raise ValueError("AI deep review must be off or opt-in-pilot-v1 in packaged mode")
    if profile not in {"pilot", "staging", "disposable-test"}:
        raise ValueError(
            "Opt-in AI deep review is only permitted for staging, pilot or disposable-test profiles"
        )
    if classification not in _PERMITTED_AI_CLASSIFICATIONS:
        raise ValueError(
            "Confidential client dossiers are blocked from external AI until separately authorized"
        )
    if profile == "staging":
        if classification != "synthetic_demo":
            raise ValueError("Staging opt-in AI is restricted to synthetic_demo dossiers")
        if (
            not environ.get("CASEPROOF_LUNA_POSTGRES_DSN", "").strip()
            or environ.get("CASEPROOF_LUNA_LEDGER_PATH", "").strip()
        ):
            raise ValueError(
                "Staging opt-in AI requires shared PostgreSQL ledger via CASEPROOF_LUNA_POSTGRES_DSN"
            )
    if environ.get("ENFORCE_DOCUMENT_RIGHTS", "true") != "true":
        raise ValueError("ENFORCE_DOCUMENT_RIGHTS must remain true when opt-in AI is enabled")
    api_key = environ.get("CASEPROOF_REQUESTY_EU_KEY", "").strip()
    if (
        not 16 <= len(api_key) <= 512
        or any(ch.isspace() for ch in api_key)
        or api_key.startswith(("sb_", "eyJ"))
    ):
        raise ValueError("CASEPROOF_REQUESTY_EU_KEY must be a dedicated provider key (>=16 chars)")

    ledger = _build_encrypted_opt_in_ledger(environ)
    max_calls_total = _parse_strict_int(
        environ.get("CASEPROOF_AI_MAX_CALLS_TOTAL", "").strip() or "12",
        "CASEPROOF_AI_MAX_CALLS_TOTAL",
        minimum=1,
        maximum=200,
    )
    from application.litigation.luna_multipass_orchestrator import DEFAULT_MAX_CALLS_TOTAL

    snapshot_cap = _parse_strict_int(
        environ.get("CASEPROOF_LUNA_SNAPSHOT_CALL_CAP", "").strip() or str(DEFAULT_MAX_CALLS_TOTAL),
        "CASEPROOF_LUNA_SNAPSHOT_CALL_CAP",
        minimum=1,
        maximum=DEFAULT_MAX_CALLS_TOTAL,
    )
    effective_snapshot_cap = min(snapshot_cap, max_calls_total)
    budget_key = (
        environ.get("CASEPROOF_AI_BUDGET_KEY", "").strip()
        or f"packaged-{profile}-{classification}-v1"
    )
    if not re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", budget_key):
        raise ValueError("Invalid CASEPROOF_AI_BUDGET_KEY")
    raw_luna_timeout = environ.get("CASEPROOF_LUNA_TIMEOUT_SECONDS", "").strip()
    luna_timeout = validate_luna_timeout(
        float(raw_luna_timeout) if raw_luna_timeout else DEFAULT_LUNA_TIMEOUT_SECONDS
    )
    luna_post = make_requesty_transport(timeout=luna_timeout) if post is _transport else post
    capped_luna_post = capped_ai_transport(
        ledger, luna_post, budget_key=budget_key, max_calls=max_calls_total
    )
    capped_decision_post = capped_ai_transport(
        ledger, post, budget_key=budget_key, max_calls=max_calls_total
    )
    case_eligible = dossier_ai_eligible_provider(environ, deployment_ceiling=classification)
    native_store = ReviewContentGrantStore(ledger, fixture_scope=None, case_eligible=case_eligible)
    read_release = native_store.lookup
    multipass = make_requesty_luna_multipass_advisor(
        max_calls_per_snapshot=effective_snapshot_cap,
        api_key=api_key,
        issue_release=lambda b, c, v, s, d: read_release(b, c, v, s, None, d),
        reserve_call=lambda grant, _stage: grant.expires_at > datetime.now(UTC),
        scoped_release_lookup=read_release,
        native_consent=native_store,
        run_ledger=ledger,
        post=capped_luna_post,
        timeout_seconds=luna_timeout,
    )
    return {
        "luna_multipass_advisor": multipass,
        "legal_model_advisor": make_requesty_dossier_advisor(
            api_key=api_key,
            issue_release=read_release,
            reserve_call=multipass.reserve_decision_host,
            post=capped_decision_post,
            rubric_version=RUBRIC_VERSION_V6,
        ),
    }


def _signed_deep_review_ports(env: Mapping[str, str], lookup: ScopedReleaseLookup | None, post: Post) -> dict[str, Any]:
    """Only enable behind a real host lookup for ACTIVE, signed, destination-scoped grants.

    No configuration value grants consent. Use a trusted embedding or the
    native authenticated, rights-enforced local opt-in route, never both.
    """
    mode = env.get("CASEPROOF_LUNA_DEEP_REVIEW", "")
    native = env.get("CASEPROOF_LUNA_NATIVE_CONSENT_DEV") == "YES"
    if mode in {"", "off"}:
        if native:
            raise ValueError("native consent requires explicit signed-local-v1 deep review")
        return {}
    if mode != "signed-local-v1" or (not native and not callable(lookup)):
        raise ValueError("signed deep review requires signed-local-v1 and an active content grant lookup")
    if native and (lookup is not None or not (
        env.get("CASEPROOF_RIGHTS_ENFORCE_DEV") == "YES" or env.get("ENFORCE_DOCUMENT_RIGHTS") == "true"
    )):
        raise ValueError("native consent requires signed rights enforcement and no alternate grant issuer")
    fixture_scope = (env.get("CASEPROOF_LUNA_DEV_TEST_CASE_ID", ""), env.get("CASEPROOF_LUNA_DEV_TEST_BRIEF_ID", ""))
    if native and any(re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", value) is None for value in fixture_scope):
        raise ValueError("native consent must pin one approved synthetic case and frozen draft version")
    key = env.get("CASEPROOF_REQUESTY_EU_KEY", "")
    ledger_path = Path(env.get("CASEPROOF_LUNA_LEDGER_PATH", ""))
    ledger_key = env.get("CASEPROOF_LUNA_LEDGER_FERNET_KEY", "").encode()
    dsn = env.get("CASEPROOF_LUNA_POSTGRES_DSN")
    if dsn is not None and env.get("CASEPROOF_LUNA_LEDGER_PATH"):
        raise ValueError("choose a single Luna ledger backend")
    ledger = ReviewRunLedger(None if dsn is not None else ledger_path, ledger_key, postgres_dsn=dsn)
    raw_luna_timeout = env.get("CASEPROOF_LUNA_TIMEOUT_SECONDS", "").strip()
    luna_timeout = validate_luna_timeout(
        float(raw_luna_timeout) if raw_luna_timeout else DEFAULT_LUNA_TIMEOUT_SECONDS
    )
    luna_post = make_requesty_transport(timeout=luna_timeout) if post is _transport else post
    decision_post = post
    if native:
        luna_post = capped_synthetic_transport(ledger, luna_post)
        decision_post = capped_synthetic_transport(ledger, decision_post)
    native_store = ReviewContentGrantStore(ledger, fixture_scope=fixture_scope) if native else None
    read_release = native_store.lookup if native_store is not None else lookup
    assert read_release is not None
    from application.litigation.luna_multipass_orchestrator import DEFAULT_MAX_CALLS_TOTAL

    cap = int(env.get("CASEPROOF_LUNA_SNAPSHOT_CALL_CAP", str(DEFAULT_MAX_CALLS_TOTAL)))
    if not 0 <= cap <= DEFAULT_MAX_CALLS_TOTAL:
        raise ValueError("invalid snapshot call cap")
    multipass = make_requesty_luna_multipass_advisor(
        max_calls_per_snapshot=cap,
        api_key=key, issue_release=lambda b, c, v, s, d: read_release(b, c, v, s, None, d),
        # Per-stage and total reservations are already enforced in this host's
        # shared atomic journal. Also refuse an expired grant at dispatch.
        reserve_call=lambda grant, _stage: grant.expires_at > datetime.now(UTC),
        scoped_release_lookup=read_release, native_consent=native_store, run_ledger=ledger,
        post=luna_post, timeout_seconds=luna_timeout,
    )
    return {"luna_multipass_advisor": multipass, "legal_model_advisor": make_requesty_dossier_advisor(
        api_key=key, issue_release=read_release, reserve_call=multipass.reserve_decision_host, post=decision_post,
        rubric_version=RUBRIC_VERSION_V6,
    )}


def assemble_live_workbench(environ: Mapping[str, str]) -> LiveWorkbenchPorts:
    """Assemble every live port the workbench can use, refusing silently-mixed boots."""
    ports = live_signed_ports(environ)
    if ports is None:
        raise ValueError(f"{_PUBLISHABLE_ENV} required for the live workbench")
    publisher, record = ports
    return LiveWorkbenchPorts(publisher=publisher, review_record=record, missing=_MISSING_PORTS)


def live_signed_ports(
    environ: Mapping[str, str],
) -> tuple[LiveSignedBriefPublisher, LiveSignedReviewRecord] | None:
    """Build the live ports from explicit configuration, or None.

    A present but malformed publishable key is a configuration error, not a
    reason to fall back silently: running the workbench on the wrong key
    shape would fail closed at call time anyway, so fail here instead.
    """
    publishable = environ.get(_PUBLISHABLE_ENV, "")
    if not publishable:
        return None
    if not API_KEY.fullmatch(publishable):
        raise ValueError("CASEPROOF_SUPABASE_PUBLISHABLE_KEY must be a publishable key")
    signing_key: bytes | None = None
    raw_signing = environ.get(_SIGNING_KEY_ENV, "")
    if raw_signing:
        try:
            signing_key = bytes.fromhex(raw_signing)
        except ValueError:
            raise ValueError("CASEPROOF_REVIEW_RECORD_SIGNING_KEY_HEX must be hex") from None
    publisher = LiveSignedBriefPublisher(call_rpc=call_rpc, publishable_key=publishable)
    record = LiveSignedReviewRecord(
        call_rpc=call_rpc, publishable_key=publishable, signing_key=signing_key
    )
    return publisher, record
