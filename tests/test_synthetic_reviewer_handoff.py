from uuid import uuid4

import pytest
from cryptography.fernet import InvalidToken
from cryptography.hazmat.primitives.asymmetric import rsa

from scripts.synthetic_reviewer_handoff import open_packet, receiver, seal


def test_synthetic_access_is_encrypted_for_exact_receiver():
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    other = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    sources = {str(uuid4()): "0" * 64 for _ in range(4)}
    example = {"case": str(uuid4()), "brief": next(iter(sources)), "actor": str(uuid4()),
               "email": f"caseproof-ci-owner-{uuid4()}@example.com", "password": "inert-example-test-only",
               "snapshot": "1" * 64, "sources": sources, "git_sha": "1" * 40}
    packet = seal(key.public_key(), example)
    assert example["password"].encode() not in packet
    assert example["email"].encode() not in packet
    assert open_packet(key, packet) == example
    with pytest.raises(ValueError):
        open_packet(other, packet)
    with pytest.raises(InvalidToken):
        open_packet(key, packet[:-8])


def test_handoff_requires_exact_protected_dispatch(monkeypatch):
    monkeypatch.delenv("CASEPROOF_SYNTHETIC_HANDOFF_PUBLIC", raising=False)
    assert receiver() is None
    monkeypatch.setenv("CASEPROOF_SYNTHETIC_HANDOFF_PUBLIC", "never-load-this-key")
    monkeypatch.setenv("GITHUB_REPOSITORY", "untrusted/fork")
    with pytest.raises(RuntimeError, match="HANDOFF_DISPATCH_SCOPE"):
        receiver()
