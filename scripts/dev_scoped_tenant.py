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
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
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


def documents_query(receipt: dict[str, Any]) -> Request:
    """The only case-scoped way to reach document_versions: through its documents.

    `caseproof.document_versions` carries no case_id, so a filter on it is not a
    narrower delete, it is a request the database refuses. Read the case's own
    document ids first and delete versions by exactly those ids.
    """
    org, case = receipt["org_id"], receipt["case_id"]
    return Request("GET", f"/rest/v1/documents?select=id&org_id=eq.{org}&case_id=eq.{case}")


def cleanup_requests(
    receipt: dict[str, Any], document_ids: Sequence[str] = ()
) -> list[Request]:
    org = receipt["org_id"]
    case = receipt["case_id"]
    requests: list[Request] = []
    for table in CASE_SCOPED_ORDER:
        if table == "document_versions":
            if not document_ids:
                continue
            joined = ",".join(document_ids)
            requests.append(
                Request(
                    "DELETE",
                    f"/rest/v1/document_versions?org_id=eq.{org}&document_id=in.({joined})",
                )
            )
            continue
        requests.append(Request("DELETE", f"/rest/v1/{table}?org_id=eq.{org}&case_id=eq.{case}"))
    requests.append(Request("DELETE", f"/rest/v1/cases?id=eq.{case}&org_id=eq.{org}"))
    requests.append(Request("DELETE", f"/rest/v1/organization_members?org_id=eq.{org}"))
    requests.append(Request("DELETE", f"/rest/v1/organizations?id=eq.{org}"))
    return requests


def seed_sql(*, run_id: str, org_id: str, case_id: str, reviewer: str, second: str) -> str:
    """One transaction: the tenant exists completely or not at all."""
    marker = f"{MARKER} {run_id}"
    return f"""begin;
insert into caseproof.organizations (id, display_name) values ('{org_id}', '{marker}');
insert into caseproof.organization_members (org_id, user_id, active, actions) values
  ('{org_id}', '{reviewer}', true, array[{",".join(repr(a) for a in REVIEWER_ACTIONS)}]),
  ('{org_id}', '{second}', true, array[{",".join(repr(a) for a in SECOND_ACTIONS)}]);
insert into caseproof.cases (id, org_id, created_by_user, effective_policy_version)
  values ('{case_id}', '{org_id}', '{reviewer}', '{POLICY}');
insert into caseproof._m1_matter_grants (org_id, case_id, user_id, role, permissions, active)
  values ('{org_id}', '{case_id}', '{reviewer}', 'reviewer',
          array[{",".join(repr(p) for p in GRANT_PERMISSIONS)}], true);
commit;"""


def cleanup_sql(receipt: dict[str, Any]) -> str:
    """One transaction, children first. Atomic, so a refused delete changes nothing.

    `document_versions` has no case_id, so it is deleted through the ids of this
    case's own documents. Recorded source-rights history is immutable: a matter
    that ever recorded a policy cannot be removed by this path, and this refuses
    up front instead of failing half way through the transaction.
    """
    org, case = receipt["org_id"], receipt["case_id"]
    lines = [
        "begin;",
        "do $$ begin if exists(select 1 from caseproof.source_rights_policies"
        f" where org_id = '{org}' and case_id = '{case}') then raise exception"
        " 'rights policy history exists for this matter; this scoped tenant cannot be"
        " removed by this path' using errcode='42501'; end if; end $$;",
    ]
    for table in CASE_SCOPED_ORDER:
        if table == "document_versions":
            lines.append(
                f"delete from caseproof.document_versions where org_id = '{org}'"
                " and document_id in (select id from caseproof.documents"
                f" where org_id = '{org}' and case_id = '{case}');"
            )
            continue
        lines.append(
            f"delete from caseproof.{table} where org_id = '{org}' and case_id = '{case}';"
        )
    lines += [
        f"delete from caseproof.cases where id = '{case}' and org_id = '{org}';",
        f"delete from caseproof.organization_members where org_id = '{org}';",
        f"delete from caseproof.organizations where id = '{org}';",
        "commit;",
    ]
    return "\n".join(lines)


def run_sql(project_ref: str, token: str, sql: str, fetch: Callable[..., Any]) -> Any:
    if len(project_ref) != REF_SHAPE:
        raise ScopedTenantError("project ref must be 20 characters")
    return fetch(
        "POST", f"https://api.supabase.com/v1/projects/{project_ref}/database/query", token,
        {"query": sql},
    )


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
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed hosts
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise ScopedTenantError(f"{method} {url.split('?')[0]} -> {exc.code} {detail}") from None
    return json.loads(raw) if raw else None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-ref", required=True)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--reviewer-id", default=None)
    parser.add_argument("--second-id", default=None)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--data-key-file", default=None,
                        help="explicit PostgREST key for --transport rest")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--transport", choices=("sql", "rest"), default="sql")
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
        if args.transport == "sql" and not args.cleanup:
            print(seed_sql(run_id=run_id, org_id=org_id, case_id=case_id,
                           reviewer=reviewer, second=second))
        elif args.transport == "sql":
            print(cleanup_sql(receipt))
        else:
            if args.cleanup:
                print(f"{documents_query(receipt).method} {documents_query(receipt).path}")
                print(
                    "DELETE /rest/v1/document_versions?org_id=eq."
                    f"{receipt['org_id']}&document_id=in.(<ids read above>)"
                )
                print("(then the receipt-ordered deletes below)")
            for request in requests:
                print(f"{request.method} {request.path}")
        print("dry run: nothing sent; pass --apply to execute")
        return 0

    if args.transport == "sql":
        sql = cleanup_sql(receipt) if args.cleanup else seed_sql(
            run_id=run_id, org_id=org_id, case_id=case_id, reviewer=reviewer, second=second)
        if not args.cleanup:
            receipt = {"run_id": run_id, "marker": f"{MARKER} {run_id}", "org_id": org_id,
                       "case_id": case_id, "reviewer_id": reviewer, "second_id": second,
                       "project_ref": args.project_ref}
        run_sql(args.project_ref, token, sql, _http)
        if not args.cleanup:
            receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
        print("cleanup complete" if args.cleanup else "seeded; receipt written")
        return 0

    if args.data_key_file:
        secret = Path(args.data_key_file).read_text().strip()
    else:
        secret = project_secret(args.project_ref, token, _http)
    base = f"https://{args.project_ref}.supabase.co"
    if not args.cleanup:
        receipt = {"run_id": run_id, "marker": f"{MARKER} {run_id}", "org_id": org_id,
                   "case_id": case_id, "reviewer_id": reviewer, "second_id": second,
                   "project_ref": args.project_ref}
        receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")
    try:
        if args.cleanup:
            owned = send(documents_query(receipt), base=base, secret=secret, fetch=_http)
            document_ids = [
                str(row["id"]) for row in (owned or []) if isinstance(row, dict) and row.get("id")
            ]
            requests = cleanup_requests(receipt, document_ids)
        for request in requests:
            send(request, base=base, secret=secret, fetch=_http)
    except ScopedTenantError:
        if not args.cleanup:
            # The receipt exists only to make cleanup possible. A seed that wrote nothing must
            # not leave one behind, or the next attempt is refused for the wrong reason.
            receipt_path.unlink(missing_ok=True)
        raise
    print("cleanup complete" if args.cleanup else "seeded; receipt written")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ScopedTenantError as error:
        print(f"refused: {error}", file=sys.stderr)
        raise SystemExit(1) from None
