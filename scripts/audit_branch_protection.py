"""Read-only GitHub branch protection & ruleset auditor (Issue #5 / C13 / C16 / C25).

Never mutates repository settings. Supports offline JSON audit files, strictly
read-only `gh api` inspection, and emitting a declarative ruleset payload for
owner-controlled application.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

from application.security.staging_readiness import (
    audit_branch_protection_state,
    build_owner_ruleset_payload,
)

DEFAULT_POLICY_PATH = Path(__file__).resolve().parents[1] / "docs" / "security" / "branch_protection_policy.v1.json"


def _load_json(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return raw


def _gh_api_get(endpoint: str) -> tuple[Any | None, str | None]:
    result = subprocess.run(
        ["gh", "api", "--method", "GET", endpoint],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()[:1]
        return None, (detail[0] if detail else f"gh_api_exit_{result.returncode}")
    try:
        return json.loads(result.stdout), None
    except ValueError:
        return None, "gh_api_invalid_json"


def _audit_from_gh(policy: dict[str, Any]) -> dict[str, Any]:
    repo = str(policy.get("repository", "")).strip()
    branch = str(policy.get("branch", "main")).strip()
    if not repo or "/" not in repo:
        return audit_branch_protection_state(policy, api_error="policy_repository_missing")
    protection, prot_err = _gh_api_get(f"repos/{repo}/branches/{branch}/protection")
    rulesets, ruleset_err = _gh_api_get(f"repos/{repo}/rulesets?includes_parents=true")
    protection_payload = protection if isinstance(protection, dict) else None
    rulesets_payload = rulesets if isinstance(rulesets, list) else None
    if protection_payload is None and rulesets_payload is None:
        return audit_branch_protection_state(
            policy,
            api_error=f"classic={prot_err or 'none'};rulesets={ruleset_err or 'none'}",
        )
    repo_metadata, _ = _gh_api_get(f"repos/{repo}") if rulesets_payload else (None, None)
    default_branch = repo_metadata.get("default_branch") if isinstance(repo_metadata, dict) else None
    return audit_branch_protection_state(
        policy,
        protection_payload=protection_payload,
        rulesets_payload=rulesets_payload,
        default_branch=default_branch if isinstance(default_branch, str) else None,
    )


def _audit_from_file(policy: dict[str, Any], audit_path: Path) -> dict[str, Any]:
    payload = _load_json(audit_path)
    api_error = payload.get("api_error")
    protection = payload.get("protection") if isinstance(payload.get("protection"), dict) else None
    rulesets = payload.get("rulesets") if isinstance(payload.get("rulesets"), list) else None
    return audit_branch_protection_state(
        policy,
        protection_payload=protection,
        rulesets_payload=rulesets,
        default_branch=payload.get("default_branch") if isinstance(payload.get("default_branch"), str) else None,
        api_error=str(api_error) if api_error else None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY_PATH)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--emit-ruleset-payload", action="store_true")
    mode.add_argument("--audit-file", type=Path)
    mode.add_argument("--from-gh", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    policy = _load_json(args.policy)
    if args.emit_ruleset_payload:
        output_obj: dict[str, Any] = build_owner_ruleset_payload(policy)
        exit_code = 0
    elif args.audit_file is not None:
        output_obj = _audit_from_file(policy, args.audit_file)
        exit_code = 0 if output_obj["passed"] is True else 1
    else:
        output_obj = _audit_from_gh(policy)
        exit_code = 0 if output_obj["passed"] is True else 1

    rendered = json.dumps(output_obj, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
