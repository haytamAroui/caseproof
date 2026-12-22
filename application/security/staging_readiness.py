"""Pure-Python staging readiness, compose hardening, backup/restore, and branch-protection checks.

Stdlib-only (C09-A). Never grants approval for confidential client data:
automated technical checks and mandatory human/owner gates remain strictly separate.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from fnmatch import fnmatchcase
from typing import Any

REQUIRED_STAGING_ENV_KEYS: tuple[str, ...] = (
    "CASEPROOF_SUPABASE_PROFILE",
    "CASEPROOF_REQUIRE_EXPLICIT_SUPABASE_REF",
    "CASEPROOF_SUPABASE_PROJECT_REF",
    "CASEPROOF_ORIGINALS_BUCKET",
    "CASEPROOF_SUPABASE_PUBLISHABLE_KEY",
    "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY",
    "CASEPROOF_WRITE_AUTH_HMAC_SECRET",
    "CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS",
    "CASEPROOF_RECEIPT_HMAC_SECRET",
    "CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS",
    "CASEPROOF_PAGE_WORKER_SECRET",
    "CASEPROOF_PROXY_SHARED_SECRET",
    "CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS",
    "CASEPROOF_OCR_WORKER_TOKEN",
    "CASEPROOF_OCR_WORKER_PREVIOUS_TOKENS",
    "CASEPROOF_HTTPS_ORIGIN",
    "CASEPROOF_TLS_CERT_PATH",
    "CASEPROOF_TLS_KEY_PATH",
    "CASEPROOF_STAGING_CONFIG_DIR",
    "CASEPROOF_STAGING_AUDIT_DIR",
    "CASEPROOF_LUNA_DEEP_REVIEW",
    "CASEPROOF_AI_DATA_CLASSIFICATION",
    "CASEPROOF_LUNA_POSTGRES_DSN",
    "CASEPROOF_LUNA_LEDGER_FERNET_KEY",
    "CASEPROOF_REQUESTY_EU_KEY",
)

REQUIRED_RESTORE_RELATIONS: tuple[str, ...] = (
    "caseproof.document_versions",
    "caseproof.dossier_snapshots",
    "caseproof.dossier_releases",
    "caseproof.erasure_receipts",
    "caseproof.source_rights_policies",
    "caseproof.ocr_page_cache",
    "caseproof_luna.spend",
    "caseproof_luna.review_run",
    "caseproof_luna.ledger_identity",
)

SQLITE_RESTORE_TABLES = ("spend", "review_run", "ledger_identity")

SEC_01_16_CONTROLS: tuple[str, ...] = tuple(f"SEC-{idx:02d}" for idx in range(1, 17))

MANDATORY_HUMAN_GATES: tuple[str, ...] = (
    "owner_branch_protection_verified",
    "live_credential_rotation_completed",
    "independent_security_assessment_signed",
    "confidentiality_and_dpa_signed",
    "live_staging_provider_restore_verified",
    "subprocessor_register_signed",
    "practitioner_pilot_validated",
)

_FORBIDDEN_API_ENV_KEYS = (
    "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_SECRET_KEY",
)

_FORBIDDEN_AI_ENV_KEYS = (
    "CASEPROOF_REQUESTY_EU_KEY",
    "REQUESTY_API_KEY",
    "CASEPROOF_LUNA_LEDGER_FERNET_KEY",
    "CASEPROOF_LUNA_LEDGER_PATH",
    "CASEPROOF_LUNA_POSTGRES_DSN",
    "CASEPROOF_AI_DATA_CLASSIFICATION",
    "CASEPROOF_AI_DOSSIER_CLASSIFICATION_BY_CASE",
    "CASEPROOF_AI_DOSSIER_CLASSIFICATION_MAP_FILE",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
)

_SECRET_VALUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("supabase_secret_key", re.compile(r"\bsb_secret_[A-Za-z0-9_-]{8,}")),
    ("supabase_publishable_key", re.compile(r"\bsb_publishable_[A-Za-z0-9_-]{8,}")),
    ("supabase_pat", re.compile(r"\bsbp_[A-Za-z0-9_-]{8,}")),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("requesty_key", re.compile(r"\brq-[A-Za-z0-9_-]{8,}")),
    ("provider_sk_key", re.compile(r"\bsk-[A-Za-z0-9_-]{12,}")),
    ("github_pat", re.compile(r"\b(?:ghp|github_pat)_[A-Za-z0-9_]{12,}")),
    ("private_key_pem", re.compile(r"BEGIN [A-Z0-9 ]*PRIVATE KEY")),
)

_DSN_PASSWORD_RE = re.compile(r"^postgres(?:ql)?://[^:/\s]+:([^@\s]+)@")


def _strip_yaml_comment(raw: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(raw):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or raw[idx - 1].isspace():
                return raw[:idx].rstrip()
    return raw.rstrip()


def _split_inline_items(text: str) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    depth = 0
    for ch in text:
        if escaped:
            current.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_double:
            current.append(ch)
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            current.append(ch)
        elif ch == '"' and not in_single:
            in_double = not in_double
            current.append(ch)
        elif not in_single and not in_double:
            if ch in "[{":
                depth += 1
                current.append(ch)
            elif ch in "]}":
                depth -= 1
                current.append(ch)
            elif ch == "," and depth == 0:
                piece = "".join(current).strip()
                if piece:
                    items.append(piece)
                current = []
            else:
                current.append(ch)
        else:
            current.append(ch)
    tail = "".join(current).strip()
    if tail:
        items.append(tail)
    return items


def _parse_yaml_scalar(value: str) -> Any:
    text = value.strip()
    if text == "{}":
        return {}
    if text == "[]":
        return []
    if text.startswith("[") and text.endswith("]"):
        return [_parse_yaml_scalar(item) for item in _split_inline_items(text[1:-1])]
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        inner = text[1:-1]
        return inner.replace('\\"', '"').replace("\\\\", "\\")
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1].replace("''", "'")
    lower = text.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in {"null", "~"}:
        return None
    if re.fullmatch(r"-?[0-9]+", text):
        return int(text)
    return text


def _split_yaml_mapping(content: str) -> tuple[str, str | None]:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(content):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_double:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            if idx + 1 == len(content) or content[idx + 1].isspace():
                key = content[:idx].strip().strip('"').strip("'")
                rest = content[idx + 1 :].strip()
                return key, (rest if rest != "" else None)
    raise ValueError(f"Unsupported YAML mapping line: {content!r}")


def parse_compose_yaml(text: str) -> dict[str, Any]:
    """Parse a clean subset of Docker Compose YAML without external dependencies."""
    tokens: list[tuple[int, str]] = []
    for raw_line in text.splitlines():
        cleaned = _strip_yaml_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        tokens.append((indent, cleaned.lstrip(" ")))

    def parse_block(index: int, min_indent: int) -> tuple[Any, int]:
        if index >= len(tokens):
            return {}, index
        first_indent, first_content = tokens[index]
        if first_content == "-" or first_content.startswith("- "):
            result_list: list[Any] = []
            while index < len(tokens):
                indent, content = tokens[index]
                if indent < min_indent or indent != first_indent:
                    break
                if not (content == "-" or content.startswith("- ")):
                    break
                remainder = content[2:].strip() if content.startswith("- ") else ""
                index += 1
                if not remainder:
                    if index < len(tokens) and tokens[index][0] > indent:
                        nested, index = parse_block(index, tokens[index][0])
                        result_list.append(nested)
                    else:
                        result_list.append(None)
                else:
                    result_list.append(_parse_yaml_scalar(remainder))
            return result_list, index

        result_dict: dict[str, Any] = {}
        while index < len(tokens):
            indent, content = tokens[index]
            if indent < min_indent or indent != first_indent:
                break
            if content == "-" or content.startswith("- "):
                break
            key, raw_val = _split_yaml_mapping(content)
            index += 1
            if raw_val is None:
                if index < len(tokens) and tokens[index][0] > indent:
                    nested, index = parse_block(index, tokens[index][0])
                    result_dict[key] = nested
                else:
                    result_dict[key] = {}
            else:
                result_dict[key] = _parse_yaml_scalar(raw_val)
        return result_dict, index

    parsed, _ = parse_block(0, 0)
    if not isinstance(parsed, dict):
        raise ValueError("Compose root must be a YAML mapping")
    return parsed


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _service_networks(service: Mapping[str, Any]) -> set[str]:
    nets = service.get("networks")
    if isinstance(nets, list):
        return {str(item) for item in nets}
    if isinstance(nets, dict):
        return {str(key) for key in nets}
    return set()


def _has_hardening_baseline(service: Mapping[str, Any], *, require_limits: bool = True) -> list[str]:
    issues: list[str] = []
    if service.get("read_only") is not True:
        issues.append("read_only_not_true")
    cap_drop = service.get("cap_drop")
    if not isinstance(cap_drop, list) or "ALL" not in cap_drop:
        issues.append("cap_drop_all_missing")
    sec_opt = service.get("security_opt")
    if not isinstance(sec_opt, list) or "no-new-privileges:true" not in sec_opt:
        issues.append("no_new_privileges_missing")
    if not isinstance(service.get("healthcheck"), dict):
        issues.append("healthcheck_missing")
    if require_limits:
        for limit_key in ("pids_limit", "mem_limit", "cpus"):
            if limit_key not in service:
                issues.append(f"{limit_key}_missing")
    return issues


def _service_env(service: Mapping[str, Any]) -> dict[str, Any]:
    env = service.get("environment")
    return dict(env) if isinstance(env, dict) else {}


def audit_compose_stack(prod_yaml: str, staging_yaml: str, nginx_template: str) -> dict[str, Any]:
    """Audit base prod compose, staging overlay, and nginx TLS edge invariants."""
    issues: list[str] = []
    checks: dict[str, bool] = {}

    if "docker.sock" in prod_yaml or "docker.sock" in staging_yaml:
        issues.append("docker_socket_mounted")
    checks["no_docker_socket"] = "docker_socket_mounted" not in issues

    try:
        prod = parse_compose_yaml(prod_yaml)
        staging = parse_compose_yaml(staging_yaml)
    except ValueError as exc:
        return {
            "passed": False,
            "issues": [*issues, f"compose_parse_error: {exc}"],
            "checks": {**checks, "compose_parsed": False},
        }
    checks["compose_parsed"] = True

    prod_services = _as_dict(prod.get("services"))
    staging_services = _as_dict(staging.get("services"))
    networks = _as_dict(prod.get("networks"))

    expected_services = ("ocr-worker", "write-authorizer", "api", "proxy")
    missing_services = [name for name in expected_services if name not in prod_services]
    if missing_services:
        issues.append("missing_prod_services: " + ",".join(missing_services))
    checks["expected_services_present"] = not missing_services

    ocr_net = _as_dict(networks.get("ocr-internal"))
    write_net = _as_dict(networks.get("write-internal"))
    app_net = _as_dict(networks.get("app-internal"))
    internal_nets_ok = (
        ocr_net.get("internal") is True
        and write_net.get("internal") is True
        and app_net.get("internal") is True
    )
    if not internal_nets_ok:
        issues.append("internal_networks_not_isolated")
    checks["internal_networks_isolated"] = internal_nets_ok

    # OCR worker checks (egress denied, zero Supabase/AI env, rotation enabled)
    ocr_issues: list[str] = []
    ocr = _as_dict(prod_services.get("ocr-worker"))
    ocr_nets = _service_networks(ocr)
    if ocr_nets != {"ocr-internal"}:
        ocr_issues.append("ocr_worker_unexpected_networks")
    ocr_env = _service_env(ocr)
    if "CASEPROOF_OCR_WORKER_PREVIOUS_TOKENS" not in ocr_env:
        ocr_issues.append("ocr_worker_rotation_var_missing")
    for key in (*_FORBIDDEN_API_ENV_KEYS, *_FORBIDDEN_AI_ENV_KEYS, "CASEPROOF_SUPABASE_PUBLISHABLE_KEY"):
        if key in ocr_env:
            ocr_issues.append(f"ocr_worker_forbidden_env:{key}")
    ocr_issues.extend(_has_hardening_baseline(ocr))
    checks["ocr_worker_isolated_and_hardened"] = not ocr_issues
    issues.extend(f"ocr_worker:{item}" for item in ocr_issues)

    # Write authorizer checks (holds service key, zero AI, isolated from ocr/app/edge)
    wa_issues: list[str] = []
    wa = _as_dict(prod_services.get("write-authorizer"))
    wa_staging = _as_dict(staging_services.get("write-authorizer"))
    wa_nets = _service_networks(wa)
    if "write-internal" not in wa_nets or wa_nets & {"ocr-internal", "app-internal", "edge"}:
        wa_issues.append("write_authorizer_unexpected_networks")
    wa_env = _service_env(wa) | _service_env(wa_staging)
    for req_key in (
        "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY",
        "CASEPROOF_WRITE_AUTH_HMAC_SECRET",
        "CASEPROOF_WRITE_AUTH_PREVIOUS_HMAC_SECRETS",
    ):
        if req_key not in wa_env:
            wa_issues.append(f"missing_env:{req_key}")
    if wa_env.get("CASEPROOF_LUNA_DEEP_REVIEW") != "off":
        wa_issues.append("ai_not_off")
    if wa_env.get("CASEPROOF_SUPABASE_PROFILE") != "staging":
        wa_issues.append("staging_profile_missing")
    if wa_env.get("CASEPROOF_REQUIRE_EXPLICIT_SUPABASE_REF") != "YES":
        wa_issues.append("explicit_ref_not_required")
    for key in _FORBIDDEN_AI_ENV_KEYS:
        if key in wa_env:
            wa_issues.append(f"forbidden_ai_env:{key}")
    wa_issues.extend(_has_hardening_baseline(wa))
    checks["write_authorizer_isolated_and_hardened"] = not wa_issues
    issues.extend(f"write_authorizer:{item}" for item in wa_issues)

    # API checks (zero service key, isolated OCR & write authorizer, staging guardrails)
    api_issues: list[str] = []
    api = _as_dict(prod_services.get("api"))
    api_staging = _as_dict(staging_services.get("api"))
    api_env = _service_env(api) | _service_env(api_staging)
    for key in _FORBIDDEN_API_ENV_KEYS:
        if key in api_env:
            api_issues.append(f"service_role_key_present:{key}")
    if api_env.get("CASEPROOF_WRITE_AUTHORIZER_MODE") != "isolated-service":
        api_issues.append("write_authorizer_mode_not_isolated")
    if api_env.get("CASEPROOF_OCR_MODE") != "isolated-worker":
        api_issues.append("ocr_mode_not_isolated")
    if api_env.get("CASEPROOF_REQUIRE_HTTPS") != "YES":
        api_issues.append("https_not_required")
    if api_env.get("ENFORCE_DOCUMENT_RIGHTS") != "true":
        api_issues.append("rights_enforcement_disabled")
    for rot_key in (
        "CASEPROOF_RECEIPT_HMAC_PREVIOUS_SECRETS",
        "CASEPROOF_PROXY_PREVIOUS_SHARED_SECRETS",
    ):
        if rot_key not in api_env:
            api_issues.append(f"rotation_var_missing:{rot_key}")
    if api_env.get("CASEPROOF_SUPABASE_PROFILE") != "staging":
        api_issues.append("staging_profile_missing")
    if api_env.get("CASEPROOF_REQUIRE_EXPLICIT_SUPABASE_REF") != "YES":
        api_issues.append("explicit_ref_not_required")
    if api_env.get("CASEPROOF_AI_DATA_CLASSIFICATION") != "synthetic_demo":
        api_issues.append("staging_ai_classification_not_synthetic_demo")
    if not str(api_env.get("CASEPROOF_LUNA_POSTGRES_DSN", "")).strip():
        api_issues.append("staging_postgres_ledger_missing")
    if str(api_env.get("CASEPROOF_LUNA_LEDGER_PATH", "")).strip() != "":
        api_issues.append("staging_sqlite_ledger_forbidden")
    api_volumes = api_staging.get("volumes")
    if not isinstance(api_volumes, list) or not any(
        isinstance(vol, str) and "/etc/caseproof/staging:ro" in vol for vol in api_volumes
    ):
        api_issues.append("staging_config_ro_mount_missing")
    api_issues.extend(_has_hardening_baseline(api))
    checks["api_hardened_and_staging_locked"] = not api_issues
    issues.extend(f"api:{item}" for item in api_issues)

    # Proxy checks (read-only TLS mounts, isolated from ocr/write internals)
    proxy_issues: list[str] = []
    proxy = _as_dict(prod_services.get("proxy"))
    proxy_nets = _service_networks(proxy)
    if proxy_nets & {"ocr-internal", "write-internal"}:
        proxy_issues.append("proxy_unexpected_internal_network")
    proxy_volumes = proxy.get("volumes")
    if not isinstance(proxy_volumes, list) or not all(
        isinstance(vol, str) and vol.endswith(":ro") for vol in proxy_volumes
    ):
        proxy_issues.append("proxy_tls_mounts_not_readonly")
    proxy_issues.extend(_has_hardening_baseline(proxy))
    checks["proxy_hardened_and_isolated"] = not proxy_issues
    issues.extend(f"proxy:{item}" for item in proxy_issues)

    # Nginx edge checks
    nginx_issues: list[str] = []
    for required_token, code in (
        ("TLSv1.2 TLSv1.3", "tls_protocols_missing"),
        ("Strict-Transport-Security", "hsts_missing"),
        ("X-CaseProof-Proxy-Secret", "proxy_secret_header_missing"),
        ('return 403 \'{"error":"https_required"}\'', "https_downgrade_guard_missing"),
        ("client_max_body_size 52m;", "body_size_52m_missing"),
    ):
        if required_token not in nginx_template:
            nginx_issues.append(code)
    checks["nginx_tls_edge_hardened"] = not nginx_issues
    issues.extend(f"nginx:{item}" for item in nginx_issues)

    return {
        "passed": not issues,
        "issues": issues,
        "checks": checks,
    }


def _is_placeholder_value(value: str) -> bool:
    return value == "" or "CHANGE_ME" in value or value.endswith(".invalid")


def audit_env_template(
    template_text: str,
    *,
    forbidden_project_refs: Sequence[str] = (),
    forbidden_buckets: Sequence[str] = (),
) -> dict[str, Any]:
    """Validate staging env template completeness and ensure zero real secrets or dev pins."""
    issues: list[str] = []
    entries: dict[str, str] = {}
    for line_no, raw_line in enumerate(template_text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            issues.append(f"invalid_env_line:{line_no}")
            continue
        key, value = stripped.split("=", 1)
        entries[key.strip()] = value.strip()

    missing = [key for key in REQUIRED_STAGING_ENV_KEYS if key not in entries]
    if missing:
        issues.append("missing_required_keys:" + ",".join(missing))

    for key, value in entries.items():
        for label, pattern in _SECRET_VALUE_PATTERNS:
            if pattern.search(value):
                issues.append(f"secret_like_value:{key}:{label}")
        if key == "CASEPROOF_LUNA_POSTGRES_DSN" and value:
            match = _DSN_PASSWORD_RE.match(value)
            if match is None or "CHANGE_ME" not in match.group(1):
                issues.append("postgres_dsn_non_placeholder_password")
            if "sslmode=verify-full" not in value:
                issues.append("postgres_dsn_missing_verify_full")
        if key == "CASEPROOF_SUPABASE_PROJECT_REF" and value in forbidden_project_refs:
            issues.append("forbidden_dev_project_ref")
        if key == "CASEPROOF_ORIGINALS_BUCKET" and value in forbidden_buckets:
            issues.append("forbidden_dev_bucket")
        if any(ref and ref in value for ref in forbidden_project_refs):
            issues.append(f"forbidden_project_ref_substring:{key}")
        if key in {
            "CASEPROOF_WRITE_AUTH_HMAC_SECRET",
            "CASEPROOF_RECEIPT_HMAC_SECRET",
            "CASEPROOF_PAGE_WORKER_SECRET",
            "CASEPROOF_PROXY_SHARED_SECRET",
            "CASEPROOF_OCR_WORKER_TOKEN",
            "CASEPROOF_WRITE_SUPABASE_SERVICE_KEY",
            "CASEPROOF_SUPABASE_PUBLISHABLE_KEY",
            "CASEPROOF_LUNA_LEDGER_FERNET_KEY",
            "CASEPROOF_REQUESTY_EU_KEY",
        } and not _is_placeholder_value(value):
            issues.append(f"non_placeholder_secret_field:{key}")

    if entries.get("CASEPROOF_SUPABASE_PROFILE") != "staging":
        issues.append("staging_profile_not_default")
    if entries.get("CASEPROOF_LUNA_DEEP_REVIEW") != "off":
        issues.append("deep_review_must_default_off")
    if entries.get("CASEPROOF_AI_DATA_CLASSIFICATION") != "synthetic_demo":
        issues.append("ai_classification_must_default_synthetic_demo")

    return {
        "passed": not issues,
        "issues": issues,
        "key_count": len(entries),
    }


def evaluate_backup_restore_evidence(evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Validate structured backup/restore drill evidence without overclaiming provider drills."""
    issues: list[str] = []
    mode = evidence.get("mode")
    if mode not in {"disposable_postgres", "staging_supabase", "offline_drill"}:
        issues.append("unsupported_restore_mode")

    relation_counts = evidence.get("relation_counts")
    if not isinstance(relation_counts, Mapping):
        issues.append("relation_counts_missing")
    else:
        for rel in (SQLITE_RESTORE_TABLES if mode == "offline_drill" else REQUIRED_RESTORE_RELATIONS):
            row = relation_counts.get(rel)
            if (
                not isinstance(row, Mapping)
                or type(row.get("before")) is not int
                or type(row.get("after")) is not int
                or row["before"] < 0
                or row["before"] != row["after"]
            ):
                issues.append(f"relation_count_mismatch:{rel}")

    if evidence.get("spend_totals_preserved") is not True:
        issues.append("spend_totals_not_preserved")
    if evidence.get("erasure_replay_verified") is not True:
        issues.append("erasure_replay_not_verified")
    for sub_flag in (
        "stale_resurrected_before_replay",
        "stale_removed_after_replay",
        "surviving_preserved",
    ):
        if evidence.get(sub_flag) is not True:
            issues.append(f"erasure_subcheck_failed:{sub_flag}")
    if evidence.get("manifest_receipt_verified") is not True:
        issues.append("manifest_receipt_continuity_failed")

    if mode in {"disposable_postgres", "staging_supabase"}:
        for pg_flag in ("forced_rls_verified", "private_grants_clean", "luna_schema_isolated"):
            if evidence.get(pg_flag) is not True:
                issues.append(f"postgres_guard_failed:{pg_flag}")

    provider_backup_id = evidence.get("provider_backup_id")
    real_provider_backup_tested = (
        mode == "staging_supabase"
        and isinstance(provider_backup_id, str)
        and bool(provider_backup_id.strip())
    )
    return {
        "passed": not issues,
        "mode": mode,
        "issues": issues,
        "real_provider_backup_tested": real_provider_backup_tested,
    }


def _extract_required_checks(policy: Mapping[str, Any]) -> list[str]:
    checks = policy.get("required_status_checks")
    if not isinstance(checks, list) or not all(isinstance(c, str) and c.strip() for c in checks):
        raise ValueError("policy.required_status_checks must be a non-empty list of strings")
    return [c.strip() for c in checks]


def _audit_classic_protection(
    policy: Mapping[str, Any],
    protection: Mapping[str, Any],
) -> list[str]:
    issues: list[str] = []
    required_checks = _extract_required_checks(policy)
    status_cfg = protection.get("required_status_checks")
    if not isinstance(status_cfg, Mapping):
        issues.append("missing_required_status_checks")
    else:
        if policy.get("strict_status_checks") is True and status_cfg.get("strict") is not True:
            issues.append("status_checks_not_strict")
        actual_contexts: set[str] = set()
        raw_contexts = status_cfg.get("contexts")
        if isinstance(raw_contexts, list):
            actual_contexts.update(str(c) for c in raw_contexts)
        raw_checks = status_cfg.get("checks")
        if isinstance(raw_checks, list):
            for entry in raw_checks:
                if isinstance(entry, Mapping) and isinstance(entry.get("context"), str):
                    actual_contexts.add(entry["context"])
        for ctx in required_checks:
            if ctx not in actual_contexts:
                issues.append(f"missing_status_check:{ctx}")

    reviews = protection.get("required_pull_request_reviews")
    min_reviews = int(policy.get("required_approving_review_count", 1))
    if not isinstance(reviews, Mapping):
        issues.append("missing_pr_reviews")
    else:
        actual_reviews = reviews.get("required_approving_review_count", 0)
        if type(actual_reviews) is not int or actual_reviews < min_reviews:
            issues.append("insufficient_approving_reviews")
        if policy.get("dismiss_stale_reviews") is True and reviews.get("dismiss_stale_reviews") is not True:
            issues.append("stale_reviews_not_dismissed")

    enforce_admins = protection.get("enforce_admins")
    if policy.get("enforce_admins") is True and (
        not isinstance(enforce_admins, Mapping) or enforce_admins.get("enabled") is not True
    ):
        issues.append("admins_not_enforced")

    allow_force = protection.get("allow_force_pushes")
    if not isinstance(allow_force, Mapping) or allow_force.get("enabled") is not False:
        issues.append("force_push_not_blocked")

    allow_delete = protection.get("allow_deletions")
    if not isinstance(allow_delete, Mapping) or allow_delete.get("enabled") is not False:
        issues.append("branch_deletion_not_blocked")

    req_conv = protection.get("required_conversation_resolution")
    if policy.get("require_conversation_resolution") is True and (
        not isinstance(req_conv, Mapping) or req_conv.get("enabled") is not True
    ):
        issues.append("conversation_resolution_not_required")
    return issues


def _ruleset_targets_branch(
    ruleset: Mapping[str, Any], branch: str, default_branch: str | None,
) -> bool:
    if ruleset.get("target") != "branch" or ruleset.get("enforcement") != "active":
        return False
    conditions = ruleset.get("conditions")
    if not isinstance(conditions, Mapping):
        return False
    ref_name = conditions.get("ref_name")
    if not isinstance(ref_name, Mapping):
        return False
    includes = ref_name.get("include")
    excludes = ref_name.get("exclude")
    ref = f"refs/heads/{branch}"
    if not isinstance(includes, list) or not isinstance(excludes, list):
        return False
    for pattern in excludes:
        # fnmatchcase is conservative for exclusions (* can also span /). If
        # matching is ambiguous, don't treat this ruleset as protection.
        if pattern == "~DEFAULT_BRANCH" and default_branch is not None and default_branch != branch:
            continue
        if (
            not isinstance(pattern, str)
            or not pattern.startswith("refs/heads/")
            or "**" in pattern
            or any(c in pattern for c in r"[]\{}")
            or fnmatchcase(ref, pattern)
        ):
            return False
    # A default-branch token alone doesn't identify the audited ref without
    # repository metadata. Require an explicit ref or unconditional inclusion.
    return ref in includes or "~ALL" in includes or (branch == default_branch and "~DEFAULT_BRANCH" in includes)


def _audit_rulesets(
    policy: Mapping[str, Any],
    rulesets: Sequence[Mapping[str, Any]],
    default_branch: str | None,
) -> list[str]:
    branch = str(policy.get("branch", "main"))
    matching = [
        rs for rs in rulesets
        if isinstance(rs, Mapping) and _ruleset_targets_branch(rs, branch, default_branch)
    ]
    if not matching:
        return ["no_active_ruleset_for_branch"]

    required_checks = _extract_required_checks(policy)
    min_reviews = int(policy.get("required_approving_review_count", 1))
    has_deletion = False
    has_non_ff = False
    has_pr_rule = False
    has_checks_rule = False
    issues: list[str] = []
    actual_contexts: set[str] = set()
    strict_ok = False
    review_ok = False
    dismiss_ok = False
    conv_ok = False

    for rs in matching:
        bypass = rs.get("bypass_actors")
        if isinstance(bypass, list) and len(bypass) > 0:
            issues.append("ruleset_has_bypass_actors")
        rules = rs.get("rules")
        if not isinstance(rules, list):
            continue
        for rule in rules:
            if not isinstance(rule, Mapping):
                continue
            rule_type = rule.get("type")
            params = _as_dict(rule.get("parameters"))
            if rule_type == "deletion":
                has_deletion = True
            elif rule_type == "non_fast_forward":
                has_non_ff = True
            elif rule_type == "pull_request":
                has_pr_rule = True
                count = params.get("required_approving_review_count", 0)
                if type(count) is int and count >= min_reviews:
                    review_ok = True
                if params.get("dismiss_stale_reviews_on_push") is True:
                    dismiss_ok = True
                if params.get("required_review_thread_resolution") is True:
                    conv_ok = True
            elif rule_type == "required_status_checks":
                has_checks_rule = True
                if params.get("strict_required_status_checks_policy") is True:
                    strict_ok = True
                raw_checks = params.get("required_status_checks")
                if isinstance(raw_checks, list):
                    for item in raw_checks:
                        if isinstance(item, Mapping) and isinstance(item.get("context"), str):
                            actual_contexts.add(item["context"])

    if not has_deletion:
        issues.append("branch_deletion_not_blocked")
    if not has_non_ff:
        issues.append("force_push_not_blocked")
    if not has_pr_rule:
        issues.append("missing_pr_reviews")
    else:
        if not review_ok:
            issues.append("insufficient_approving_reviews")
        if policy.get("dismiss_stale_reviews") is True and not dismiss_ok:
            issues.append("stale_reviews_not_dismissed")
        if policy.get("require_conversation_resolution") is True and not conv_ok:
            issues.append("conversation_resolution_not_required")
    if not has_checks_rule:
        issues.append("missing_required_status_checks")
    else:
        if policy.get("strict_status_checks") is True and not strict_ok:
            issues.append("status_checks_not_strict")
        for ctx in required_checks:
            if ctx not in actual_contexts:
                issues.append(f"missing_status_check:{ctx}")
    return issues


def audit_branch_protection_state(
    policy: Mapping[str, Any],
    *,
    protection_payload: Mapping[str, Any] | None = None,
    rulesets_payload: Sequence[Mapping[str, Any]] | None = None,
    api_error: str | None = None,
    default_branch: str | None = None,
) -> dict[str, Any]:
    """Audit live or exported GitHub branch protection / ruleset state; fail closed on gaps."""
    branch = str(policy.get("branch", "main"))
    if api_error:
        return {
            "passed": False,
            "branch": branch,
            "source": "unavailable",
            "issues": [f"protection_unverifiable:{api_error}"],
        }
    if protection_payload is None and not rulesets_payload:
        return {
            "passed": False,
            "branch": branch,
            "source": "none",
            "issues": ["protection_unverifiable:no_payload_supplied"],
        }

    classic_issues = (
        _audit_classic_protection(policy, protection_payload)
        if protection_payload is not None
        else ["classic_protection_absent"]
    )
    ruleset_issues = (
        _audit_rulesets(policy, rulesets_payload, default_branch)
        if rulesets_payload is not None
        else ["rulesets_absent"]
    )
    if protection_payload is not None and not classic_issues:
        return {"passed": True, "branch": branch, "source": "classic_protection", "issues": []}
    if rulesets_payload is not None and not ruleset_issues:
        return {"passed": True, "branch": branch, "source": "rulesets", "issues": []}

    combined = classic_issues if protection_payload is not None else ruleset_issues
    if protection_payload is not None and rulesets_payload is not None:
        combined = sorted(set(classic_issues) & set(ruleset_issues)) or classic_issues + ruleset_issues
    return {
        "passed": False,
        "branch": branch,
        "source": "classic_and_rulesets"
        if (protection_payload is not None and rulesets_payload is not None)
        else ("classic_protection" if protection_payload is not None else "rulesets"),
        "issues": combined,
    }


def build_owner_ruleset_payload(policy: Mapping[str, Any]) -> dict[str, Any]:
    """Build a declarative GitHub Repository Ruleset payload for owner application (C13)."""
    branch = str(policy.get("branch", "main"))
    required_checks = _extract_required_checks(policy)
    return {
        "name": f"caseproof-{branch}-protection-v1",
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {
            "ref_name": {
                "include": [f"refs/heads/{branch}"],
                "exclude": [],
            }
        },
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {
                "type": "pull_request",
                "parameters": {
                    "required_approving_review_count": int(
                        policy.get("required_approving_review_count", 1)
                    ),
                    "dismiss_stale_reviews_on_push": bool(
                        policy.get("dismiss_stale_reviews", True)
                    ),
                    "require_code_owner_review": bool(policy.get("require_code_owner_review", False)),
                    "require_last_push_approval": bool(policy.get("require_last_push_approval", False)),
                    "required_review_thread_resolution": bool(
                        policy.get("require_conversation_resolution", True)
                    ),
                },
            },
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": bool(
                        policy.get("strict_status_checks", True)
                    ),
                    "required_status_checks": [{"context": ctx} for ctx in required_checks],
                },
            },
        ],
    }


def evaluate_staging_readiness(
    *,
    compose_audit: Mapping[str, Any],
    env_audit: Mapping[str, Any],
    rotation_capabilities: Mapping[str, bool],
    backup_restore_audit: Mapping[str, Any],
    branch_protection_audit: Mapping[str, Any],
    deployment_assessment_results: Mapping[str, Mapping[str, Any]],
    human_gate_attestations: Mapping[str, bool] | None = None,
) -> dict[str, Any]:
    """Reconcile automated staging controls against open SEC-01..16 human gates.

    Never sets production_client_data_authorized=True or sec_01_16_fully_approved=True
    from automated checks alone.
    """
    automated_controls = {
        "compose_hardening": compose_audit.get("passed") is True,
        "env_template_clean": env_audit.get("passed") is True,
        "rotation_capabilities": bool(rotation_capabilities)
        and all(v is True for v in rotation_capabilities.values()),
        "backup_restore_evidence": backup_restore_audit.get("passed") is True,
    }
    automated_technical_ready = all(automated_controls.values())

    attestations = human_gate_attestations or {}
    human_gates: dict[str, str] = {}
    for gate in MANDATORY_HUMAN_GATES:
        if gate == "owner_branch_protection_verified":
            verified = branch_protection_audit.get("passed") is True
            human_gates[gate] = "VERIFIED_READ_ONLY" if verified else "OPEN"
        elif gate == "live_staging_provider_restore_verified":
            verified = (
                backup_restore_audit.get("passed") is True
                and backup_restore_audit.get("real_provider_backup_tested") is True
            )
            human_gates[gate] = "VERIFIED" if verified else "OPEN"
        else:
            human_gates[gate] = "ATTESTED_EXTERNALLY" if attestations.get(gate) is True else "OPEN"

    open_human_gates = [name for name, status in human_gates.items() if status == "OPEN"]
    open_deployment_modes = sorted(
        mode
        for mode, result in deployment_assessment_results.items()
        if result.get("ready_for_independent_review") is not True
    )
    sec_control_status = {
        control: (
            "PARTIAL_AUTOMATED_EVIDENCE"
            if control in {"SEC-01", "SEC-02", "SEC-03", "SEC-04", "SEC-05", "SEC-06", "SEC-07", "SEC-08", "SEC-11", "SEC-13", "SEC-14", "SEC-15", "SEC-16"}
            else "OPEN"
        )
        for control in SEC_01_16_CONTROLS
    }

    return {
        "schema": "caseproof-staging-readiness-v1",
        "automated_controls": automated_controls,
        "automated_technical_ready": automated_technical_ready,
        "branch_protection_passed": branch_protection_audit.get("passed") is True,
        "deployment_modes_open_for_review": open_deployment_modes,
        "human_gates": human_gates,
        "open_human_gates": open_human_gates,
        "sec_01_16_status": sec_control_status,
        "sec_01_16_fully_approved": False,
        "production_client_data_authorized": False,
        "automated_preflight_cannot_authorize_client_data": True,
    }
