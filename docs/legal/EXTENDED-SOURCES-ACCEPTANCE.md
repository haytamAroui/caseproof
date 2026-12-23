# Extended legal-source pilot: what the combined test proves

A lawyer may put a federal Belgian provision, a European regulation, a regional provision and a judgment in the same Word file. They are **not** four names for the same source. Their eligibility, language, date coverage and evidence are checked independently.

| Optional signed route | Bounded evidence | Not established |
| --- | --- | --- |
| `eu-legal-check` | Explicit CELEX-marked quotation in the main Word body, one operator-approved regulation, reviewed FR/NL publication identity and original or consolidation. Selection is the one approved **at inspection**, not the historical selection of a signed export. | Unmarked citations, unsupported languages, legal applicability, other EU legislation. |
| `judgments` (+ separate supplementary metadata `/export`) | A lawyer-selected, authorized and exactly versioned court copy. Compares identity and wording only in the reviewed regions; labels headnotes and party submissions separately. | Juportal-wide search, authenticity from an ECLI alone, substantive holding, later treatment, precedential authority. A miss does not establish nonexistence. |
| `regional-law` (+ a selected reference's `/check` or `/passage`) | A reviewed, pinned Dutch edition of **one** Flemish Bestuursdecreet provision, I.2, in the operator's bounded interval. A French interface can inspect the Dutch source without translating it. | A French legal version, all Flemish legislation, the Walloon Region or Brussels. No fallback to a different authority or date. |
| Existing Belgian federal workflow | Continues to use its own reviewed Justel/publication evidence, human-selected date and frozen release rules. | None of the extensions supplies a missing federal provision or upgrades a federal verdict. |

All three routes check the authenticated matter, exact Word version and snapshot, current processing rights and operator selection. Access to a dossier is not permission to export any selected source. The judgment export rechecks specific EXPORT rights; regional and EU have no original-document export path here. None of these inspections edits the canonical previously signed Word, sends confidential case text to a publisher, requires a model call, or grants reuse of a public source. Installations without reviewed operator material must not return a positive result.

## Repeat the local acceptance

The repository's locked dependencies and a local browser are sufficient. Use only a **disposable synthetic** dossier and private temporary source directories. These tests do not require, read or write a Supabase project.

1. Run `python -m pytest -q tests/test_mixed_authority_dossier.py`. Each FR/NL case builds an actual multisource Word file, binds its bytes to a frozen receipt, constructs synthetic reviewed regional and EU evidence and a selected court copy, then calls the three FastAPI routers. It checks same-document separation, independent source rights, language abstention, no unrelated exhibit reads for legislation, and no source reads on denied permissions.
2. Build the production assets locally from `frontend/` with the repository's pinned Node version and dependencies, e.g. `npm run build`.
3. With the Python Playwright, Uvicorn and test dependencies installed and a local Chromium executable available, run `python -m pytest -q tests/mixed_authority_browser.py`. Optionally set `CASEPROOF_QA_CHROMIUM` to an installed Chrome/Chromium executable. On Windows choose a short user-owned fresh base directory if the default temporary path is too long. Do **not** reuse an existing directory with pytest's `--basetemp`.
4. The test serves the built application and real inspection endpoints on an ephemeral loopback socket. In each language it checks and downloads the authorized case-law review, verifies a CELEX quotation, then requires a Dutch-text match and an explicit refusal of the French substitute. Requests to other origins fail the test. The browser session, storage and law evidence are deliberate test fixtures; this does not demonstrate live Juportal coverage, production signing, an independently reviewed corpus, or practitioner accuracy.

See [EU scope](EU_COVERAGE.md), [regional scope](REGIONAL_COVERAGE.md) and [selected judgments](../legal-sources/BELGIAN-JUDGMENTS.md) before configuring any operator material.
