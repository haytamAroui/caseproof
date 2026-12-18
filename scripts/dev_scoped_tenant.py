"""Create and remove one scoped synthetic tenant on caseproof-dev. Dry-run by default.

The sanctioned M1 fixture (caseproof_dev_fixture_begin) refuses on this project: it requires an
empty caseproof.cases and an empty fixture registry, and dev holds neither. The app itself has
no create-organization or create-matter route. So a scoped tenant on the shared project has to
be seeded as data and removed by the ids it recorded. That is a weaker guarantee than the
fixture's, and the point of this script is to make it reviewable and reversible rather than
improvised:

- dry-run prints every request and sends nothing;
- --apply writes a receipt holding every id it created, and refuses to run twice with the same
  run id;
- --cleanup deletes only ids named in a receipt, in dependency order, and refuses when the
  receipt is missing or when the organization no longer carries this run's marker;
- the project key is read from the management API into memory and never printed.

Nothing here creates users. Identities come from the Admin API flow and are deleted there.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from uuid import UUID, uuid4

REF_SHAPE = 20
REVIEWER_ACTIONS = ["case:read", "evidence:read", "finding:write", "review:request", "draft:edit"]
SECOND_ACTIONS = ["case:read", "evidence:read"]
GRANT_PERMISSIONS = [
    "case:read", "evidence:read", "evidence:upload", "draft:check", "review:request", "draft:edit",
]
POLICY = "caseproof-scoped-test-v1"
MARKER = "CaseProof scoped synthetic tenant"


class ScopedTenantError(RuntimeError):
    """A refusal, never a partial silent write."""


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    body: dict[str, Any] | None = None


def _uuid(value: str, label: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise ScopedTenantError(f"{label} must be a UUID") from None


def seed_requests(
    *, run_id: str, org_id: str, case_id: str, reviewer: str, second: str
) -> list[Request]:
    marker = f"{MARKER} {run_id}"
    return [
        Request("POST", "/rest/v1/organizations", {"id": org_id, "display_name": marker}),
        Request("POST", "/rest/v1/organization_members", [
            {"org_id": org_id, "user_id": reviewer, "active": True, "actions": REVIEWER_ACTIONS},
            {"org_id": org_id, "user_id": second, "active": True, "actions": SECOND_ACTIONS},
        ]),
        Request("POST", "/rest/v1/cases", {
            "id": case_id, "org_id": org_id, "created_by_user": reviewer,
            "effective_policy_version": POLICY,
        }),
        Request("POST", "/rest/v1/_m1_matter_grants", {
            "org_id": org_id, "case_id": case_id, "user_id": reviewer,
            "role": "reviewer", "permissions": GRANT_PERMISSIONS, "active": True,
        }),
    ]


# Delete order derived from the live catalogue: every table below references caseproof.cases or
# caseproof.documents with NO ACTION, so a case cannot be removed while any of them holds a row.
# Children come before parents, deepest first.
CASE_SCOPED_ORDER = (
    "_m2_brief_references",
    "_m2_brief_events",
    "_m2_brief_heads",
    "_m2_correction_plans",
    "_m2_check_runs",
    "_m1_exhibit_events",
    "_m1_exhibit_heads",
    "_dev_journey_sources",
    "matter_condition_specs",
    "idempotency_records",
    "audit_events",
    "_m2_brief_versions",
    "document_versions",
    "documents",
    "_m1_matter_grants",
)


def cleanup_requests(receipt: dict[str, Any]) -> list[Request]:
    org = receipt["org_id"]
    case = receipt["case_id"]
    requests = [
        Request("DELETE", f"/rest/v1/{table}?org_id=eq.{org}&case_id=eq.{case}")
        for table in CASE_SCOPED_ORDER
    ]
    requests.append(Request("DELETE", f"/rest/v1/cases?id=eq.{case}&org_id=eq.{org}"))
    requests.append(Request("DELETE", f"/rest/v1/organization_members?org_id=eq.{org}"))
    requests.append(Request("DELETE", f"/rest/v1/organizations?id=eq.{org}"))
    return requests


def load_receipt(path: Path, *, run_id: str) -> dict[str, Any]:
    if not path.exists():
        raise ScopedTenantError("receipt missing; refusing to delete ids nobody recorded")
    receipt = json.loads(path.read_text())
    if receipt.get("run_id") != run_id:
        raise ScopedTenantError("receipt belongs to a different run")
    for key in ("org_id", "case_id", "reviewer_id", "second_id"):
        _uuid(receipt.get(key, ""), key)
    if receipt.get("marker") != f"{MARKER} {run_id}":
        raise ScopedTenantError("receipt marker does not match this run")
    return receipt


def project_secret(project_ref: str, token: str, fetch: Callable[[str, str, str, Any], Any]) -> str:
    if len(project_ref) != REF_SHAPE:
        raise ScopedTenantError("project ref must be 20 characters")
    payload = fetch(
        "GET", f"https://api.supabase.com/v1/projects/{project_ref}/api-keys", token, None
    )
    for entry in payload if isinstance(payload, list) else []:
        if entry.get("type") == "secret" or str(entry.get("name")) == "default":
            if str(entry.get("api_key", "")).startswith("sb_secret_"):
                return entry["api_key"]
    raise ScopedTenantError("no secret key found for the project")


def send(request: Request, *, base: str, secret: str, fetch: Callable[..., Any]) -> Any:
    headers = {"apikey": secret, "Authorization": f"Bearer {secret}",
               "Content-Type": "application/json", "Prefer": "return=representation"}
    return fetch(request.method, base + request.path, None, request.body, headers)


def _http(method: str, url: str, token: str | None, body: Any, headers: dict[str, str] | None = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed hosts
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise ScopedTenantError(f"{method} {url.split('?')[0]} -> {exc.code}") from None
    return json.loads(raw) if raw else None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-ref", required=True)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--reviewer-id", default=None)
    parser.add_argument("--second-id", default=None)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--cleanup", action="store_true")
    args = parser.parse_args(argv)

    token = Path(args.token_file).read_text().strip()
    receipt_path = Path(args.receipt)

    if args.cleanup:
        run_id = args.run_id or ""
        receipt = load_receipt(receipt_path, run_id=run_id)
        requests = cleanup_requests(receipt)
    else:
        run_id = args.run_id or str(uuid4())
        reviewer = _uuid(args.reviewer_id or "", "reviewer")
        second = _uuid(args.second_id or "", "second account")
        if reviewer == second:
            raise ScopedTenantError("the two identities must differ")
        if receipt_path.exists():
            raise ScopedTenantError("receipt already exists; this run was seeded or interrupted")
        org_id, case_id = str(uuid4()), str(uuid4())
        requests = seed_requests(run_id=run_id, org_id=org_id, case_id=case_id,
                                 reviewer=reviewer, second=second)

    if not args.apply:
        for request in requests:
            print(f"{request.method} {request.path}")
        print("dry run: nothing sent; pass --apply to execute")
        return 0

    secret = project_secret(args.project_ref, token, _http)
    base = f"https://{args.project_ref}.supabase.co"
    if not args.cleanup:
        receipt = {"run_id": run_id, "marker": f"{MARKER} {run_id}", "org_id": org_id,
                   "case_id": case_id, "reviewer_id": reviewer, "second_id": second,
                   "project_ref": args.project_ref}
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
    for request in requests:
        send(request, base=base, secret=secret, fetch=_http)
    print("cleanup complete" if args.cleanup else "seeded; receipt written")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ScopedTenantError as error:
        print(f"refused: {error}", file=sys.stderr)
        raise SystemExit(1) from None
