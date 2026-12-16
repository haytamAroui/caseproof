from dataclasses import replace
from uuid import UUID

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from application.litigation.claim_evidence_binding import ClaimEvidenceBinding
from application.litigation.claim_evidence_statement import ClaimEvidenceScope, ClaimEvidenceStatement
from apps.api.disposable_claim_evidence import sign_claim_evidence, verify_claim_evidence


def _id(number: int) -> str:
    return str(UUID(int=number))


def _statement() -> ClaimEvidenceStatement:
    binding = ClaimEvidenceBinding("a" * 64, "b" * 64, "claim-" + "c" * 24, _id(8),
                                   "d" * 64, 2, "e" * 64, 14, 53)
    return ClaimEvidenceStatement(ClaimEvidenceScope(*[_id(i) for i in range(1, 8)], binding=binding), 100, 220)


def test_separated_keys_and_exclusive_expiry():
    statement = _statement()
    issuer = Ed25519PrivateKey.generate()
    sig = sign_claim_evidence(statement, issuer)
    for now in (100, 219):
        assert verify_claim_evidence(statement, sig, issuer.public_key(), current=statement.scope, now=now)
    for now in (False, 99, 220):
        assert not verify_claim_evidence(statement, sig, issuer.public_key(), current=statement.scope, now=now)
    assert not verify_claim_evidence(statement, sig, issuer.public_key(), current=None, now=100)
    assert not verify_claim_evidence(
        statement, sig, Ed25519PrivateKey.generate().public_key(), current=statement.scope, now=100,
    )
    assert not verify_claim_evidence(statement, sig[:63], issuer.public_key(), current=statement.scope, now=100)


@pytest.mark.parametrize("name", [
    "organization_id", "matter_id", "actor_id", "request_id",
    "inventory_confirmation_id", "draft_version_id", "exhibit_document_id",
])
def test_each_scope_field_is_bound_to_the_attestation(name):
    statement = _statement()
    issuer = Ed25519PrivateKey.generate()
    sig = sign_claim_evidence(statement, issuer)
    changed = replace(statement.scope, **{name: _id(100)})
    assert not verify_claim_evidence(statement, sig, issuer.public_key(), current=changed, now=105)
    assert not verify_claim_evidence(
        replace(statement, scope=changed), sig, issuer.public_key(), current=changed, now=105,
    )


@pytest.mark.parametrize(("name", "replacement"), [
    ("snapshot", "f" * 64), ("draft_sha256", "9" * 64), ("claim_id", "claim-" + "5" * 24),
    ("version_id", _id(9)), ("original_sha256", "8" * 64), ("pdf_page", 3),
    ("page_text_sha256", "7" * 64), ("start", 15), ("end", 54),
])
def test_each_evidence_dependency_is_bound_even_if_word_is_unchanged(name, replacement):
    statement = _statement()
    issuer = Ed25519PrivateKey.generate()
    sig = sign_claim_evidence(statement, issuer)
    changed = replace(statement.scope, binding=replace(statement.scope.binding, **{name: replacement}))
    assert not verify_claim_evidence(statement, sig, issuer.public_key(), current=changed, now=105)
    assert not verify_claim_evidence(
        replace(statement, scope=changed), sig, issuer.public_key(), current=changed, now=105,
    )


def test_lifetime_and_wire_contract_are_bounded_and_do_not_contain_prose():
    statement = _statement()
    assert statement.canonical_bytes().startswith(b'["caseproof:verified-claim-exhibit:v1",')
    assert statement.canonical_bytes().endswith(b',14,53,100,220]')
    with pytest.raises(ValueError):
        replace(statement, expires_at=221)
    with pytest.raises(ValueError):
        replace(statement.scope, actor_id=_id(0))
    with pytest.raises(ValueError):
        replace(statement.scope, binding=replace(statement.scope.binding, pdf_page=True))
    issuer = Ed25519PrivateKey.generate()
    sig = sign_claim_evidence(statement, issuer)
    assert not verify_claim_evidence(
        replace(statement, expires_at=200), sig, issuer.public_key(), current=statement.scope, now=105,
    )
