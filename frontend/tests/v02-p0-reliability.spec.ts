import { test, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';

const caseId = '11111111-1111-4111-8111-111111111111';
const brief = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const manifest = JSON.parse(
  await readFile(
    'tests/viewer-comparison/generated/fixtures/manifest.json',
    'utf8',
  ),
) as { fixtures: { name: string; sha256: string; bytes: number }[] };
const source = manifest.fixtures.find((r) => r.name === 'mixed')!;
const originalPdf = await readFile(
  'tests/viewer-comparison/generated/fixtures/mixed.pdf',
);
const scopeUrl = `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}`;

function baseFinding(
  reference_id: string,
  literal: string,
  overrides: Record<string, unknown> = {},
) {
  return {
    reference_id,
    literal,
    identity: 'resolved',
    page_mapping: 'mapped',
    fidelity: 'exact_match',
    support: 'not_assessed',
    visual_assessment: { regions: [{ region_id: 'c'.repeat(64) }] },
    ...overrides,
  };
}

async function mockDossier(
  page: Parameters<typeof test>[0] extends never
    ? never
    : import('@playwright/test').Page,
  findings: Record<string, unknown>[],
  legal_check?: Record<string, unknown>,
) {
  const report = {
    schema: 'caseproof-dossier-v1',
    case_id: caseId,
    brief_id: brief,
    snapshot_hash: snapshot,
    coverage: { fully_checked: false, unprocessed_regions: 0 },
    findings,
    ...(legal_check ? { legal_check } : {}),
  };
  await page.addInitScript(() => {
    window.caseproofSession = {
      getBearer: async () => 'synthetic-review-owner',
    };
  });
  await page.route('**/dossier?*', (route) => route.fulfill({ json: report }));
  await page.route('**/draft-context', (route) => {
    const refId =
      route.request().url().split('/references/')[1]?.split('/')[0] ?? 'ref-1';
    const match = findings.find((f) => f.reference_id === refId);
    const literal =
      typeof match?.literal === 'string' ? match.literal : 'Pièce 1, p. 1';
    return route.fulfill({
      json: {
        schema: 'caseproof-draft-excerpt-v1',
        case_id: caseId,
        brief_id: brief,
        snapshot_hash: snapshot,
        reference_id: refId,
        original_sha256: 'b'.repeat(64),
        available: true,
        region: 'word/document.xml',
        excerpt: `Before ${literal} after`,
        selection_start: 7,
        selection_end: 7 + literal.length,
        reason: null,
      },
    });
  });
  await page.route('**/correction-anchor', (route) => {
    const refId =
      route.request().url().split('/references/')[1]?.split('/')[0] ?? 'ref-1';
    const match = findings.find((f) => f.reference_id === refId);
    const literal =
      typeof match?.literal === 'string' ? match.literal : 'Pièce 1, p. 1';
    return route.fulfill({
      json: {
        snapshot_hash: snapshot,
        brief_version_id: brief,
        reference_id: refId,
        original_sha256: 'b'.repeat(64),
        before: literal,
        paragraph_index: 0,
        locator_identity: {
          schema: 'caseproof-docx-locator-v1',
          source_version_id: brief,
          part_path: 'word/document.xml',
          paragraph_index: 0,
          paragraph_sha256: 'd'.repeat(64),
          start_codepoint: 7,
          end_codepoint: 7 + literal.length,
          exact_text: literal,
        },
      },
    });
  });
  await page.route('**/reviews?*', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-review-ledger-v1',
        case_id: caseId,
        brief_id: brief,
        snapshot_hash: snapshot,
        decisions: [],
      },
    }),
  );
  await page.route('**/viewer', (route) => {
    const refId =
      route.request().url().split('/references/')[1]?.split('/')[0] ?? 'ref-1';
    return route.fulfill({
      json: {
        schema: 'caseproof-viewer-v1',
        case_id: caseId,
        brief_id: brief,
        snapshot_hash: snapshot,
        reference_id: refId,
        version_id: 'source',
        original_sha256: source.sha256,
        byte_length: source.bytes,
        page_mapping: 'mapped',
        pdf_page: 1,
        legacy_region_count: 0,
        geometry_policy: 'derived_pdf_text_only_legacy_raster_not_projected',
      },
    });
  });
  await page.route('**/viewer/regions', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-raster-overlays-v1',
        snapshot_hash: snapshot,
        original_sha256: source.sha256,
        source_version_id: 'source',
        regions: [],
        unassessed_region_count: 0,
        interpretation: 'navigation_only_never_a_verdict',
      },
    }),
  );
  await page.route('**/viewer/original', (route) =>
    route.fulfill({
      body: originalPdf,
      contentType: 'application/pdf',
      headers: {
        'X-CaseProof-Snapshot': snapshot,
        'X-CaseProof-Original-SHA256': source.sha256,
      },
    }),
  );
  await page.route('**/deep-review/**', (route) =>
    route.fulfill({ status: 404, json: { error: 'unavailable' } }),
  );
  await page.goto(scopeUrl);
  await page.getByRole('button', { name: 'Connect session' }).click();
}

test('UX-01: unsaved rationale and raw correction edits guard finding switches, j/k, and localize in FR', async ({
  page,
}) => {
  await mockDossier(page, [
    baseFinding('ref-1', 'Pièce 1, p. 1', { fidelity: 'quote_not_found' }),
    baseFinding('ref-2', 'Pièce 2, p. 2', { fidelity: 'ocr_unreliable' }),
  ]);

  const reviewTextarea = page.locator('.review-panel textarea');
  await expect(reviewTextarea).toBeVisible();
  await reviewTextarea.fill('Synthetic unsaved rationale note');

  // Filtering or searching while dirty must keep the active finding open with text intact
  await page.getByRole('button', { name: 'Show all' }).click();
  await expect(reviewTextarea).toHaveValue('Synthetic unsaved rationale note');
  await page.locator('.queue-search-field input').fill('Pièce 2');
  await expect(reviewTextarea).toHaveValue('Synthetic unsaved rationale note');
  await page.getByRole('button', { name: 'Clear reference search' }).click();
  await expect(reviewTextarea).toHaveValue('Synthetic unsaved rationale note');

  // Switch via queue button -> blocked by dialog
  await page.locator('button.finding[data-reference-id="ref-2"]').click();
  const dialog = page.locator('dialog[open]');
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Leave unsaved work?');

  // Stay keeps the rationale intact
  await dialog.getByRole('button', { name: 'Stay here' }).click();
  await expect(dialog).toBeHidden();
  await expect(reviewTextarea).toHaveValue('Synthetic unsaved rationale note');

  // Switch via keyboard j -> blocked again
  await page.locator('button.finding[data-reference-id="ref-1"]').focus();
  await page.keyboard.press('j');
  await expect(dialog).toBeVisible();

  // Discard switches cleanly and does not leak text
  await dialog.getByRole('button', { name: 'Leave and discard form' }).click();
  await expect(
    page.locator('button.finding[data-reference-id="ref-2"]'),
  ).toHaveAttribute('aria-current', 'true');
  await expect(reviewTextarea).toHaveValue('');

  // Switch UI to FR and verify raw correction typing (before preview) is guarded in FR
  await page.getByRole('button', { name: 'FR', exact: true }).click();
  const correctionTextarea = page.locator('.correction-card textarea').nth(1);
  await correctionTextarea.fill('Pièce 2, p. 3');
  await page.locator('button.finding[data-reference-id="ref-1"]').click();
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText(
    'Quitter les modifications non enregistrées ?',
  );
  await dialog.getByRole('button', { name: 'Rester ici' }).click();
  await expect(correctionTextarea).toHaveValue('Pièce 2, p. 3');
});

test('R1: legal article switches and excluding filters guard the exact unsaved rationale', async ({
  page,
}) => {
  const failing = 'law-' + 'e'.repeat(64);
  const matching = 'law-' + 'f'.repeat(64);
  const legalFinding = (reference_id: string, literal: string) =>
    baseFinding(reference_id, literal, {
      finding_kind: 'legal',
      identity: 'not_assessed',
      page_mapping: 'unmapped',
      fidelity: 'not_assessed',
      visual_assessment: { regions: [] },
    });
  const legalRow = (
    reference_id: string,
    article: string,
    status: 'FAIL' | 'PASS',
  ) => ({
    reference_id,
    article,
    citation: `Art. ${article} C. civ.`,
    article_excerpt: 'Synthetic source passage.',
    article_excerpt_truncated: false,
    reason:
      status === 'FAIL'
        ? 'quotation_absent_from_corpus_article_text'
        : 'quotation_found_verbatim_in_corpus_article',
    draft_context: 'Synthetic draft passage.',
    draft_context_truncated: false,
    corpus_version: 'fixture',
    source_uri: null,
    source_sha256: 'c'.repeat(64),
    region: 'word/document.xml',
    start: 0,
    end: 12,
    quote: 'Synthetic source passage.',
    status,
  });
  await page.route('**/v2/**', (route) => route.fulfill({ json: {} }));
  await mockDossier(
    page,
    [
      legalFinding(failing, 'Art. 8.5 C. civ.'),
      legalFinding(matching, 'Art. 8.4 C. civ.'),
    ],
    {
      dataset_scope: 'synthetic_fixture_not_authority',
      status: 'checked_scope',
      corpus_pack_sha256: 'd'.repeat(64),
      skipped_regions: [],
      scanned_regions: ['word/document.xml'],
      omitted_rows: 0,
      claim_support: 'not_assessed',
      rows: [
        legalRow(failing, '8.5', 'FAIL'),
        legalRow(matching, '8.4', 'PASS'),
      ],
    },
  );
  await page.getByRole('button', { name: 'EN', exact: true }).click();
  await page.getByRole('tab', { name: /Legal sources/i }).click();
  const firstSummary = page
    .locator('summary')
    .filter({ hasText: 'Art. 8.5 C. civ.' });
  const secondSummary = page
    .locator('summary')
    .filter({ hasText: 'Art. 8.4 C. civ.' });
  await firstSummary.click();
  const first = firstSummary.locator('..');
  await first
    .getByRole('button', { name: 'Review this legal finding' })
    .click();
  const note = first.locator('.review-panel textarea');
  await note.fill('Do not lose or attach to a different article');
  await secondSummary.click();
  const second = secondSummary.locator('..');
  await second
    .getByRole('button', { name: 'Review this legal finding' })
    .click();
  const dialog = page.locator('dialog[open]');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Stay here' }).click();
  await expect(note).toHaveValue(
    'Do not lose or attach to a different article',
  );
  const passFilter = page.locator('.legal-status-filters button').last();
  await passFilter.click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Stay here' }).click();
  await expect(note).toHaveValue(
    'Do not lose or attach to a different article',
  );
  await second
    .getByRole('button', { name: 'Review this legal finding' })
    .click();
  await dialog.getByRole('button', { name: 'Leave and discard form' }).click();
  await expect(first.locator('.review-panel textarea')).toHaveCount(0);
  await expect(second.locator('.review-panel textarea')).toHaveValue('');
  await second
    .locator('.review-panel textarea')
    .fill('Different article rationale');
  await page.locator('.legal-status-filters button').nth(1).click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Leave and discard form' }).click();
  await page.locator('.legal-status-filters button').first().click();
  await expect(page.locator('.review-panel textarea')).toHaveCount(0);
  await secondSummary.click();
  await second
    .getByRole('button', { name: 'Review this legal finding' })
    .click();
  await expect(second.locator('.review-panel textarea')).toHaveValue('');
});

test('UX-02 & UX-03: 50 clean + 1 mismatch keeps exact order; 10 unique exhibits selector works without dead legal tabs', async ({
  page,
}) => {
  const findings: Record<string, unknown>[] = [];
  for (let i = 1; i <= 10; i++) {
    findings.push(
      baseFinding(`ref-${i}`, `Pièce ${i}, p. 1`, {
        version_id: `ver-${i}`,
      }),
    );
  }
  findings.push(
    baseFinding('ref-1-dup', 'Pièce 1, p. 4', { version_id: 'ver-1' }),
    baseFinding('law-1', 'Art. 8.4 BW', { finding_kind: 'legal' }),
  );
  for (let i = 11; i <= 50; i++) {
    findings.push(baseFinding(`ref-${i}`, `Pièce ${i}, p. 1`));
  }
  findings.push(
    baseFinding('ref-mismatch', 'Pièce 51, p. 2', {
      fidelity: 'quote_not_found',
    }),
  );

  await mockDossier(page, findings);

  // First queue item AND initial inspected finding must both be the single mismatch on page 1
  const firstQueueBtn = page.locator('button.finding').first();
  await expect(firstQueueBtn).toHaveAttribute(
    'data-reference-id',
    'ref-mismatch',
  );
  await expect(page.locator('#finding-title')).toContainText('Pièce 51, p. 2');

  // Compact searchable exhibit selector exposes all unique exhibits (never legal findings)
  const exhibitSelect = page.locator('.exhibit-selector-field select');
  await expect(exhibitSelect).toBeVisible();
  const optionsText = await exhibitSelect.locator('option').allTextContents();
  expect(optionsText.some((t) => t.includes('Art. 8.4 BW'))).toBe(false);
  expect(optionsText.some((t) => t.includes('Pièce 1 (2)'))).toBe(true);
  expect(optionsText.some((t) => t.includes('Pièce 10'))).toBe(true);

  // Select 10th exhibit directly and confirm it activates cleanly
  await exhibitSelect.selectOption('src:ver-10');
  await expect(page.locator('#finding-title')).toContainText('Pièce 10, p. 1');
});

test('UX-15: FR/NL queue rows show explicit dimension labels without contradictory shorthand', async ({
  page,
}) => {
  await mockDossier(page, [
    baseFinding('ref-unmapped', 'Pièce 1, p. 2', {
      identity: 'resolved',
      page_mapping: 'unmapped',
      fidelity: 'not_assessed',
      support: 'not_assessed',
    }),
    baseFinding('ref-clean', 'Pièce 2, p. 1', {
      identity: 'resolved',
      page_mapping: 'mapped',
      fidelity: 'exact_match',
      support: 'not_assessed',
    }),
  ]);

  // Check FR labels (with French non-breaking space before colon)
  await page.getByRole('button', { name: 'FR', exact: true }).click();
  const frUnmapped = page.locator(
    'button.finding[data-reference-id="ref-unmapped"]',
  );
  await expect(frUnmapped).toContainText('Contrôle impossible');
  await expect(frUnmapped).toContainText(
    'Pagination\u00A0: Page non localisée',
  );
  await expect(frUnmapped).not.toContainText('Résolue');

  await page.getByRole('button', { name: 'Tout afficher' }).click();
  const frClean = page.locator('button.finding[data-reference-id="ref-clean"]');
  await expect(frClean).toContainText(
    'Décision humaine\u00A0: Aucune décision',
  );

  // Check NL labels (no space before colon)
  await page.getByRole('button', { name: 'NL', exact: true }).click();
  const nlUnmapped = page.locator(
    'button.finding[data-reference-id="ref-unmapped"]',
  );
  await expect(nlUnmapped).toContainText('Controle onmogelijk');
  await expect(nlUnmapped).toContainText('Paginering: Pagina niet gevonden');
  await expect(nlUnmapped).not.toContainText('Opgelost');

  const nlClean = page.locator('button.finding[data-reference-id="ref-clean"]');
  await expect(nlClean).toContainText(
    'Menselijke beoordeling: Geen beslissing',
  );
});

test('UX-03 tablist: ArrowRight obeys dirty guard, restores focus on Stay, and active multi-finding tab does not jump', async ({
  page,
}) => {
  await mockDossier(page, [
    baseFinding('ref-1a', 'Pièce 1, p. 1', {
      version_id: 'ver-1',
      fidelity: 'quote_not_found',
    }),
    baseFinding('ref-1b', 'Pièce 1, p. 4', {
      version_id: 'ver-1',
      fidelity: 'ocr_unreliable',
    }),
    baseFinding('ref-2', 'Pièce 2, p. 2', {
      version_id: 'ver-2',
      fidelity: 'ocr_unreliable',
    }),
  ]);

  // Move to the second finding on Pièce 1 (ref-1b)
  await page.locator('button.finding[data-reference-id="ref-1b"]').click();
  await expect(page.locator('#finding-title')).toContainText('Pièce 1, p. 4');

  // Clicking the already-active Pièce 1 tab must NOT jump back to ref-1a
  const tab1 = page.locator('button.exhibit-tab[data-exhibit-key="src:ver-1"]');
  const tab2 = page.locator('button.exhibit-tab[data-exhibit-key="src:ver-2"]');
  await expect(tab1).toHaveAttribute('aria-selected', 'true');
  await tab1.click();
  await expect(page.locator('#finding-title')).toContainText('Pièce 1, p. 4');

  // Type dirty text -> ArrowRight on tab1 opens dialog, Stay restores focus to tab1
  const reviewTextarea = page.locator('.review-panel textarea');
  await reviewTextarea.fill('Dirty note on Pièce 1');
  await tab1.focus();
  await page.keyboard.press('ArrowRight');
  const dialog = page.locator('dialog[open]');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Stay here' }).click();
  await expect(dialog).toBeHidden();
  await expect(page.locator('#finding-title')).toContainText('Pièce 1, p. 4');
  await expect(tab1).toBeFocused();

  // Clear dirty text -> ArrowRight advances to tab2 and focuses it
  await reviewTextarea.fill('');
  await tab1.focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.locator('#finding-title')).toContainText('Pièce 2, p. 2');
  await expect(tab2).toHaveAttribute('aria-selected', 'true');
  await expect(tab2).toBeFocused();
});

test('R1: browser forward/back and logout cannot silently discard a rationale or correction', async ({
  page,
}) => {
  await page.route('**/v2/**', (route) => route.fulfill({ json: {} }));
  await mockDossier(page, [
    baseFinding('ref-1', 'Pièce 1, p. 1', { fidelity: 'quote_not_found' }),
    baseFinding('ref-2', 'Pièce 2, p. 2', { fidelity: 'ocr_unreliable' }),
  ]);
  await page.getByRole('button', { name: 'EN', exact: true }).click();
  const rationale = page.locator('.review-panel textarea');
  await expect(rationale).toBeVisible();
  await page.locator('a.brand').click();
  await expect(page).not.toHaveURL(new RegExp(snapshot));
  await page.goBack();
  await expect(rationale).toBeVisible();
  await rationale.fill('Unsubmitted rationale on this exact revision');
  const dialog = page.locator('dialog[open]');
  await page.evaluate(() => history.forward());
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Stay here' }).click();
  await expect(page).toHaveURL(new RegExp(snapshot));
  await expect(rationale).toHaveValue(
    'Unsubmitted rationale on this exact revision',
  );
  await page.evaluate(() => history.forward());
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Leave and discard form' }).click();
  await expect(page).not.toHaveURL(new RegExp(snapshot));
  await page.goBack();
  await expect(rationale).toHaveValue('');
  await rationale.fill('Still not recorded');
  await page.getByRole('button', { name: 'End session' }).click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Stay here' }).click();
  await expect(rationale).toHaveValue('Still not recorded');
});

test('R1: same-document Back can be refused or explicitly approved without draft transfer', async ({
  page,
}) => {
  await page.route('**/v2/**', (route) => route.fulfill({ json: {} }));
  await page.addInitScript(() => {
    if (!location.pathname.includes('/briefs/')) return;
    const current = location.href;
    history.replaceState({ idx: 0 }, '', '/workspace/');
    history.pushState({ idx: 1 }, '', current);
  });
  await mockDossier(page, [
    baseFinding('ref-1', 'Pièce 1, p. 1', { fidelity: 'quote_not_found' }),
  ]);
  await page.getByRole('button', { name: 'EN', exact: true }).click();
  const rationale = page.locator('.review-panel textarea');
  const correction = page.locator('.correction-card textarea').nth(1);
  await rationale.fill('Unsaved rationale');
  await correction.fill('Unsaved Word replacement');
  const dialog = page.locator('dialog[open]');
  await page.evaluate(() => history.back());
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Stay here' }).click();
  await expect(rationale).toHaveValue('Unsaved rationale');
  await expect(correction).toHaveValue('Unsaved Word replacement');
  await page.evaluate(() => history.back());
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Leave and discard form' }).click();
  await expect(page).not.toHaveURL(new RegExp(snapshot));
  await page.goForward();
  await expect(rationale).toHaveValue('');
  await expect(correction).toHaveValue('');
});
