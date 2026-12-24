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
  expect(tokens.controlLine).toBe('#737982');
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

  // Compare rendered control boundaries to both the control fill and its
  // surrounding surface, including semi-transparent CSS and hover/focus.
  const input = page.locator('.queue-search-field input');
  const secondary = page
    .locator('.queue-filter-group .button-secondary')
    .last();
  for (const control of [input, secondary]) {
    for (const state of ['normal', 'hover', 'focus'] as const) {
      if (state === 'hover') await control.hover();
      if (state === 'focus') await control.focus();
      const computed = await control.evaluate((element) => {
        type RGBA = [number, number, number, number];
        const rgba = (value: string): RGBA => {
          const n = value.match(/[\d.]+/g)?.map(Number) ?? [];
          return [n[0] ?? 0, n[1] ?? 0, n[2] ?? 0, n[3] ?? 1];
        };
        const composite = (above: RGBA, below: RGBA): RGBA => [
          above[0] * above[3] + below[0] * (1 - above[3]),
          above[1] * above[3] + below[1] * (1 - above[3]),
          above[2] * above[3] + below[2] * (1 - above[3]),
          1,
        ];
        const layers: RGBA[] = [];
        for (
          let parent = element.parentElement;
          parent;
          parent = parent.parentElement
        ) {
          layers.unshift(rgba(getComputedStyle(parent).backgroundColor));
        }
        const outer = layers.reduce((below, above) => composite(above, below), [
          255, 255, 255, 1,
        ] as RGBA);
        const style = getComputedStyle(element);
        const inner = composite(rgba(style.backgroundColor), outer);
        const border = composite(rgba(style.borderTopColor), inner);
        const luminance = (color: RGBA) =>
          color
            .slice(0, 3)
            .map((value) => {
              const t = value / 255;
              return t <= 0.04045 ? t / 12.92 : ((t + 0.055) / 1.055) ** 2.4;
            })
            .reduce(
              (sum, value, i) => sum + value * [0.2126, 0.7152, 0.0722][i]!,
              0,
            );
        const contrast = (a: RGBA, b: RGBA) => {
          const x = luminance(a),
            y = luminance(b);
          return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
        };
        const focus = composite(rgba(style.outlineColor), outer);
        return {
          borderInside: contrast(border, inner),
          borderOutside: contrast(border, outer),
          focus: contrast(focus, outer),
          outlineStyle: style.outlineStyle,
        };
      });
      // A boundary separating fill from surrounding surface is sufficient.
      expect(
        computed.borderOutside,
        state + ' outer boundary',
      ).toBeGreaterThanOrEqual(3);
      expect(
        computed.borderInside,
        state + ' inner boundary',
      ).toBeGreaterThanOrEqual(3);
      if (state === 'focus' && computed.outlineStyle !== 'none') {
        expect(computed.focus).toBeGreaterThanOrEqual(3);
      }
    }
  }

  for (const lang of ['FR', 'NL'] as const) {
    await page.getByRole('button', { name: lang, exact: true }).click();
    for (const width of [1440, 1366, 1280]) {
      await page.setViewportSize({ width, height: 900 });
      const draft = await page.locator('.cockpit-draft').boundingBox();
      const evidence = await page.locator('.cockpit-evidence').boundingBox();
      expect(draft?.width).toBeGreaterThanOrEqual(360);
      expect(evidence?.width).toBeGreaterThanOrEqual(360);
      if (width === 1440) {
        await expect(
          page.getByRole('separator', {
            name:
              lang === 'FR'
                ? 'Redimensionner la liste des constats'
                : 'Breedte van de bevindingenlijst aanpassen',
            exact: true,
          }),
        ).toBeVisible();
        await expect(
          page.getByRole('separator', {
            name:
              lang === 'FR'
                ? 'Redimensionner les panneaux du projet et de la source'
                : 'Breedte van de ontwerp- en bronpanelen aanpassen',
            exact: true,
          }),
        ).toBeVisible();
      }
    }
    for (const width of [390, 320]) {
      await page.setViewportSize({ width, height: 844 });
      await page.evaluate(() => window.scrollTo(0, 0));
      const switcher = page.locator('.mobile-pane-switcher');
      await expect(switcher).toBeInViewport();
      const box = await switcher.boundingBox();
      expect(box?.y).toBeLessThan(140);
      for (const button of await switcher.getByRole('button').all()) {
        expect((await button.boundingBox())?.height).toBeGreaterThanOrEqual(44);
      }
      await switcher.getByRole('button').nth(2).click();
      await expect(page.locator('.cockpit-evidence')).toBeVisible();
      await expect(page.locator('.cockpit-draft')).toBeHidden();
      await expect(page.locator('.source-viewer')).toHaveAttribute(
        'aria-label',
        lang === 'FR'
          ? 'Inspection du PDF conservé'
          : 'Inspectie van bewaarde PDF',
      );
      await expect(
        page.locator('.source-viewer canvas').first(),
      ).toHaveAttribute(
        'aria-label',
        lang === 'FR'
          ? 'Pixels de la page PDF conservée'
          : 'Pixels van de bewaarde PDF-pagina',
      );

      await expect(
        page.locator('.source-viewer canvas').first(),
      ).toBeInViewport({ ratio: 0.05 });
      // A canvas element which is still opening is not evidence. Verify the
      // actual rendered status and nonwhite pixels of the synthetic PDF.
      await expect(page.locator('.viewer-status-bar')).toContainText(
        lang === 'FR' ? 'Page originale affichée.' : 'Bronpagina weergegeven.',
      );
      await expect
        .poll(async () =>
          page
            .locator('.source-viewer canvas')
            .first()
            .evaluate((el) => {
              const canvas = el as HTMLCanvasElement;
              if (!canvas.width || !canvas.height) return false;
              const ctx = canvas.getContext('2d');
              if (!ctx) return false;
              const bytes = ctx.getImageData(
                0,
                0,
                canvas.width,
                canvas.height,
              ).data;
              for (let i = 0; i < bytes.length; i += 4) {
                if (
                  bytes[i + 3] &&
                  (bytes[i]! < 200 ||
                    bytes[i + 1]! < 200 ||
                    bytes[i + 2]! < 200)
                )
                  return true;
              }
              return false;
            }),
        )
        .toBe(true);
      await page.screenshot({
        path: 'test-results/v02-original-' + lang + '-' + width + '.png',
      });

      await switcher.getByRole('button').nth(1).click();
      await expect(page.locator('.cockpit-draft')).toBeVisible();
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.evaluate(() => window.scrollTo(0, 0));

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
