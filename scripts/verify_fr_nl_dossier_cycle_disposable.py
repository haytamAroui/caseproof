"""Drive the two fictional FR/NL dossiers through the disposable signed API.

Real PostgreSQL, real private Vault, real check store, real review ledger, real exhibit
register. The identity boundary is the repo's sanctioned disposable fixture verifier:
this proves the composition, never a hosted Supabase acceptance.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from apps.api.disposable_litigation_brief_graph import DisposableBriefGraphStore
from apps.api.disposable_litigation_review_ledger import DisposableM2ReviewLedger
from apps.api.evidence_vault_protocol import VaultScope
from apps.api.litigation_check_service import AuthorizedLitigationChecker
from apps.api.postgres_litigation_check_store import PostgresPrivateMatterCheckStore
from application.litigation.library import EvidenceIndexer
from infrastructure.parsers.limited import LimitedDocumentParser
from application.litigation.brief_checks import DraftReference
from application.litigation.exhibit_confirmation import serialized_entries
from application.litigation.unified_review import BriefRepresentation
from application.litigation.brief_checks import VersionedBrief
from domains.disputes.exhibits import ExhibitEntry, ExhibitPage
from application.litigation.factual_values import FactAssertion, FactKind, FactRole
from infrastructure.parsers.engines import parse_docx
from scripts.extraction_fixtures import NOW
from scripts.verify_document_intake_integration import SyntheticVerifier
from scripts.verify_m2_brief_graph import add_verified_version, new_binding
from scripts.verify_vault_integration import Fixture, begin
from scripts.verify_m2_disposable_runs import fixture
from scripts.verify_vault_integration import connect, coordinator

DOSSIERS = (("fr", Path("/tmp/work_fr"), "Conclusions.docx", "Piece"),
            ("nl", Path("/tmp/work_nl"), "Conclusies.docx", "Stuk"))
CITE = re.compile(r"(Pièce|Stuk)\s+(\d+)\s*,\s*PDF\s+p\.\s*(\d+)\s*:\s*«([^»]+)»")
MONEY = re.compile(r"([0-9][0-9.\s]*,\d{2})\s*EUR")


def _representation(case_id: str, version: str, text: str, digest: str):
    references, assertions = [], []
    for index, match in enumerate(CITE.finditer(text)):
        label = f"{match.group(1)} {match.group(2)}"
        quote = match.group(4).strip()
        reference_id = f"ref-{index}"
        references.append(DraftReference(reference_id, label, quote, int(match.group(3))))
        start = text.find(quote)
        if start >= 0 and MONEY.search(quote):
            language = "fr" if match.group(1) == "Pièce" else "nl"
            assertions.append(FactAssertion(
                f"money-{index}", reference_id, quote, start, start + len(quote),
                FactKind.MONEY, FactRole.PAYMENT, language, language,
            ))
    # The graph pins the ORIGINAL BYTES digest, not the extracted text digest.
    brief = VersionedBrief(case_id, version, digest, tuple(references))
    return BriefRepresentation(brief, text, sha256(text.encode()).hexdigest(),
                               "docx-text-v1", tuple(assertions))


def _add_version(root: Path, f, data: bytes, media_type: str):
    """A new immutable original in the same case, stored with its REAL media type.

    `add_verified_version` hardcodes text/plain, which makes the indexer refuse a PDF and
    the check correctly report source_missing_or_incomplete. A PDF has to be stored as a
    PDF for the preview to exist at all.
    """
    new_version, new_intent, document = uuid4(), uuid4(), uuid4()
    other = Fixture(f.scope, f.actor, new_version, new_intent, data, media_type)
    with connect() as conn:
        conn.execute(
            "insert into caseproof.documents(id,org_id,case_id,source_label) values(%s,%s,%s,%s)",
            (document, f.scope.org_id, f.scope.case_id, f"exhibit-{document}"),
        )
        conn.execute(
            "insert into caseproof.document_versions(id,org_id,document_id,version_number,"
            "original_sha256_hex,byte_length,media_type) values(%s,%s,%s,1,%s,%s,%s)",
            (new_version, f.scope.org_id, document, sha256(data).hexdigest(), len(data),
             media_type),
        )
    vault = coordinator(root, other)
    begin(vault, other)
    vault.upload(scope=other.scope, intent_id=other.intent, data=data)
    return other


def _register_pieces(root: Path, f, folder: Path, prefix: str, revision: int) -> None:
    entries = []
    for number in (1, 2):
        data = (folder / f"{prefix}-0{number}.pdf").read_bytes()
        piece = _add_version(root, f, data, "application/pdf")
        document = new_binding(piece).document_id
        entries.append(ExhibitEntry(
            f"piece-{number}", f"{'Pièce' if prefix == 'Piece' else 'Stuk'} {number}",
            (ExhibitPage(str(document), str(piece.version),
                         pdf_page=1, printed_page=1),),
            confirmed=True,
        ))
    encoded = serialized_entries(tuple(entries))
    with connect() as conn:
        conn.execute(
            "select * from caseproof._m1_disposable_confirm_exhibits("
            "%s,%s,%s,%s,%s::jsonb,%s)",
            (f.actor, f.scope.case_id, uuid4(), revision,
             encoded.decode("utf-8"), sha256(encoded).hexdigest()),
        ).fetchone()


def run_dossier(language: str, folder: Path, brief_name: str, prefix: str) -> dict:
    temp = TemporaryDirectory(prefix=f"caseproof-{language}-dossier-")
    root = Path(temp.name)
    f, _ = fixture(root)
    original = (folder / brief_name).read_bytes()
    text = parse_docx(original)["text"]
    brief = add_verified_version(root, f, original)
    reader = lambda org, case, intent: coordinator(root, f).read(
        scope=VaultScope(org, case), intent_id=intent)
    graph = DisposableBriefGraphStore(connect, reader)
    # The real parser, not a manufactured representation: the indexer reads the immutable
    # bytes and produces per-page text exactly as the production composition does.
    store = PostgresPrivateMatterCheckStore(
        connect, graph, reader, indexer=EvidenceIndexer(LimitedDocumentParser()))
    ledger = DisposableM2ReviewLedger(connect)
    service = AuthorizedLitigationChecker(
        verifier=SyntheticVerifier(f.actor), store=store, publisher=ledger,
        issuer="synthetic-issuer", audience="authenticated",
        clock=lambda: NOW + timedelta(minutes=1),
    )
    # Exhibits first: any later Vault ingestion bumps the case revision and correctly
    # invalidates an already frozen brief snapshot. That ordering is the invalidation
    # behaviour this runner proves later on purpose.
    _register_pieces(root, f, folder, prefix, 1)
    graph.publish(
        org_id=f.scope.org_id, actor_id=f.actor, brief_id=uuid4(),
        binding=new_binding(brief),
        representation=_representation(str(f.scope.case_id), str(brief.version), text, brief.digest),
        document_role="own_draft", request_id=uuid4(), expected_revision=0,
    )
    check = service.check(bearer="synthetic-fixture-only",
                          case_id=str(f.scope.case_id),
                          brief_version_id=str(brief.version))
    return {"language": language,
            "declared": check.declared, "processed": check.processed,
            "incomplete": check.incomplete,
            "exhibit_revision": getattr(check, "exhibit_revision", None),
            "states": [(o.claim_id, str(o.state), o.explanation,
                        o.source_pdf_page, (o.source_start, o.source_end))
                       for o in check.factual_observations]}


def main() -> int:
    if os.getenv("CASEPROOF_DISPOSABLE_DB") != "YES":
        raise RuntimeError("explicit disposable database flag required")
    results = [run_dossier(*d) for d in DOSSIERS]
    print(json.dumps(results, ensure_ascii=False, indent=1, default=str)[:5000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
