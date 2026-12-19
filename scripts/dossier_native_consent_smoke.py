"""Protected synthetic CaseProof-dev native-consent smoke, with no external model egress."""

from __future__ import annotations

import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from apps.api.data_rights_enforcement import SignedRightsGate
from apps.api.data_rights_signed import SignedRightsPolicyReader
from apps.api.litigation_development_app import create_litigation_development_app
from apps.api.signed_live_composition import signed_dev_app_ports
from scripts.dossier_live_scope import is_luna_fixture_dispatch


def verify_native_consent(
    environ: dict[str, str], case: str, brief: str, parent: str, sessions: dict[str, Any],
) -> None:
    if not is_luna_fixture_dispatch(environ):
        raise RuntimeError("NATIVE_CONSENT_REQUIRES_PROTECTED_FIXTURE")
    model_attempts = 0

    def forbid_model(*_args: Any) -> Any:
        nonlocal model_attempts
        model_attempts += 1
        raise AssertionError("Native consent smoke must not invoke model transport")

    def signed(role: str) -> dict[str, str]:
        return {"Authorization": "Bearer " + sessions[role].access_token}

    key = environ["CASEPROOF_DEV_PUBLISHABLE_KEY"]
    with TemporaryDirectory(prefix="caseproof-native-consent-") as directory:
        # Supply only these explicit fixture settings. No real provider or Auth admin
        # key is passed to the app. A non-network test double guards both model routes.
        fixture_env = {
            "CASEPROOF_DEV_PUBLISHABLE_KEY": key,
            "CASEPROOF_SIGNED_WORKBENCH_DEV": "YES",
            "CASEPROOF_RIGHTS_ENFORCE_DEV": "YES",
            "CASEPROOF_LUNA_DEEP_REVIEW": "signed-local-v1",
            "CASEPROOF_LUNA_NATIVE_CONSENT_DEV": "YES",
            "CASEPROOF_LUNA_DEV_TEST_CASE_ID": case,
            "CASEPROOF_LUNA_DEV_TEST_BRIEF_ID": brief,
            "CASEPROOF_LUNA_LEDGER_PATH": str(Path(directory) / "consent.sqlite"),
            "CASEPROOF_LUNA_LEDGER_FERNET_KEY": Fernet.generate_key().decode("ascii"),
            "CASEPROOF_REQUESTY_EU_KEY": "fixture-no-network",
        }
        app = create_litigation_development_app(
            publishable_key=key,
            rights_gate=SignedRightsGate(SignedRightsPolicyReader(key)),
            receipt_hmac_secret=secrets.token_urlsafe(36),
            **signed_dev_app_ports(fixture_env, deep_review_post=forbid_model),
        )
        base = f"/v2/matters/{case}/briefs/{brief}/dossier"
        policy_url = base + "/deep-review/consent-policy"
        with TestClient(app, client=("127.0.0.1", 50000)) as client:
            owner = signed("owner")
            found = client.get(policy_url, headers=owner)
            if found.status_code != 200:
                raise RuntimeError(f"NATIVE_CONSENT_OWNER_POLICY_HTTP_{found.status_code}")
            policy = found.json()
            if policy.get("case_id") != case or policy.get("brief_id") != brief:
                raise RuntimeError("NATIVE_CONSENT_POLICY_BINDING_MISMATCH")
            for role in ("ungranted", "foreign"):
                if client.get(policy_url, headers=signed(role)).status_code not in (403, 404):
                    raise RuntimeError("NATIVE_CONSENT_POLICY_NOT_MASKED")
            prior = f"/v2/matters/{case}/briefs/{parent}/dossier/deep-review/consent-policy"
            if client.get(prior, headers=owner).status_code not in (404, 412):
                raise RuntimeError("NATIVE_CONSENT_PRIOR_DRAFT_NOT_DENIED")
            result = client.get(base, headers=owner)
            if result.status_code != 200:
                raise RuntimeError(f"NATIVE_CONSENT_FROZEN_REPORT_HTTP_{result.status_code}")
            report = result.json()
            snapshot = report["snapshot_hash"]
            url = f"{base}/snapshots/{snapshot}/deep-review/consent"
            body = {k: policy[k] for k in ("destination", "terms_version")} | {"queue_item_id": None}
            headers = owner | {"If-Match": "snapshot_id:" + snapshot}
            if client.post(url, headers=owner, json=body).status_code != 412:
                raise RuntimeError("NATIVE_CONSENT_MISSING_PRECONDITION_ACCEPTED")
            for role in ("ungranted", "foreign"):
                denied = client.post(url, headers=signed(role) | {"If-Match": headers["If-Match"]}, json=body)
                if denied.status_code not in (403, 404):
                    raise RuntimeError("NATIVE_CONSENT_FOREIGN_GRANT_NOT_DENIED")
            granted = client.post(url, headers=headers, json=body)
            if granted.status_code != 200 or granted.json().get("status") != "granted":
                raise RuntimeError(f"NATIVE_CONSENT_GRANT_HTTP_{granted.status_code}")
            if granted.json().get("snapshot_hash") != snapshot:
                raise RuntimeError("NATIVE_CONSENT_GRANT_WRONG_REVISION")
            revoked = client.request("DELETE", url, headers=headers, json=body)
            if revoked.status_code != 200 or revoked.json().get("status") != "revoked":
                raise RuntimeError(f"NATIVE_CONSENT_REVOKE_HTTP_{revoked.status_code}")
            reopened = client.get(base, params={"snapshot_hash": snapshot}, headers=owner)
            if reopened.status_code != 200 or reopened.json() != report:
                raise RuntimeError("NATIVE_CONSENT_CHANGED_DETERMINISTIC_REPORT")
    if model_attempts:
        raise RuntimeError("NATIVE_CONSENT_UNEXPECTED_MODEL_ATTEMPT")
    print("DOSSIER_REAL_SIGNED_NATIVE_CONSENT_SCOPE_REVOKE_ZERO_MODEL_CALLS_PASSED", flush=True)
