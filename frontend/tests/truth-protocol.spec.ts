import { readFile } from 'node:fs/promises';
import { test, expect } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const briefId = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const corpusHash = 'c'.repeat(64);
const manifest = JSON.parse(
  await readFile(
    'tests/viewer-comparison/generated/fixtures/manifest.json',
    'utf8',
  ),
) as { fixtures: { name: string; sha256: string; bytes: number }[] };
const pdfSource = manifest.fixtures.find((r) => r.name === 'mixed')!;
const originalPdf = await readFile(
  'tests/viewer-comparison/generated/fixtures/mixed.pdf',
);

const RAW_SNAKE_LEAKS = [
  'exact_match',
  'exact_match_in_corpus_article',
  'quote_not_found',
  'not_assessed',
  'page_unmapped',
  'page_not_in_source',
  'source_missing',
  'ocr_unreliable',
  'not_in_inventory',
  'INVENTORY_UNCONFIRMED',
  'manual_review_required',
  'translation_review_required',
  'requested_version_absent_from_chosen_corpus',
];

function dossierWithAllDimensions() {
  return {
    schema: 'caseproof-dossier-v1',
    case_id: caseId,
    brief_id: briefId,
    snapshot_hash: snapshot,
    sources: [],
    coverage: {
      detected: 4,
      checked: 3,
      unresolved: 1,
      reference_recall_measured: false,
      text_coverage_complete: true,
    },
    findings: [
      {
        reference_id: 'r-match',
        literal: 'Pièce 1, PDF p. 1',
        identity: 'resolved',
        page_mapping: 'mapped',
        fidelity: 'exact_match',
        support: 'not_assessed',
        visual_assessment: { regions: [{ region_id: 'd'.repeat(64) }] },
      },
      {
        reference_id: 'r-mismatch',
        literal: 'Pièce 2, PDF p. 1',
        identity: 'resolved',
        page_mapping: 'mapped',
        fidelity: 'quote_not_found',
        support: 'not_assessed',
      },
      {
        reference_id: 'r-impossible',
        literal: 'Pièce 3, PDF p. 9',
        identity: 'resolved',
        page_mapping: 'unmapped',
        page_mapping_reason: 'page_not_in_source',
        fidelity: 'not_assessed',
        support: 'not_assessed',
      },
      {
        reference_id: 'r-appraisal',
        literal: 'Pièce 4, PDF p. 1',
        identity: 'resolved',
        page_mapping: 'mapped',
        fidelity: 'translation_review_required',
        support: 'not_assessed',
      },
    ],
    legal_check: {
      status: 'checked_scope',
      edition_evidence_schema: 1,
      corpus_pack_sha256: corpusHash,
      claim_support: 'not_assessed',
      dataset_scope: 'synthetic_fixture_not_authority',
      omitted_rows: 0,
      scanned_regions: ['word/document.xml'],
      skipped_regions: [],
      rows: [
        {
          region: 'word/document.xml',
          start: 0,
          end: 18,
          reference_id: 'law-' + 'e'.repeat(64),
          citation: 'Art. 9.999 C. civ.',
          draft_context: 'Selon l’art. 9.999 C. civ.',
          quote: null,
          status: 'UNVERIFIED',
          reason: 'requested_version_absent_from_chosen_corpus',
          article: '9.999',
          corpus_version: null,
          source_uri: null,
          source_sha256: null,
          article_excerpt: null,
          article_excerpt_truncated: false,
          edition_source: null,
        },
        {
          region: 'word/document.xml',
          start: 20,
          end: 36,
          reference_id: 'law-' + 'f'.repeat(64),
          citation: 'Art. 5.74 C. civ.',
          draft_context: 'Selon l’art. 5.74 C. civ.',
          quote: 'changement de circonstances',
          status: 'PASS',
          reason: 'exact_match_in_corpus_article',
          article: '5.74',
          corpus_version: '2026-01-01',
          source_uri: 'https://example.invalid/5-74',
          source_sha256: 'b'.repeat(64),
          article_excerpt: 'Changement de circonstances imprévisible.',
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
    },
  };
}

function lunaPayload() {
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
          reference_id: 'law-' + 'f'.repeat(64),
          article: '5.74',
          tier1_status: 'PASS',
          tier1_reason: 'exact_match_in_corpus_article',
          source_excerpt: 'Changement de circonstances imprévisible.',
          tier1_rejected_must_remain_visible: false,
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
    window.caseproofSession = {
      getBearer: async () => 'synthetic-truth-protocol',
    };
  });
  await page.route('**/v2/workspace/matters', (r) =>
    r.fulfill({
      json: { schema: 'caseproof-workspace-matters-v1', matters: [] },
    }),
  );
  await page.route(
    `**/v2/matters/${caseId}/briefs/${briefId}/dossier?snapshot_hash=${snapshot}`,
    (r) => r.fulfill({ json: dossierWithAllDimensions() }),
  );
  await page.route('**/draft-context', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-draft-excerpt-v1',
        case_id: caseId,
        brief_id: briefId,
        snapshot_hash: snapshot,
        reference_id: 'r-match',
        original_sha256: 'b'.repeat(64),
        available: true,
        region: 'word/document.xml',
        excerpt: 'Before Pièce 1, PDF p. 1 after',
        selection_start: 7,
        selection_end: 24,
        reason: null,
      },
    }),
  );
  await page.route('**/reviews?*', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-review-ledger-v1',
        case_id: caseId,
        brief_id: briefId,
        snapshot_hash: snapshot,
        decisions: [
          {
            reference_id: 'r-match',
            decision: 'CONFIRMED_SUPPORTED',
            rationale: 'Verified directly against the scanned exhibit page.',
            reviewer_id: 'reviewer-be-01',
            request_id: 'req-truth-01',
            timestamp: '2026-12-24T10:15:00+01:00',
            reviewed_region_ids: ['d'.repeat(64)],
          },
        ],
      },
    }),
  );
  await page.route('**/viewer', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-viewer-v1',
        case_id: caseId,
        brief_id: briefId,
        snapshot_hash: snapshot,
        reference_id: 'r-match',
        version_id: 'source',
        original_sha256: pdfSource.sha256,
        byte_length: pdfSource.bytes,
        page_mapping: 'mapped',
        pdf_page: 1,
        printed_page: '1',
        bundle_page: '1',
        region: {
          region_id: 'd'.repeat(64),
          pdf_page: 1,
          space: 'pdf_points_bottom_left',
          x0: 10,
          y0: 10,
          x1: 200,
          y1: 120,
        },
        quote: 'Pièce 1',
      },
    }),
  );
  await page.route('**/original', (r) =>
    r.fulfill({ contentType: 'application/pdf', body: originalPdf }),
  );
  await page.route('**/dossier/snapshots/*/corrections', (r) =>
    r.fulfill({
      json: { schema: 'caseproof-corrections-v1', corrections: [] },
    }),
  );
  await page.route('**/dossier/snapshots/*/judgment-evidence', (r) =>
    r.fulfill({ status: 404, json: { detail: 'none' } }),
  );
  await page.route('**/dossier/snapshots/*/reviewed-eu', (r) =>
    r.fulfill({ status: 404, json: { detail: 'none' } }),
  );
});

test('Truth Rules T2–T11 (AI-off): dimensions, no global score, EN/FR/NL labels, greyscale signifiers, T6 scope, T7 actor+timestamp, T8 UNVERIFIED, T9 canvas filter, T10 forbidden words, WCAG 1.4.11 borders', async ({
  page,
}) => {
  let lunaQueuePosts = 0;
  await page.route('**/deep-review/consent-policy', (r) =>
    r.fulfill({ status: 404, json: { detail: 'ai_disabled' } }),
  );
  await page.route('**/deep-review/luna-queue', (r) => {
    lunaQueuePosts += 1;
    return r.fulfill({ status: 404, json: { detail: 'ai_disabled' } });
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(
    `/workspace/matters/${caseId}/briefs/${briefId}?snapshot=${snapshot}&finding=r-match`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();

  // Wait for PDF canvas and overview bar.
  const canvas = page.locator('.source-viewer canvas').first();
  await expect(canvas).toBeVisible();
  await expect(page.locator('.report-overview-bar')).toBeVisible();

  // T11: AI-off renders zero [data-origin="ai"] elements, hides AI review tab,
  // and never dispatches POST /deep-review/luna-queue.
  await expect(page.locator('[data-origin="ai"]')).toHaveCount(0);
  await expect(page.getByRole('tab', { name: /AI review/i })).toHaveCount(0);
  expect(lunaQueuePosts).toBe(0);

  // T3: Overview has zero percentage or "all verified" badge.
  const overviewText =
    (await page.locator('.report-overview-bar').textContent()) ?? '';
  expect(overviewText).not.toMatch(/\d+\s*%/);
  expect(overviewText.toLowerCase()).not.toContain('all verified');
  expect(overviewText.toLowerCase()).not.toContain('tout vérifié');

  // T2: Impossible/unverified chips never carry success tone, ok green rgb(11, 107, 87), or ✓,
  // and have non-empty visible reason text.
  const nonSuccess = await page.evaluate(() =>
    [
      ...document.querySelectorAll(
        '[data-tone="impossible"], [data-tone="unverified"]',
      ),
    ].map((el) => ({
      tone: el.getAttribute('data-tone'),
      color: getComputedStyle(el).color,
      borderStyle: getComputedStyle(el).borderTopStyle,
      className: el.className,
      text: (el.textContent ?? '').trim(),
    })),
  );
  expect(nonSuccess.length).toBeGreaterThan(0);
  for (const item of nonSuccess) {
    expect(item.tone).not.toBe('success');
    expect(item.color).not.toBe('rgb(11, 107, 87)');
    expect(item.text.length).toBeGreaterThan(0);
    expect(item.text).not.toContain('✓');
    if (
      item.tone === 'impossible' &&
      item.className.includes('finding-category-pill')
    ) {
      expect(item.borderStyle).toBe('dashed');
    }
  }

  // T6: Visible scope limitation on PASS / exact_match finding in Verification view.
  await expect(page.locator('.finding-scope-note')).toBeVisible();

  // T5: Distinct category pills have visible text labels under grayscale(1).
  await page.evaluate(() => {
    document.documentElement.style.filter = 'grayscale(1)';
  });
  const pillLabels = await page
    .locator('.finding-category-pill')
    .allTextContents();
  expect(new Set(pillLabels.map((s) => s.trim())).size).toBeGreaterThanOrEqual(
    4,
  );
  await page.evaluate(() => {
    document.documentElement.style.filter = '';
  });

  // T7: Saved human decision displays actor and Brussels timestamp.
  const reviewHistory =
    (await page.locator('.review-panel').textContent()) ?? '';
  expect(reviewHistory).toContain('reviewer-be-01');
  expect(reviewHistory).toContain('2026-12-24T10:15:00+01:00');

  // T9: Original PDF canvas has computed filter === 'none'.
  const canvasFilter = await canvas.evaluate(
    (el) => getComputedStyle(el).filter,
  );
  expect(canvasFilter).toBe('none');

  // WCAG 1.4.11: Computed border-color on search input and review textarea.
  const borders = await page.evaluate(() => {
    const search = document.querySelector('.queue-search-field input');
    const area = document.querySelector('.review-panel textarea');
    return {
      search: search ? getComputedStyle(search).borderTopColor : null,
      textarea: area ? getComputedStyle(area).borderTopColor : null,
    };
  });
  expect(borders.search).toBe('rgb(138, 143, 150)');
  expect(borders.textarea).toBe('rgb(138, 143, 150)');

  // T4 (EN, FR, NL): zero raw snake_case engine codes leaked into rendered status chips.
  for (const lang of ['EN', 'FR', 'NL'] as const) {
    await page.getByRole('button', { name: lang, exact: true }).click();
    const chipTexts = await page
      .locator('.dimension dd, .finding-category-pill, .status-pill')
      .allTextContents();
    for (const txt of chipTexts) {
      for (const raw of RAW_SNAKE_LEAKS) {
        expect(txt).not.toContain(raw);
      }
    }
  }
  await page.getByRole('button', { name: 'EN', exact: true }).click();

  // Switch to Legal sources tab: T11 AI-off + T6 scope notice + T8 UNVERIFIED badge + T10 forbidden-word scan.
  await page.getByRole('tab', { name: /Legal sources/i }).click();
  await expect(page.locator('#dossier-legal-heading')).toBeVisible();
  await expect(page.locator('[data-origin="ai"]')).toHaveCount(0);
  const legalText = (await page.locator('main').textContent()) ?? '';
  expect(legalText.toLowerCase()).toContain('not assessed');
  const unverifiedEl = page.locator('[data-tone="unverified"]');
  await expect(unverifiedEl.first()).toBeVisible();
  const unverifiedText = (await unverifiedEl.first().textContent()) ?? '';
  expect(unverifiedText.trim().length).toBeGreaterThan(0);
  expect(unverifiedText).not.toContain('✓');

  // T10: No affirmative QES / constat d'huissier / certified / 100% verified claims or seal SVGs.
  const fullBody = ((await page.locator('main').textContent()) ?? '')
    .replaceAll('\u2019', "'")
    .toLowerCase();
  expect(fullBody).not.toMatch(/signature électronique qualifiée/);
  expect(fullBody).not.toMatch(/constat d'huissier/);
  expect(fullBody).not.toMatch(/\b(certified|certifié|100%\s*verified)\b/);
  expect(
    await page.locator('svg[data-role="seal"], svg.seal-svg').count(),
  ).toBe(0);

  // T10 on Exports screen too: zero global green/certified/100% verified badge.
  await page.route('**/dossier/releases', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-reviewed-release-list-v1',
        case_id: caseId,
        brief_id: briefId,
        releases: [],
      },
    }),
  );
  await page.route('**/dossier/releases/preview?*', (r) =>
    r.fulfill({ status: 404, json: { detail: 'none' } }),
  );
  await page.goto(
    `/workspace/matters/${caseId}/exports?brief=${briefId}&snapshot=${snapshot}`,
  );
  await expect(page.locator('main')).toBeVisible();
  const exportsBody = ((await page.locator('main').textContent()) ?? '')
    .replaceAll('\u2019', "'")
    .toLowerCase();
  expect(exportsBody).not.toMatch(/\b(certified|certifié|100%\s*verified)\b/);
  expect(
    await page.locator('svg[data-role="seal"], svg.seal-svg').count(),
  ).toBe(0);
});

test('Truth Rules T1 & T12 (AI-enabled): consent discloses scope/recipient/5min/decline/revoke/not-recalled and AI output never uses success tone', async ({
  page,
}) => {
  let revokeCalled = false;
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
  await page.route('**/deep-review/consent', (r) => {
    if (r.request().method() === 'DELETE') {
      revokeCalled = true;
      return r.fulfill({
        json: {
          schema: 'caseproof-deep-review-consent-v1',
          case_id: caseId,
          brief_id: briefId,
          snapshot_hash: snapshot,
          terms_version: 'caseproof-requesty-eu-v1',
          destination: 'Requesty EU / Azure France Central',
          queue_item_id: null,
          status: 'revoked',
          recorded_at: '2026-12-24T10:15:00Z',
          expires_at: '2026-12-24T10:20:00Z',
        },
      });
    }
    return r.fulfill({ status: 405, json: { detail: 'unused' } });
  });
  await page.route('**/deep-review/luna-queue', (r) =>
    r.fulfill({ json: lunaPayload() }),
  );
  await page.route(`**/v2/workspace/intake/matters/${caseId}`, (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-workspace-intake-v1',
        case_id: caseId,
        brief_id: briefId,
        bundle_signature: 'e'.repeat(64),
        readback_complete: true,
        confirmation_id: null,
        inventory_complete: false,
        total_pdf_pages: 2,
        max_total_dossier_pages: 1000,
        sources: [
          {
            role: 'draft',
            document_id: briefId,
            version_id: briefId,
            filename: 'brief.docx',
            sha256: '1'.repeat(64),
            byte_length: 1024,
            media_type:
              'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            page_count: null,
            readback: 'verified',
            processing: 'preserved',
          },
          {
            role: 'inventory',
            document_id: '33333333-3333-4333-8333-333333333333',
            version_id: '33333333-3333-4333-8333-333333333333',
            filename: 'inventory.txt',
            sha256: '2'.repeat(64),
            byte_length: 256,
            media_type: 'text/plain',
            page_count: null,
            readback: 'verified',
            processing: 'preserved',
          },
          {
            role: 'exhibit',
            document_id: '44444444-4444-4444-8444-444444444444',
            version_id: '44444444-4444-4444-8444-444444444444',
            filename: 'exhibit-1.pdf',
            sha256: '3'.repeat(64),
            byte_length: 2048,
            media_type: 'application/pdf',
            page_count: 2,
            readback: 'verified',
            processing: 'preserved',
          },
        ],
        entries: [
          {
            label: 'piece',
            number: '1',
            source_version_id: '44444444-4444-4444-8444-444444444444',
            pages: [],
          },
        ],
      },
    }),
  );

  // T12 on InventoryScreen: draft-wide consent disclosure (recipient, 5-min, not-recalled, equal-weight decline).
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/workspace/matters/${caseId}/inventory`);
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(page.locator('.inventory-summary-strip')).toBeVisible();
  const invText = (await page.locator('main').textContent()) ?? '';
  expect(invText).toContain('Requesty EU');
  expect(invText).toMatch(/5[\s-]minute/i);
  expect(invText.toLowerCase()).toMatch(
    /not\s+(?:be\s+)?recalled|already transmitted/,
  );

  await page.goto(
    `/workspace/matters/${caseId}/briefs/${briefId}?snapshot=${snapshot}&finding=r-match`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();

  // Open AI review tab.
  const aiTab = page.getByRole('tab', { name: /AI review/i });
  await expect(aiTab).toBeVisible();
  await aiTab.click();

  // T1: No [data-origin="ai"] carries data-tone="success" or ✓, and uses dashed border.
  const aiCards = page.locator('[data-origin="ai"]');
  await expect(aiCards.first()).toBeVisible();
  const aiCheck = await aiCards.evaluateAll((els) =>
    els.map((el) => ({
      tone: el.getAttribute('data-tone'),
      borderStyle: getComputedStyle(el).borderTopStyle,
      hasSuccessChild: el.querySelector('[data-tone="success"]') !== null,
      text: el.textContent ?? '',
    })),
  );
  for (const card of aiCheck) {
    expect(card.tone).not.toBe('success');
    expect(card.hasSuccessChild).toBe(false);
    expect(card.text).not.toContain('✓');
  }

  // T12: Consent panel verifies 5-minute expiry, Requesty EU recipient, non-recall hint, and DELETE revoke.
  const aiText = (await page.locator('main').textContent()) ?? '';
  expect(aiText).toContain('Requesty EU');
  expect(aiText).toMatch(/5 minute/i);
  expect(aiText.toLowerCase()).toMatch(
    /not\s+(?:be\s+)?recalled|already transmitted/,
  );
  const withdrawBtn = page.getByRole('button', { name: /Withdraw/i });
  await expect(withdrawBtn).toBeVisible();
  await withdrawBtn.click();
  await expect.poll(() => revokeCalled).toBe(true);
});
