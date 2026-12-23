"""Bounded review-record derivative; never rewrite the canonical frozen report."""

from __future__ import annotations

import base64
import hashlib
from typing import Any
from urllib.parse import quote

PROJECTION_SCHEMA = "caseproof-reviewed-release-visual-projection-v1"
PROJECTION_NOTICE = (
    "Reviewed release files preserve visual coordinates, source identities and crop hashes, "
    "but do not embed inline PNG crop bytes. The exact frozen snapshot is unchanged. "
    "Authorized current-snapshot crop inspection and historical original-source access remain "
    "separate; nested OCR reread images are not separately downloadable from this record."
)


def project_reviewed_release(report: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Remove only binary crop payloads from the signed review-record derivative.

    A region's digest, coordinates, source/page identity, assessment and OCR reread
    metadata remain intact. Each removed *occurrence* is counted, including copies
    in a finding and its page. No arbitrary metadata truncation or changed verdicts.
    """
    if "visual_export_projection" in report:
        raise ValueError("reviewed release projection already present")
    omitted = 0

    def compact(value: Any) -> Any:
        nonlocal omitted
        if isinstance(value, dict):
            if "crop_base64" not in value:
                return {k: compact(v) for k, v in value.items()}
            encoded = value["crop_base64"]
            if (
                not isinstance(encoded, str) or not encoded
                or not isinstance(value.get("crop_sha256"), str)
                or "crop_payload_omitted_from_reviewed_release" in value
            ):
                raise ValueError("invalid frozen crop payload")
            raw = base64.b64decode(encoded, validate=True)
            if not raw or hashlib.sha256(raw).hexdigest() != value["crop_sha256"]:
                raise ValueError("frozen crop digest mismatch")
            omitted += 1
            return {
                **{k: compact(v) for k, v in value.items() if k != "crop_base64"},
                "crop_payload_omitted_from_reviewed_release": True,
            }
        if isinstance(value, (list, tuple)):
            return [compact(v) for v in value]
        return value

    projected = dict(report)
    # These are the canonical visual evidence trees; do not strip an arbitrary
    # user-authored string or any other report field merely because it is large.
    for key in ("visual_pages", "findings"):
        if key in report:
            projected[key] = compact(report[key])
    base = "/v2/matters/{}/briefs/{}/dossier/snapshots/{}".format(
        *(quote(str(report[key]), safe="") for key in ("case_id", "brief_id", "snapshot_hash"))
    )
    projection = {
        "schema": PROJECTION_SCHEMA,
        "snapshot_hash": report["snapshot_hash"],
        "inline_crop_payloads_included": False,
        "crop_payload_occurrences_omitted": omitted,
        "current_snapshot_crop_path_template": base + "/regions/{region_id}/crop",
        "notice": PROJECTION_NOTICE,
    }
    projected["visual_export_projection"] = projection
    return projected, projection
