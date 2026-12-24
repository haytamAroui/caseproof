import { test, expect } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const briefId = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const corpusHash = 'c'.repeat(64);

function dossierPayload(withLegal = true) {
  return {
    schema: 'caseproof-dossier-v1',
    case_id: caseId,
    brief_id: briefId,
    snapshot_hash: snapshot,
    sources: [],
    coverage: {
      detected: 1,
      checked: 1,
      unresolved: 0,
      reference_recall_measured: false,
      text_coverage_complete: true,
    },
    findings: [
      {
        reference_id: 'r1',
        literal: 'Pièce 1, PDF p. 1',
        identity: 'resolved',
        page_mapping: 'mapped',
        fidelity: 'exact_match',
        support: 'not_assessed',
      },
    ],
    legal_check: withLegal
      ? {
          status: 'checked_scope',
          edition_evidence_schema: 1,
          corpus_pack_sha256: corpusHash,
          claim_support: 'not_assessed',
          dataset_scope: 'synthetic_fixture_not_authority',
          omitted_rows: 0,
          scanned_regions: ['word/document.xml'],
          skipped_regions: [],
          document_article_routes: {
            basis: 'draft_names_document',
            check: 'compare_with_named_document',
            locations: [
              {
                instrument: 'contract',
                article: '14',
                region: 'word/document.xml',
                start: 10,
                end: 24,
              },
            ],
            omitted_locations: 0,
          },
          rows: [
            {
              region: 'word/document.xml',
              start: 0,
              end: 12,
              reference_id: 'law-' + 'e'.repeat(64),
              citation: 'Art. 5.74 C. civ.',
              draft_context: 'Selon l’art. 5.74 C. civ.',
              quote: 'changement de circonstances',
              status: 'FAIL',
              reason: 'quotation_mismatch_in_corpus_article',
              article: '5.74',
              corpus_version: '2026-01-01',
              source_uri: 'https://example.invalid/5-74',
              source_sha256: 'b'.repeat(64),
              article_excerpt: 'Texte légal de référence.',
              article_excerpt_truncated: false,
              edition_source: {
                act: 'Code civil',
                article: '5.74',
                language: 'fr',
                edition: '2026-01-01',
                acquired_at: '2026-01-01T00:00:00Z',
                source_kind: 'synthetic',
                consolidated: true,
                original_sha256: 'a'.repeat(64),
                derived_sha256: 'b'.repeat(64),
              },
            },
          ],
        }
      : undefined,
  };
}

function lunaQueuePayload() {
  return {
    schema: 'caseproof-luna-multipass-queue-v1',
    status: 'ok',
    unavailable_reason: null,
    idempotent_replay: false,
    case_id: caseId,
    brief_id: briefId,
    snapshot_hash: snapshot,
    draft_sha256: 'd'.repeat(64),
    destination: 'Requesty EU / Azure France Central',
    model: 'azure/gpt-6-luna@francecentral',
    claims: [
      {
        queue_item_id: 'lclaim-' + '1'.repeat(32),
        snapshot_hash: snapshot,
        brief_id: briefId,
        part: 'word/document.xml',
        paragraph_ordinal: 1,
        paragraph_sha256: '1'.repeat(64),
        start: 0,
        end: 25,
        exact_quote: 'Contrat signé le 12 mars.',
        containing_paragraph: 'Contrat signé le 12 mars.',
        invoked_reference_raw: 'Art. 5.74 C. civ.',
        claim_kind: 'legal_reasoning',
        discovered_by: 'pass1',
        quote_omits_paragraph_qualifier: false,
        tier1_context: {
          finding_kind: 'legal',
          reference_id: 'law-' + 'e'.repeat(64),
          article: '5.74',
          tier1_status: 'FAIL',
          tier1_reason: 'quotation_mismatch_in_corpus_article',
          source_excerpt: 'Texte légal de référence.',
          tier1_rejected_must_remain_visible: true,
          tier1_override_permitted: false,
        },
        decision1_eligibility: 'eligible_on_selection',
        tier1_override_permitted: false,
        legal_support_verified: false,
        release_authorized: false,
      },
    ],
    coverage: {
      total_paragraphs: 1,
      analyzed_by_luna_count: 1,
      not_examined_count: 0,
      analysis_interrupted_count: 0,
      unscanned_docx_parts: [],
      analyzed_means_verified: false,
      pass1_halted_reason: null,
      pass2_halted_reason: null,
      paragraphs: [
        {
          ordinal: 1,
          state: 'analyzed_by_luna',
          pass1_status: 'done',
          pass2_status: 'not_targeted',
          claims_pass1: 1,
          claims_pass2: 0,
        },
      ],
    },
    metrics: {
      enable_pass2: true,
      pass1_calls_used: 1,
      pass2_calls_used: 0,
      total_calls_used: 1,
      budget_calls_limit: 8,
      budget_calls_used_total: 1,
      pass1_claims_count: 1,
      pass2_new_claims_count: 0,
      pass2_duplicates_merged: 0,
      rejected_unanchored_count: 0,
    },
    authority_boundaries: {
      tier1_mutated: false,
      tier1_override_permitted: false,
      legal_support_verified: false,
      release_authorized: false,
      analyzed_means_verified: false,
    },
  };
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-phase3' };
  });
  await page.route('**/v2/workspace/matters', (route) =>
    route.fulfill({
      json: { schema: 'caseproof-workspace-matters-v1', matters: [] },
    }),
  );
  await page.route('**/v2/matters/**/dossier/snapshots/*/review-records', (r) =>
    r.fulfill({ json: { schema: 'caseproof-review-records-v1', records: [] } }),
  );
  await page.route('**/v2/matters/**/dossier/snapshots/*/corrections', (r) =>
    r.fulfill({
      json: { schema: 'caseproof-corrections-v1', corrections: [] },
    }),
  );
  await page.route(
    '**/v2/matters/**/dossier/snapshots/*/judgment-evidence',
    (r) => r.fulfill({ status: 404, json: { detail: 'none' } }),
  );
  await page.route('**/v2/matters/**/dossier/snapshots/*/reviewed-eu', (r) =>
    r.fulfill({ status: 404, json: { detail: 'none' } }),
  );
  await page.route('**/v2/matters/**/dossier/snapshots/*/draft-context', (r) =>
    r.fulfill({ status: 404, json: { detail: 'none' } }),
  );
});

test('ReportScreen hides legal/coverage/AI off Verification tab, lifts Luna across tab switches without abort/re-dispatch, and shows 5-minute expiry copy', async ({
  page,
}) => {
  let lunaCalls = 0;
  let releaseLuna!: () => void;
  const lunaGate = new Promise<void>((resolve) => {
    releaseLuna = resolve;
  });

  await page.route(
    `**/v2/matters/${caseId}/briefs/${briefId}/dossier?snapshot_hash=${snapshot}`,
    (r) => r.fulfill({ json: dossierPayload(true) }),
  );
  await page.route('**/deep-review/consent-policy', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-deep-review-consent-policy-v1',
        case_id: caseId,
        brief_id: briefId,
        terms_version: 'caseproof-requesty-eu-v1',
        destination: 'Requesty EU / Azure France Central',
      },
    }),
  );
  await page.route('**/deep-review/luna-queue', async (r) => {
    lunaCalls++;
    await lunaGate;
    await r.fulfill({ json: lunaQueuePayload() });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(
    `/workspace/matters/${caseId}/briefs/${briefId}?snapshot=${snapshot}&finding=r1`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();

  // Overview bar shows 4+4 copyable snapshot & corpus hashes (no percentage).
  await expect(page.getByText('aaaa…aaaa')).toBeVisible();
  await expect(page.getByText('cccc…cccc')).toBeVisible();
  await expect(page.getByRole('tab', { name: /Verification/ })).toHaveAttribute(
    'aria-selected',
    'true',
  );
  // Legal, Coverage, and AI panels are NOT stacked on the Verification tab.
  await expect(page.locator('#dossier-legal-heading')).toHaveCount(0);
  await expect(page.locator('#coverage')).toHaveCount(0);
  await expect(page.locator('.ai-review-panel')).toHaveCount(0);

  // Switch across Coverage -> Legal sources -> AI review while Luna is in-flight.
  await expect.poll(() => lunaCalls).toBe(1);
  await page.getByRole('tab', { name: /Coverage/ }).click();
  await expect(page).toHaveURL(/view=coverage/);
  await expect(page.locator('#coverage')).toBeVisible();

  await page.getByRole('tab', { name: /Legal sources/ }).click();
  await expect(page).toHaveURL(/view=legal/);
  await expect(page.locator('#dossier-legal-heading')).toBeVisible();
  // Filter buttons render before collapsed contract route disclosure.
  await expect(page.getByRole('button', { name: 'All (1)' })).toBeVisible();
  const routeDisclosure = page.locator('.legal-secondary-disclosure > summary');
  await expect(routeDisclosure).toContainText('(1)');
  // Expand citation row to verify inline Act/Article/Lang/Edition/Tier provenance.
  await page
    .locator('details summary', { hasText: 'Art. 5.74 C. civ.' })
    .click();
  await expect(page.locator('.legal-inline-provenance')).toContainText(
    'Code civil · Art. 5.74 · FR · 2026-01-01',
  );

  // Switch to AI review tab and release the in-flight Luna response.
  await page.getByRole('tab', { name: /AI review/ }).click();
  await expect(page).toHaveURL(/view=ai/);
  releaseLuna();
  await expect(page.locator('.ai-review-panel')).toBeVisible();
  await expect(
    page.getByText(/expires automatically after 5 minutes/),
  ).toBeVisible();
  // Exactly ONE /luna-queue request across all tab switches!
  expect(lunaCalls).toBe(1);
  // ?finding=r1 was preserved across every tab switch.
  expect(page.url()).toContain('finding=r1');
});

test('T11: unavailable AI hides the AI review tab completely (zero teaser)', async ({
  page,
}) => {
  await page.route(
    `**/v2/matters/${caseId}/briefs/${briefId}/dossier?snapshot_hash=${snapshot}`,
    (r) => r.fulfill({ json: dossierPayload(false) }),
  );
  await page.route('**/deep-review/consent-policy', (r) =>
    r.fulfill({ status: 404, json: { detail: 'disabled' } }),
  );
  await page.route('**/deep-review/luna-queue', (r) =>
    r.fulfill({ status: 404, json: { detail: 'disabled' } }),
  );

  await page.goto(
    `/workspace/matters/${caseId}/briefs/${briefId}?snapshot=${snapshot}&view=ai`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(page.getByRole('tab', { name: /Verification/ })).toBeVisible();
  await expect(page.getByRole('tab', { name: /AI review/ })).toHaveCount(0);
  await expect(page.locator('.ai-review-panel')).toHaveCount(0);
});

test('Mobile 390×844 & 320×844 keep sticky Queue | Draft | Source switcher in first viewport with zero overflow', async ({
  page,
}) => {
  await page.route(
    `**/v2/matters/${caseId}/briefs/${briefId}/dossier?snapshot_hash=${snapshot}`,
    (r) => r.fulfill({ json: dossierPayload(false) }),
  );
  await page.route('**/deep-review/consent-policy', (r) =>
    r.fulfill({ status: 404, json: { detail: 'disabled' } }),
  );
  await page.route('**/deep-review/luna-queue', (r) =>
    r.fulfill({ status: 404, json: { detail: 'disabled' } }),
  );

  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${briefId}?snapshot=${snapshot}`,
    );
    if (width === 390) {
      await page.getByRole('button', { name: 'Connect session' }).click();
    } else {
      await page.getByRole('button', { name: 'Connect session' }).click();
    }
    const switcher = page.getByRole('group', { name: 'Reading pane' });
    await expect(switcher).toBeVisible();
    const box = await switcher.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.y + box!.height).toBeLessThanOrEqual(844);
    await switcher.getByRole('button', { name: 'Source' }).click();
    await expect(page.locator('.cockpit-evidence')).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  }
});

test('Empty ReportsScreen links directly to source intake CTA', async ({
  page,
}) => {
  await page.route(`**/v2/workspace/matters/${caseId}/reports`, (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-workspace-reports-v1',
        case_id: caseId,
        reports: [],
        next_cursor: null,
      },
    }),
  );
  await page.goto(`/workspace/matters/${caseId}`);
  await page.getByRole('button', { name: 'Connect session' }).click();
  const cta = page.getByRole('link', {
    name: 'Start source intake for this matter',
  });
  await expect(cta).toBeVisible();
  await expect(cta).toHaveAttribute(
    'href',
    `/workspace/matters/${caseId}/sources`,
  );
});
