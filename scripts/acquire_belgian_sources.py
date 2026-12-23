"""Operator-only CLI for the isolated public-legislation quarantine (no dossier or provider access)."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from application.litigation.legal_source_registry import DEFAULT_REGISTRY, RegistryError, SourceRegistry
from infrastructure.legal_sources.justel import CaptureError, acquire


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--registry",
        type=Path,
        default=DEFAULT_REGISTRY,
        help="Trusted, operator-reviewed registry, never a dossier upload",
    )
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("inspect-registry")
    for action in ("import-local", "fetch-one"):
        p = sub.add_parser(action)
        p.add_argument("--resource", required=True)
        p.add_argument(
            "--out", type=Path, required=True, help="Private quarantine, not the approved corpus library"
        )
        if action == "import-local":
            p.add_argument("--input", type=Path, required=True)
            p.add_argument("--media-type", choices=("text/html", "text/plain"), default="text/html")
    args = cli.parse_args()
    try:
        registry = SourceRegistry.from_file(args.registry)
        if args.action == "inspect-registry":
            result: dict[str, object] = {
                "schema": "caseproof-public-source-inventory-v1",
                "sources": [
                    {
                        "resource_id": s.resource_id,
                        "document_id": s.document_id,
                        "representation": s.representation,
                        "title": s.title,
                        "declared_location": s.url,
                        "authorized_operations": sorted(op for op in s.allowed_operations if s.permitted(op)),
                    }
                    for s in registry.sources.values()
                ],
                "network_used": False,
            }
            print(json.dumps(result, ensure_ascii=True, sort_keys=True))
            return 0
        receipt = acquire(
            registry,
            args.resource,
            args.out,
            local_file=getattr(args, "input", None),
            local_media_type=getattr(args, "media_type", "text/html"),
        )
        print(json.dumps(asdict(receipt), ensure_ascii=True, sort_keys=True))
        return 0 if receipt.status == "identity_matched_pending_review" else 2
    except (RegistryError, CaptureError) as exc:
        print(json.dumps({"status": str(exc)}))
        return 2
    except (OSError, UnicodeError):
        print(json.dumps({"status": "local_io_error"}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
