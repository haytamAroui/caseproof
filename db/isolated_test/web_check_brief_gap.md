# Web check 404: the brief identity the confirmation and the check disagree about

Measured on caseproof-dev, 18 December 2026, with the official Web UI and the scoped synthetic
tenant (case 46d2ff06-3caf-4c12-89b8-4be5a616a16d).

## What happens

1. Intake registers four originals. The draft DOCX becomes a document version,
   `ec6d05a4-3183-4f70-994e-b1f1b63d183b`, with role `draft`.
2. Inventory confirmation posts to
   `/v2/matters/<case>/briefs/<draft version id>/dossier/confirmation` and succeeds: 200, a
   stored `dossier_confirmations` row, and the UI shows "saved and freshly read back".
3. "Run explicit check" posts to
   `/v2/matters/<case>/briefs/<same draft version id>/dossier/checks` and gets **404**. No
   snapshot, no `_m2_check_runs` row, no `_m2_brief_versions` row is written, and the client
   treats 404 as session revocation, so the screen returns to sign-in.

## Why

The confirmation route validates the id as a *draft document version*:

    if not any(x["role"] == "draft" and x["version_id"] == brief_id for x in sources)

The check route (`apps/api/dossier_journey.py:1637`) hands the same id to `s.load(...)`, which
starts with the `context` RPC. That RPC resolves a *brief version* from the M2 brief graph, and
the Web intake never creates one: `_m2_brief_versions` is empty for the case.

The supported way to create it already exists:
`POST /dev/signed/matters/{case_id}/briefs/publish` with
`{document_id, version_id, document_role: "own_draft", expected_revision}`, which returns
`brief_id` and `brief_version_id` (`apps/api/litigation_development_app.py:781`).

## The fix

Have the Web intake publish the brief from the registered draft and keep the returned
`brief_version_id`, then address confirmation and check with it. Publishing is idempotent in
the sense that a second attempt on the same version is refused as an immutable publication
conflict, so the intake must treat that conflict as "already published" and reuse the existing
brief version rather than retrying.

Not done in this note, and not to be done by relaxing anything:
- the confirmation contract stays as it is;
- the check contract stays as it is;
- a 404 from the check should not end a reviewer's session, but that change must distinguish a
  masked authorization denial from a legitimately missing object before it is made.

## NL, unverified

The check body carries `draft_language` and `source_languages`
(`VerificationOptions`). Whether the Web UI sends Dutch metadata decides whether NL targets are
assessed or silently left unassessed. Measure it when NL runs rather than assuming either way.
