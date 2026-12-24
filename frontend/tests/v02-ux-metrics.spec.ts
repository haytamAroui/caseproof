import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const caseId = '11111111-1111-4111-8111-111111111111';
const briefId = '00000001-1111-4111-8111-111111111111';
const snapshot = 'a'.repeat(64);
const releaseId = '33333333-3333-4333-8333-333333333333';
const digest = createHash('sha256').update('hello').digest('hex');
const mkId = (n: number) =>
  `${String(n).padStart(8, '0')}-1111-4111-8111-111111111111`;
const docxMime =
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

function build52Sources() {
  return [
    {
      filename: 'conclusions.docx',
      role: 'draft' as const,
      document_id: briefId,
      version_id: briefId,
      sha256: 'a'.repeat(64),
      byte_length: 4096,
      media_type: docxMime,
      page_count: null,
      readback: 'verified' as const,
      processing: 'preserved' as const,
    },
    {
      filename: 'bordereau.txt',
      role: 'inventory' as const,
      document_id: mkId(2),
      version_id: mkId(2),
      sha256: 'b'.repeat(64),
      byte_length: 2048,
      media_type: 'text/plain',
      page_count: null,
      readback: 'verified' as const,
      processing: 'preserved' as const,
    },
    ...Array.from({ length: 50 }, (_, idx) => {
      const n = idx + 1;
      const id = mkId(n + 2);
      return {
        filename: `exhibit-${String(n).padStart(2, '0')}.pdf`,
        role: 'exhibit' as const,
        document_id: id,
        version_id: id,
        sha256: n.toString(16).padStart(64, '0'),
        byte_length: 8192 + n,
        media_type: 'application/pdf',
        page_count: 20,
        readback: 'verified' as const,
        processing: 'preserved' as const,
      };
    }),
  ];
}

function build120Findings() {
  return Array.from({ length: 120 }, (_, i) => ({
    reference_id: `ref-${String(i + 1).padStart(3, '0')}`,
    literal:
      i % 2 === 0
        ? `Pièce ${(i % 50) + 1}, PDF p. 1`
        : `Stuk ${(i % 50) + 1}, PDF p. 1`,
    identity: i % 15 === 0 ? 'not_in_inventory' : 'resolved',
    page_mapping: i % 10 === 0 ? 'unmapped' : 'mapped',
    fidelity:
      i % 4 === 0
        ? 'quote_not_found'
        : i % 4 === 1
          ? 'exact_match'
          : 'translation_review_required',
    support: 'not_assessed',
  }));
}

function makeRelease(sourceCount: number) {
  const sources = Array.from({ length: sourceCount }, (_, i) => ({
    role: i === 0 ? 'draft' : i === 1 ? 'inventory' : 'exhibit',
    version_id: `${String(i + 1).padStart(8, '0')}-2222-4222-8222-222222222222`,
    sha256: (i + 1).toString(16).padStart(64, '0'),
  }));
  return {
    state: 'released',
    release_id: releaseId,
    brief_id: briefId,
    snapshot_hash: snapshot,
    manifest: {
      schema: 'caseproof-reviewed-release-v1',
      case_id: caseId,
      brief_id: briefId,
      snapshot_hash: snapshot,
      release_id: releaseId,
      bundle_signature: 'b'.repeat(64),
      review_count: 2,
      finding_count: 2,
      review_completeness: {
        policy_version: 'caseproof-release-completeness-v1',
        total_findings: 2,
        required_reviews: 2,
        reviewed_findings: 2,
        unreviewed_findings: 0,
        unreviewed_reference_ids: [],
        review_complete: true,
        can_release_complete: true,
        can_release_partial: false,
        text_coverage_complete: true,
        reference_recall_measured: false,
        reason_codes: ['REFERENCE_RECALL_UNMEASURED'],
        release_type: 'complete_review',
        partial_acknowledged: false,
      },
      coverage: {
        unprocessed_regions: 0,
        word_paragraph_scan: { paragraphs_encountered: 4, partial: false },
        text_coverage_complete: true,
        reference_recall_measured: false,
      },
      sources,
      source_links: sources.map((s) => ({
        ...s,
        original_path: `/v2/matters/${caseId}/briefs/${briefId}/dossier/history/${snapshot}/sources/${s.version_id}/original`,
      })),
      reference_links: [],
      limitations: ['Synthetic acceptance only.'],
      manifest_sha256: 'e'.repeat(64),
      server_receipt: 'f'.repeat(64),
      artifacts: {
        json: {
          sha256: digest,
          byte_length: 5,
          media_type: 'application/json',
        },
        markdown: {
          sha256: digest,
          byte_length: 5,
          media_type: 'text/markdown; charset=utf-8',
        },
        docx: {
          sha256: digest,
          byte_length: 5,
          media_type:
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        },
      },
    },
  };
}

const VIEWPORTS = [
  { name: '1440x900', width: 1440, height: 900 },
  { name: '1366x768', width: 1366, height: 768 },
  { name: '1280x844', width: 1280, height: 844 },
  { name: '1024x768', width: 1024, height: 768 },
  { name: '768x1024', width: 768, height: 1024 },
  { name: '390x844', width: 390, height: 844 },
  { name: '320x844', width: 320, height: 844 },
] as const;

test('v0.2.0 UX acceptance metrics benchmark (FR & NL, 7 viewports + 720px narrow resize, forced-colors, reduced-motion, axe)', async ({
  page,
}) => {
  test.setTimeout(120_000);
  const sources = build52Sources();
  const entries = sources
    .filter((s) => s.role === 'exhibit')
    .map((s, idx) => ({
      label: 'piece' as const,
      number: String(idx + 1),
      source_version_id: idx === 49 ? null : s.version_id,
      pages: [],
    }));
  const findings = build120Findings().map((finding, i) =>
    i === 1
      ? {
          ...finding,
          visual_assessment: { regions: [{ region_id: 'c'.repeat(64) }] },
        }
      : finding,
  );
  // A deliberately valid proof among the 120 mixed states: frozen synthetic PDF
  // bytes with their actual digest, not a fake canvas placeholder. This is a
  // layout/interaction benchmark, not a real 1,000-page OCR run.
  const fixtureManifest = JSON.parse(
    await readFile(
      'tests/viewer-comparison/generated/fixtures/manifest.json',
      'utf8',
    ),
  ) as { fixtures: { name: string; sha256: string; bytes: number }[] };
  const pdf = fixtureManifest.fixtures.find(
    (source) => source.name === 'mixed',
  )!;
  const original = await readFile(
    'tests/viewer-comparison/generated/fixtures/mixed.pdf',
  );
  expect(createHash('sha256').update(original).digest('hex')).toBe(pdf.sha256);
  const metrics: Record<string, unknown> = {
    recorded_at: new Date().toISOString(),
    sources_52: {},
    inventory_50: {},
    workbench_120: { viewports: {} },
    export_pinning: {},
    accessibility: {},
  };

  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-metrics' };
  });
  await page.route('**/v2/workspace/matters', (r) =>
    r.fulfill({
      json: { schema: 'caseproof-workspace-matters-v1', matters: [] },
    }),
  );
  await page.route(`**/v2/workspace/intake/matters/${caseId}`, (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-workspace-intake-v1',
        case_id: caseId,
        brief_id: briefId,
        bundle_signature: 'c'.repeat(64),
        sources,
        entries,
        confirmation_id: null,
        inventory_complete: false,
        readback_complete: true,
        total_pdf_pages: 1000,
        max_total_dossier_pages: 1000,
      },
    }),
  );
  await page.route(
    `**/v2/matters/${caseId}/briefs/${briefId}/dossier?snapshot_hash=${snapshot}`,
    (r) =>
      r.fulfill({
        json: {
          schema: 'caseproof-dossier-v1',
          case_id: caseId,
          brief_id: briefId,
          snapshot_hash: snapshot,
          sources: [],
          coverage: {
            detected: 120,
            checked: 108,
            unresolved: 12,
            reference_recall_measured: false,
            text_coverage_complete: true,
          },
          findings,
        },
      }),
  );
  await page.route('**/deep-review/consent-policy', (r) =>
    r.fulfill({ status: 404, json: { detail: 'ai_disabled' } }),
  );
  await page.route('**/deep-review/luna-queue', (r) =>
    r.fulfill({ status: 404, json: { detail: 'ai_disabled' } }),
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
  await page.route('**/draft-context', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-draft-excerpt-v1',
        case_id: caseId,
        brief_id: briefId,
        snapshot_hash: snapshot,
        reference_id: 'ref-002',
        original_sha256: 'a'.repeat(64),
        available: true,
        region: 'word/document.xml',
        excerpt: 'Before Stuk 2, PDF p. 1 after',
        selection_start: 7,
        selection_end: 22,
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
        decisions: [],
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
        reference_id: 'ref-002',
        version_id: 'source',
        original_sha256: pdf.sha256,
        byte_length: pdf.bytes,
        page_mapping: 'mapped',
        pdf_page: 1,
        legacy_region_count: 0,
        geometry_policy: 'derived_pdf_text_only_legacy_raster_not_projected',
      },
    }),
  );
  await page.route('**/viewer/regions', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-raster-overlays-v1',
        snapshot_hash: snapshot,
        original_sha256: pdf.sha256,
        source_version_id: 'source',
        regions: [],
        unassessed_region_count: 0,
        interpretation: 'navigation_only_never_a_verdict',
      },
    }),
  );
  await page.route('**/viewer/original', (r) =>
    r.fulfill({
      body: original,
      contentType: 'application/pdf',
      headers: {
        'X-CaseProof-Snapshot': snapshot,
        'X-CaseProof-Original-SHA256': pdf.sha256,
      },
    }),
  );
  await page.route('**/dossier/releases/preview?*', (r) =>
    r.fulfill({ status: 404, json: { detail: 'history_only' } }),
  );

  // 1. Sources (52 originals)
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/workspace/matters/${caseId}/sources`);
  await page.getByRole('button', { name: 'Connect session' }).click();
  const stickyBar = page.getByRole('region', { name: /Next action/i });
  await expect(stickyBar).toBeVisible();
  const sBox = await stickyBar.boundingBox();
  const sourcesHeight = await page.evaluate(
    () => document.documentElement.scrollHeight,
  );
  metrics.sources_52 = {
    document_height_px: sourcesHeight,
    sticky_bar_bottom_y: sBox ? Math.round(sBox.y + sBox.height) : null,
    sticky_within_viewport: sBox ? sBox.y + sBox.height <= 900 : false,
  };
  expect(sBox && sBox.y + sBox.height <= 900).toBe(true);

  // 2. Inventory (50 prebound unconfirmed PDFs)
  await page.goto(`/workspace/matters/${caseId}/inventory`);
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(page.locator('.inventory-table tbody tr')).toHaveCount(50);
  const selectCount = await page.locator('select').count();
  const invHeight = await page.evaluate(
    () => document.documentElement.scrollHeight,
  );
  metrics.inventory_50 = {
    mounted_select_count: selectCount,
    document_height_px: invHeight,
  };
  expect(selectCount).toBeLessThanOrEqual(3);

  // 3. Review Workbench (120 mixed FR/NL findings) across FR & NL + 7 viewports
  await page.goto(
    `/workspace/matters/${caseId}/briefs/${briefId}?snapshot=${snapshot}&finding=ref-002`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(page.locator('.report-overview-bar')).toBeVisible();

  const vpMetrics: Record<string, unknown> = {};
  for (const lang of ['FR', 'NL'] as const) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole('button', { name: lang, exact: true }).click();
    const locales: Record<string, unknown> = {};
    for (const vp of VIEWPORTS) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      // Independent fresh layout comparison, not cumulative source-focus state.
      // Previous viewport leaves split already restored below.
      await page.evaluate(() => window.scrollTo(0, 0));
      const entry: Record<string, unknown> = {
        width: vp.width,
        height: vp.height,
      };
      const proofStart = Date.now();
      let actions = 0;
      const switcher = page.locator('.mobile-pane-switcher');
      const isMobile = await switcher.isVisible();
      if (isMobile) {
        await expect(switcher).toBeInViewport();
        const swBox = await switcher.boundingBox();
        expect(swBox).not.toBeNull();
        expect(swBox!.y + swBox!.height).toBeLessThanOrEqual(vp.height);
        entry.mobile_switcher_y = Math.round(swBox!.y);
        entry.mobile_switcher_bottom_y = Math.round(swBox!.y + swBox!.height);
        entry.initial_source_y =
          (await page.locator('.source-viewer canvas').first().boundingBox())
            ?.y ?? null;
        // Actual first-fold source-pane action instead of scrolling past diagnostics.
        await switcher.getByRole('button').nth(2).click();
        actions++;
      } else {
        const draftBox = await page.locator('.cockpit-draft').boundingBox();
        const proofBox = await page.locator('.cockpit-evidence').boundingBox();
        expect(draftBox?.width).toBeGreaterThanOrEqual(360);
        expect(proofBox?.width).toBeGreaterThanOrEqual(360);
        entry.draft_width_px = Math.round(draftBox!.width);
        entry.evidence_width_px = Math.round(proofBox!.width);
      }
      const canvas = page.locator('.source-viewer canvas').first();
      await expect(page.locator('.viewer-status-bar')).toContainText(
        lang === 'FR' ? 'Page originale affichée.' : 'Bronpagina weergegeven.',
      );
      const initialBox = await canvas.boundingBox();
      if (!isMobile) {
        entry.initial_source_y = initialBox ? Math.round(initialBox.y) : null;
        const initialRatio = await canvas.evaluate(
          (el) =>
            new Promise<number>((resolve) => {
              const observer = new IntersectionObserver(([position]) => {
                observer.disconnect();
                resolve(position?.intersectionRatio ?? 0);
              });
              observer.observe(el);
            }),
        );
        entry.initial_source_visible_fraction = initialRatio;
        if (initialRatio < 0.05) {
          const sourceFocus = page
            .locator('.cockpit-view-switch')
            .getByRole('button')
            .nth(2);
          const actionBox = await sourceFocus.boundingBox();
          expect(actionBox).not.toBeNull();
          expect(actionBox!.y).toBeGreaterThanOrEqual(0);
          expect(actionBox!.y + actionBox!.height).toBeLessThanOrEqual(
            vp.height,
          );
          expect(actionBox!.height).toBeGreaterThanOrEqual(44);
          entry.source_focus_y = Math.round(actionBox!.y);
          await sourceFocus.click();
          await expect(page.locator('.viewer-scroll')).toBeFocused();
          actions++;
        }
      }
      await expect(canvas).toBeInViewport({ ratio: 0.05 });
      await expect(page.locator('.viewer-status-bar')).toContainText(
        lang === 'FR' ? 'Page originale affichée.' : 'Bronpagina weergegeven.',
      );
      const nonwhite = async () =>
        canvas.evaluate((el) => {
          const c = el as HTMLCanvasElement;
          if (!c.width || !c.height) return 0;
          const data = c
            .getContext('2d')
            ?.getImageData(0, 0, c.width, c.height).data;
          if (!data) return 0;
          let pixels = 0;
          for (let i = 0; i < data.length; i += 4)
            if (
              data[i + 3]! > 0 &&
              (data[i]! < 200 || data[i + 1]! < 200 || data[i + 2]! < 200)
            )
              pixels++;
          return pixels;
        });
      await expect.poll(nonwhite).toBeGreaterThan(10);
      entry.nonwhite_pixels = await nonwhite();
      entry.source_bounds = await canvas.boundingBox();
      entry.first_proof_actions = actions;
      entry.layout_to_ready_proof_ms = Date.now() - proofStart;
      entry.source_sha256 = pdf.sha256;
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      );
      expect(overflow).toBeLessThanOrEqual(1);
      entry.overflow_px = overflow;
      expect(actions).toBeLessThanOrEqual(1);
      locales[vp.name] = entry;
      if (!isMobile && actions === 1) {
        await page
          .locator('.cockpit-view-switch')
          .getByRole('button')
          .first()
          .click();
        await expect(page.locator('.cockpit-inspection')).toHaveClass(
          /cockpit-mode-split/,
        );
      } else if (isMobile) {
        await switcher.getByRole('button').nth(1).click();
        await expect(page.locator('.cockpit-evidence')).toBeHidden();
      }
    }
    vpMetrics[lang] = locales;
  }

  // A narrow resize is only a responsive layout check, NOT physical browser zoom.
  // Genuine Chromium desktop zoom is tested in truth-protocol.spec.ts.
  await page.setViewportSize({ width: 720, height: 450 });
  const narrowOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  vpMetrics['narrow_resize_720x450'] = { overflow_px: narrowOverflow };
  expect(narrowOverflow).toBeLessThanOrEqual(1);

  // FR & NL zero-overflow + axe serious/critical check
  await page.setViewportSize({ width: 1440, height: 900 });
  const axeSummary: Record<string, number> = {};
  for (const lang of ['FR', 'NL'] as const) {
    await page.getByRole('button', { name: lang, exact: true }).click();
    const res = await new AxeBuilder({ page }).analyze();
    const severe = res.violations.filter(
      (v) => v.impact === 'serious' || v.impact === 'critical',
    );
    axeSummary[lang] = severe.length;
    expect(severe).toEqual([]);
  }
  await page.getByRole('button', { name: 'EN', exact: true }).click();
  metrics.workbench_120 = {
    viewports_by_locale: vpMetrics,
    source_fixture: {
      name: pdf.name,
      sha256: pdf.sha256,
      bytes: pdf.bytes,
      reference_id: 'ref-002',
    },
  };

  // Forced-colors and reduced-motion emulation checks
  await page.emulateMedia({
    forcedColors: 'active',
    reducedMotion: 'reduce',
  });
  const fcOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  expect(fcOverflow).toBeLessThanOrEqual(1);
  metrics.accessibility = {
    axe_serious_or_critical: axeSummary,
    forced_colors_overflow_px: fcOverflow,
  };
  await page.emulateMedia({
    forcedColors: 'none',
    reducedMotion: 'no-preference',
  });

  // 4. Export pinning (2 vs 52 sources on desktop & mobile)
  const measureExport = async (
    count: number,
    width: number,
    height: number,
  ) => {
    await page.setViewportSize({ width, height });
    await page.route('**/dossier/releases', (r) =>
      r.fulfill({
        json: {
          schema: 'caseproof-reviewed-release-list-v1',
          case_id: caseId,
          brief_id: briefId,
          releases: [makeRelease(count)],
        },
      }),
    );
    await page.goto(
      `/workspace/matters/${caseId}/exports?brief=${briefId}&snapshot=${snapshot}`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    await page.getByRole('button', { name: /Select release/ }).click();
    const btn = page.getByRole('button', {
      name: /Verify SHA-256 and download DOCX/,
    });
    await expect(btn).toBeVisible();
    const box = await btn.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.y).toBeGreaterThanOrEqual(0);
    expect(box!.y + box!.height).toBeLessThanOrEqual(height);
    return Math.round(box!.y);
  };

  const y2D = await measureExport(2, 1440, 900);
  const y52D = await measureExport(52, 1440, 900);
  const y2M = await measureExport(2, 390, 844);
  const y52M = await measureExport(52, 390, 844);
  metrics.export_pinning = {
    desktop_y_2: y2D,
    desktop_y_52: y52D,
    desktop_delta_px: Math.abs(y52D - y2D),
    mobile_y_2: y2M,
    mobile_y_52: y52M,
    mobile_delta_px: Math.abs(y52M - y2M),
  };
  expect(Math.abs(y52D - y2D)).toBeLessThanOrEqual(8);
  expect(Math.abs(y52M - y2M)).toBeLessThanOrEqual(8);

  await mkdir('test-results', { recursive: true });
  await writeFile(
    'test-results/v02-ux-metrics.json',
    JSON.stringify(metrics, null, 2) + '\n',
    'utf8',
  );
});
