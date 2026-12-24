import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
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

test('Phase 1 design system: single canonical tokens, neutral PDF chip, 17px draft card in FR & NL, collapsible rail, and axe', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.addInitScript(() => {
    window.caseproofSession = {
      getBearer: async () => 'synthetic-phase1-owner',
    };
  });
  await page.route('**/dossier?*', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-dossier-v1',
        case_id: caseId,
        brief_id: brief,
        snapshot_hash: snapshot,
        coverage: { fully_checked: false, unprocessed_regions: 0 },
        findings: [
          {
            reference_id: 'ref-1',
            literal: 'Pièce 1, p. 1',
            identity: 'resolved',
            page_mapping: 'mapped',
            fidelity: 'exact_match',
            support: 'not_assessed',
            visual_assessment: { regions: [{ region_id: 'c'.repeat(64) }] },
          },
        ],
      },
    }),
  );
  await page.route('**/draft-context', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-draft-excerpt-v1',
        case_id: caseId,
        brief_id: brief,
        snapshot_hash: snapshot,
        reference_id: 'ref-1',
        original_sha256: 'b'.repeat(64),
        available: true,
        region: 'word/document.xml',
        excerpt: 'Before Pièce 1, p. 1 after',
        selection_start: 7,
        selection_end: 20,
        reason: null,
      },
    }),
  );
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
  await page.route('**/viewer', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-viewer-v1',
        case_id: caseId,
        brief_id: brief,
        snapshot_hash: snapshot,
        reference_id: 'ref-1',
        version_id: 'source',
        original_sha256: source.sha256,
        byte_length: source.bytes,
        page_mapping: 'mapped',
        pdf_page: 1,
        legacy_region_count: 0,
        geometry_policy: 'derived_pdf_text_only_legacy_raster_not_projected',
      },
    }),
  );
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

  await page.goto(
    `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();

  // Check canonical tokens in runtime computed styles (no silent overrides)
  const tokens = await page.evaluate(() => {
    const cs = getComputedStyle(document.documentElement);
    return {
      warning: cs.getPropertyValue('--warning').trim(),
      success: cs.getPropertyValue('--success').trim(),
      controlLine: cs.getPropertyValue('--control-line').trim(),
      unverified: cs.getPropertyValue('--unverified').trim(),
      fontDisplay: cs.getPropertyValue('--font-display').trim(),
    };
  });
  expect(tokens.warning).toBe('#8a4f00');
  expect(tokens.success).toBe('#0b6b57');
  expect(tokens.controlLine).toBe('#8a8f96');
  expect(tokens.unverified).toBe('#4a3b6b');
  expect(tokens.fontDisplay).not.toContain('Space Grotesk');

  // Human support dimension must use derived purple tone, never green success
  const humanDim = page
    .locator('.cockpit-reference-dimensions .dimension')
    .nth(3);
  await expect(humanDim).toHaveAttribute('data-tone', 'derived');

  // PDF file-type chip must be neutral, not danger red
  const pdfChipColor = await page
    .locator('.doc-type-pdf')
    .evaluate((el) => getComputedStyle(el).color);
  expect(pdfChipColor).not.toBe('rgb(166, 27, 27)');

  // Draft reference card preserves 17px serif across EN, FR, and NL (no English aria-label CSS coupling)
  for (const lang of ['EN', 'FR', 'NL'] as const) {
    await page.getByRole('button', { name: lang, exact: true }).click();
    await expect(
      page.locator('.cockpit-draft .draft-reference-card'),
    ).toHaveCSS('font-size', '17px');
  }

  // Collapsible desktop rail expands reading area cleanly
  await page.getByRole('button', { name: 'EN', exact: true }).click();
  await page.getByRole('button', { name: 'Collapse rail' }).click();
  await expect(page.locator('.app-shell')).toHaveClass(
    /app-shell-rail-collapsed/,
  );
  await page.getByRole('button', { name: 'Expand rail' }).click();
  await expect(page.locator('.app-shell')).not.toHaveClass(
    /app-shell-rail-collapsed/,
  );

  // Axe accessibility check in FR
  await page.getByRole('button', { name: 'FR', exact: true }).click();
  const axe = await new AxeBuilder({ page }).analyze();
  const seriousOrCritical = axe.violations.filter(
    (v) => v.impact === 'serious' || v.impact === 'critical',
  );
  expect(seriousOrCritical).toEqual([]);
});
