"""One-run encrypted handoff of the registered synthetic reviewer, never admin keys."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from scripts.dossier_live_scope import is_luna_fixture_dispatch
from tests.fixtures.luna_languages import FixtureLanguage, fixture_language

PACKET = Path("/tmp/caseproof-handoff/reviewer.enc")
RUN = Path("/tmp/caseproof-handoff/run-id")
TTL = 300
LABEL = b"caseproof-dev-synthetic-browser-v1"
TEXT = fixture_language("nl").paragraphs[0]  # Compatibility with existing Dutch-only receivers.


def selected_fixture() -> FixtureLanguage:
    return fixture_language(os.getenv("CASEPROOF_SYNTHETIC_HANDOFF_LANGUAGE", "nl"))


def _padding() -> padding.OAEP:
    return padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=LABEL)


def receiver() -> rsa.RSAPublicKey | None:
    raw = os.getenv("CASEPROOF_SYNTHETIC_HANDOFF_PUBLIC", "")
    if not raw:
        return None
    if not is_luna_fixture_dispatch(os.environ) or os.getenv("GITHUB_RUN_ATTEMPT") != "1":
        raise RuntimeError("HANDOFF_DISPATCH_SCOPE")
    selected_fixture()  # Reject bad input before provisioning a registered run.
    if len(raw) > 1024:
        raise RuntimeError("HANDOFF_PUBLIC_KEY_LENGTH")
    key = serialization.load_der_public_key(base64.b64decode(raw, validate=True))
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size != 3072:
        raise RuntimeError("HANDOFF_RECEIVER_KEY_TYPE")
    return key


def seal(key: rsa.RSAPublicKey, data: dict[str, Any]) -> bytes:
    secret = Fernet.generate_key()
    ciphertext = Fernet(secret).encrypt(json.dumps(data, separators=(",", ":")).encode())
    encrypted_key = key.encrypt(secret, _padding())
    return LABEL + b"\n" + base64.b64encode(encrypted_key) + b"\n" + ciphertext


_BASE_FIELDS = frozenset({"case", "brief", "snapshot", "actor", "email", "password", "sources", "git_sha"})
_TYPED_FIELDS = _BASE_FIELDS | frozenset({"language"})


def open_packet(
    private: rsa.RSAPrivateKey,
    packet: bytes,
    *,
    expected_language: str | None = None,
    expected_git_sha: str | None = None,
) -> dict[str, Any]:
    if expected_language is not None:
        fixture_language(expected_language)
    if expected_git_sha is not None and not re.fullmatch(r"[a-f0-9]{40}", expected_git_sha):
        raise RuntimeError("HANDOFF_EXPECTED_SHA_INVALID")
    if len(packet) > 10000:
        raise RuntimeError("HANDOFF_PACKET_TOO_LARGE")
    label, wrapped, encrypted = packet.split(b"\n", 2)
    if label != LABEL:
        raise RuntimeError("HANDOFF_PACKET_SCHEMA")
    key = private.decrypt(base64.b64decode(wrapped, validate=True), _padding())
    obj = json.loads(Fernet(key).decrypt(encrypted, ttl=TTL))
    if set(obj) not in (_BASE_FIELDS, _TYPED_FIELDS):
        raise RuntimeError("HANDOFF_PACKET_FIELDS")
    if "language" in obj:
        fixture_language(obj["language"])
    if expected_language is not None and obj.get("language") != expected_language:
        raise RuntimeError("HANDOFF_PACKET_LANGUAGE_MISMATCH")
    for field in ("case", "brief", "actor"):
        UUID(obj[field])
    if not re.fullmatch(r"[a-f0-9]{64}", obj["snapshot"]) or not re.fullmatch(r"[a-f0-9]{40}", obj["git_sha"]):
        raise RuntimeError("HANDOFF_PACKET_DIGEST")
    if expected_git_sha is not None and obj["git_sha"] != expected_git_sha:
        raise RuntimeError("HANDOFF_PACKET_SHA_MISMATCH")
    if not re.fullmatch(r"caseproof-ci-owner-[a-f0-9-]{36}@example\.com", obj["email"]) or not 16 <= len(obj["password"]) <= 128:
        raise RuntimeError("HANDOFF_IDENTITY_FORMAT")
    if not isinstance(obj["sources"], dict) or len(obj["sources"]) != 4 or obj["brief"] not in obj["sources"]:
        raise RuntimeError("HANDOFF_SOURCE_SET")
    for version, sha in obj["sources"].items():
        UUID(version)
        if not re.fullmatch(r"[a-f0-9]{64}", sha):
            raise RuntimeError("HANDOFF_SOURCE_DIGEST")
    if not isinstance(obj, dict):
        raise RuntimeError("HANDOFF_PACKET_FIELDS")
    return obj


def hold_fixture(
    key: rsa.RSAPublicKey,
    *,
    case: Any,
    brief: Any,
    report: Any,
    user: Any,
    credentials: Any,
    rows: Any,
) -> None:
    bindings = {r["version_id"]: r["sha256"] for r in rows}
    if len(bindings) != 4 or brief not in bindings:
        raise RuntimeError("HANDOFF_FIXTURE_BINDINGS")
    lang = os.getenv("CASEPROOF_SYNTHETIC_HANDOFF_LANGUAGE", "nl")
    fixture_language(lang)
    packet = seal(key, {"case": case, "brief": brief, "snapshot": report["snapshot_hash"],
                        "actor": str(user.user_id), "email": credentials.email,
                        "password": credentials.password, "sources": bindings,
                        "git_sha": os.environ["GITHUB_SHA"], "language": lang})
    pending = PACKET.with_suffix(".pending")
    pending.write_bytes(packet)
    pending.replace(PACKET)
    fingerprint = hashlib.sha256(key.public_bytes(serialization.Encoding.DER,
                                                   serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()
    print("SYNTHETIC_REVIEWER_HANDOFF_READY_PUBLIC_FINGERPRINT=" + fingerprint, flush=True)
    time.sleep(TTL)
