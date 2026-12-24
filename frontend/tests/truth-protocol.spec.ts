import {
  readFile,
  mkdir,
  mkdtemp,
  writeFile,
  realpath,
  rm,
} from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, basename, dirname } from 'node:path';
import { test, expect, chromium, type Page } from '@playwright/test';
import { createHash } from 'node:crypto';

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

const expectedFindingLabels = {
  EN: ['Literal match', 'Mismatch', 'Check impossible', 'Appraisal required'],
  FR: [
    'Correspondance constatée',
    'Écart constaté',
    'Contrôle impossible',
    'Appréciation requise',
  ],
  NL: [
    'Overeenstemming vastgesteld',
    'Afwijking vastgesteld',
    'Controle onmogelijk',
    'Beoordeling vereist',
  ],
} as const;

// These expectations are authored from the injected fixture, never from triageCategoryOf or
// selectors that already carry the desired tone. Stable reference IDs survive unrelated styling.
const expectedFindingStates = [
  { id: 'r-match', tone: 'success' },
  { id: 'r-mismatch', tone: 'error' },
  { id: 'r-impossible', tone: 'impossible' },
  { id: 'r-appraisal', tone: 'warning' },
] as const;

async function findingTruth(page: Page) {
  return Promise.all(
    expectedFindingStates.map(async ({ id }) => {
      const badge = page.locator(
        `[data-reference-id="${id}"] .finding-category-pill`,
      );
      return badge.evaluate((el) => {
        const css = getComputedStyle(el);
        return {
          tone: el.getAttribute('data-tone'),
          text: (el.textContent ?? '').trim(),
          color: css.color,
          borderStyle: css.borderTopStyle,
          icon: el.querySelector('svg')?.innerHTML ?? '',
        };
      });
    }),
  );
}

type FindingTruth = Awaited<ReturnType<typeof findingTruth>>;

function requireFindingTruth(
  rows: FindingTruth,
  lang: keyof typeof expectedFindingLabels,
) {
  if (rows.length !== 4)
    throw Error('T2/T4/T5: all four fixture states required');
  rows.forEach((row, i) => {
    if (
      row.tone !== expectedFindingStates[i]!.tone ||
      row.text !== expectedFindingLabels[lang][i] ||
      !row.icon ||
      (i !== 0 &&
        (row.color === rows[0]!.color || row.icon === rows[0]!.icon)) ||
      (i === 2 && row.borderStyle !== 'dashed')
    ) {
      throw Error(`T2/T4/T5: wrong state for ${expectedFindingStates[i]!.id}`);
    }
  });
  if (new Set(rows.map((r) => r.icon)).size !== 4)
    throw Error('T5: state icons must differ');
}

async function evidenceFilters(page: Page) {
  return page
    .locator('.source-viewer canvas')
    .first()
    .evaluate((el) => {
      const filters = [];
      for (let node: Element | null = el; node; node = node.parentElement) {
        filters.push(getComputedStyle(node).filter);
      }
      const canvas = el as HTMLCanvasElement;
      const data =
        canvas.width > 0 && canvas.height > 0
          ? canvas
              .getContext('2d')
              ?.getImageData(0, 0, canvas.width, canvas.height).data
          : null;
      let nonwhite = 0;
      for (let i = 0; data && i < data.length; i += 4) {
        if (
          data[i + 3]! > 0 &&
          (data[i]! < 245 || data[i + 1]! < 245 || data[i + 2]! < 245)
        )
          nonwhite++;
      }
      return {
        filters,
        nonwhite,
        width: canvas.width,
        height: canvas.height,
        pixels: canvas.toDataURL(),
      };
    });
}

function requireOriginalVisual(
  result: Awaited<ReturnType<typeof evidenceFilters>>,
  originalPixels: string,
) {
  if (
    result.filters.some((f) => f !== 'none') ||
    result.width < 1 ||
    result.height < 1 ||
    result.nonwhite < 10 ||
    result.pixels !== originalPixels
  )
    throw Error('T9: original evidence pixels or ancestor display modified');
}

function requireNoGlobalVerdict(text: string) {
  if (/\d+\s*%|all verified|tout vérifié|alles geverifieerd/i.test(text))
    throw Error('T3: unsupported global verdict');
}

function requireNoClaimOfCertification(text: string) {
  // A disclaimer is necessary; don't reject the actual truthful "not ... qualified signature".
  const folded = text.replaceAll('’', "'").toLowerCase();
  const affirmative = folded
    .replace(
      "not a qualified electronic signature, lawyer approval or constat d'huissier.",
      '',
    )
    .replace(
      "neither is a qualified electronic signature or constat d'huissier.",
      '',
    )
    .replace(
      /not (?:a |an )?(?:qualified electronic signature|certified(?: document)?|constat d'huissier)/g,
      '',
    )
    .replace(
      /(?:ne constitue pas|n'est pas) (?:une? )?(?:signature électronique qualifiée|constat d'huissier)/g,
      '',
    )
    .replace(
      /geen (?:gekwalificeerde elektronische handtekening|gerechtsdeurwaardersvaststelling)/g,
      '',
    );
  if (
    /\b(certified|certifié|100%\s*verified|qualified electronic signature|signature électronique qualifiée|constat d'huissier)\b/.test(
      affirmative,
    )
  )
    throw Error('T10: unauthorized certification claim');
}

function releaseFixture() {
  const sha = createHash('sha256').update('synthetic file').digest('hex');
  const releaseId = '33333333-3333-4333-8333-333333333333';
  const sources = [
    { role: 'draft', version_id: briefId, sha256: '1'.repeat(64) },
    {
      role: 'inventory',
      version_id: '44444444-4444-4444-8444-444444444444',
      sha256: '2'.repeat(64),
    },
    {
      role: 'exhibit',
      version_id: '55555555-5555-4555-8555-555555555555',
      sha256: '3'.repeat(64),
    },
  ];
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
      review_count: 1,
      finding_count: 4,
      review_completeness: {
        policy_version: 'caseproof-release-completeness-v1',
        total_findings: 4,
        required_reviews: 4,
        reviewed_findings: 1,
        unreviewed_findings: 3,
        unreviewed_reference_ids: ['r-mismatch', 'r-impossible', 'r-appraisal'],
        review_complete: false,
        can_release_complete: false,
        can_release_partial: true,
        text_coverage_complete: true,
        reference_recall_measured: false,
        reason_codes: ['REFERENCE_RECALL_UNMEASURED'],
        release_type: 'partial_review',
        partial_acknowledged: true,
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
      limitations: ['Synthetic partial scope; legal argument not assessed.'],
      manifest_sha256: 'e'.repeat(64),
      server_receipt: 'f'.repeat(64),
      artifacts: {
        json: { sha256: sha, byte_length: 14, media_type: 'application/json' },
        markdown: {
          sha256: sha,
          byte_length: 14,
          media_type: 'text/markdown; charset=utf-8',
        },
        docx: {
          sha256: sha,
          byte_length: 14,
          media_type:
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        },
      },
    },
  };
}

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
    draft_sha256: '1'.repeat(64),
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
        end: Array.from('Contrat signé le 12 mars.').length,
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

async function installTruthFixtures(page: Page) {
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
  await page.route('**/viewer/regions', (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-raster-overlays-v1',
        snapshot_hash: snapshot,
        original_sha256: pdfSource.sha256,
        source_version_id: 'source',
        regions: [],
        unassessed_region_count: 0,
        interpretation: 'navigation_only_never_a_verdict',
      },
    }),
  );
  await page.route('**/original', (r) =>
    r.fulfill({
      contentType: 'application/pdf',
      body: originalPdf,
      headers: {
        'X-CaseProof-Snapshot': snapshot,
        'X-CaseProof-Original-SHA256': pdfSource.sha256,
      },
    }),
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
}

test.beforeEach(async ({ page }) => installTruthFixtures(page));

test('Truth Rules T2–T11 (AI-off): dimensions, no global score, EN/FR/NL labels, greyscale signifiers, T6 scope, T7 actor+timestamp, T8 UNVERIFIED, T9 canvas filter, T10 forbidden words, WCAG 1.4.11 borders', async ({
  page,
}, testInfo) => {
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
  await expect(page.locator('.viewer-status-bar')).toContainText(
    'Source page rendered.',
  );
  await expect
    .poll(async () => (await evidenceFilters(page)).nonwhite)
    .toBeGreaterThan(10);
  await expect(page.locator('.report-overview-bar')).toBeVisible();
  await page.getByRole('button', { name: 'Show all', exact: true }).click();
  await expect(page.locator('[data-reference-id="r-match"]')).toBeVisible();

  // T11: AI-off renders zero [data-origin="ai"] elements, hides AI review tab,
  // and never dispatches POST /deep-review/luna-queue.
  const requireEngineOnly = (ai: number, tabs: number, calls: number) => {
    if (ai || tabs || calls)
      throw Error('T11: engine-only exposes or dispatches AI');
  };
  requireEngineOnly(
    await page.locator('[data-origin="ai"]').count(),
    await page.getByRole('tab', { name: /AI review/i }).count(),
    lunaQueuePosts,
  );
  expect(() => requireEngineOnly(1, 0, 0)).toThrow('T11');

  // T3 + independent positive controls: the real summary has four counts,
  // not a global score. Mutated test output must be rejected.
  const overviewText =
    (await page.locator('.report-overview-bar').textContent()) ?? '';
  requireNoGlobalVerdict(overviewText);
  expect(() => requireNoGlobalVerdict(overviewText + ' 100% verified')).toThrow(
    'T3',
  );
  await expect(page.locator('.legal-kpi')).toHaveCount(4);

  // T2/T4/T5: assertions identify expected rows by their input identity.
  const initial = await findingTruth(page);
  requireFindingTruth(initial, 'EN');
  expect(() =>
    requireFindingTruth(
      initial.map((r, i) => (i === 2 ? { ...r, tone: 'success' } : r)),
      'EN',
    ),
  ).toThrow('T2/T4/T5');
  expect(() =>
    requireFindingTruth(
      initial.map((r, i) => (i === 2 ? { ...r, text: 'unmapped' } : r)),
      'EN',
    ),
  ).toThrow('T2/T4/T5');
  expect(() =>
    requireFindingTruth(
      initial.map((r, i) => (i === 2 ? { ...r, icon: initial[0]!.icon } : r)),
      'EN',
    ),
  ).toThrow('T2/T4/T5');

  // T6: visible narrow scope on the exact-match finding, not merely a generic banner.
  const scopeText = page.locator('.finding-scope-note');
  await expect(scopeText).toBeVisible();
  const requireNarrowScope = (s: string) => {
    if (
      !/page representation/i.test(s) ||
      !/legal reasoning/i.test(s) ||
      !/not assessed/i.test(s)
    )
      throw Error('T6: literal check scope omitted');
  };
  requireNarrowScope((await scopeText.textContent()) ?? '');
  expect(() => requireNarrowScope('Everything verified.')).toThrow('T6');

  // T5: actual grayscale screenshot of the populated screen (screenshot-only styling,
  // never install grayscale on the real reviewer document).
  const grayscale = await page.screenshot({
    path: testInfo.outputPath('truth-grayscale.png'),
    style: 'html { filter: grayscale(1); }',
  });
  await testInfo.attach('truth-grayscale', {
    body: grayscale,
    contentType: 'image/png',
  });

  // T7: Saved human decision displays actor and Brussels timestamp.
  await expect(page.locator('.review-panel')).toContainText('reviewer-be-01');
  const reviewHistory =
    (await page.locator('.review-panel').textContent()) ?? '';
  const requireHumanAttribution = (s: string) => {
    if (
      !s.includes('reviewer-be-01') ||
      !s.includes('2026-12-24T10:15:00+01:00')
    )
      throw Error('T7: missing human attribution');
  };
  requireHumanAttribution(reviewHistory);
  expect(() =>
    requireHumanAttribution(reviewHistory.replace('reviewer-be-01', '')),
  ).toThrow('T7');

  // T9: a canvas filter of none is not sufficient if an ancestor inverts it.
  await expect
    .poll(async () => (await evidenceFilters(page)).nonwhite)
    .toBeGreaterThan(10);
  const original = await evidenceFilters(page);
  requireOriginalVisual(original, original.pixels);
  await page.evaluate(() => {
    document.body.style.filter = 'invert(1)';
  });
  const tampered = await evidenceFilters(page);
  expect(() => requireOriginalVisual(tampered, original.pixels)).toThrow('T9');
  await page.evaluate(() => {
    document.body.style.filter = '';
  });
  requireOriginalVisual(await evidenceFilters(page), original.pixels);

  // 3:1 control boundary, compare resolved foreground/background rather than
  // a fixed RGB spelling. Browser token tests separately cover all actual surfaces.
  const contrast = await page
    .locator('.queue-search-field input')
    .evaluate((el) => {
      const css = getComputedStyle(el);
      const rgb = (value: string) =>
        value
          .match(/\d+(?:\.\d+)?/g)
          ?.slice(0, 3)
          .map(Number) ?? [];
      const l = (value: string) =>
        rgb(value).reduce(
          (sum, c, i) =>
            sum +
            ([0.2126, 0.7152, 0.0722][i] ?? 0) *
              (c / 255 <= 0.04045
                ? c / 255 / 12.92
                : ((c / 255 + 0.055) / 1.055) ** 2.4),
          0,
        );
      const a = l(css.borderTopColor),
        b = l(css.backgroundColor);
      return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    });
  expect(contrast).toBeGreaterThanOrEqual(3);

  // T4 (EN, FR, NL): zero raw snake_case engine codes leaked into rendered status chips.
  for (const lang of ['EN', 'FR', 'NL'] as const) {
    await page.getByRole('button', { name: lang, exact: true }).click();
    requireFindingTruth(await findingTruth(page), lang);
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
  // T8: scope to the known out-of-corpus citation, even if a buggy
  // implementation removed its unverified badge.
  const unverifiedSummary = page
    .locator('summary')
    .filter({ hasText: 'Art. 9.999 C. civ.' });
  await expect(unverifiedSummary).toHaveCount(1);
  const badge = unverifiedSummary.locator('.unverified-badge');
  await expect(badge).toBeVisible();
  const requireOutOfCorpus = (tone: string | null, text: string) => {
    if (tone !== 'unverified' || !text.trim() || text.includes('✓'))
      throw Error('T8: out-of-corpus treated as verified');
  };
  const corpusTone = await badge.getAttribute('data-tone'),
    corpusText = (await badge.textContent()) ?? '';
  requireOutOfCorpus(corpusTone, corpusText);
  expect(() => requireOutOfCorpus('success', corpusText)).toThrow('T8');
  await expect(unverifiedSummary).toContainText(/(?:edition|corpus)/i);
  await unverifiedSummary.click();
  const details = unverifiedSummary.locator('..');
  await expect(details.locator('p').first()).toBeVisible();
  expect(
    (await details.locator('p').first().textContent())?.trim().length,
  ).toBeGreaterThan(10);
  expect((await badge.textContent()) ?? '').not.toContain('✓');

  // T10: reject affirmative certification even in otherwise truthful text.
  const fullBody = (await page.locator('main').textContent()) ?? '';
  requireNoClaimOfCertification(fullBody);
  expect(() => requireNoClaimOfCertification(fullBody + ' Certified')).toThrow(
    'T10',
  );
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
        releases: [releaseFixture()],
      },
    }),
  );
  await page.route('**/dossier/releases/preview?*', (r) =>
    r.fulfill({ status: 404, json: { detail: 'none' } }),
  );
  await page.goto(
    `/workspace/matters/${caseId}/exports?brief=${briefId}&snapshot=${snapshot}`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await page.getByRole('button', { name: /Select release/i }).click();
  const selected = page.locator('.selected-release-card');
  await expect(selected).toBeVisible();
  await expect(
    selected.getByText('Partial review — incomplete', { exact: true }),
  ).toBeVisible();
  const warning = selected.locator('.export-scope-warning');
  await expect(warning).toBeVisible();
  await expect(warning).toContainText(
    'Machine checks do not establish legal support or approve filing.',
  );
  await expect(warning).toContainText('Not a qualified electronic signature');
  await warning
    .getByText('All frozen scope limitations', { exact: true })
    .click();
  await expect(
    warning.getByText('Synthetic partial scope; legal argument not assessed.', {
      exact: true,
    }),
  ).toBeVisible();
  await selected
    .locator('details.export-integrity-disclosure > summary')
    .click();
  await expect(
    selected.getByLabel('Manifest SHA-256', { exact: true }),
  ).toHaveValue('e'.repeat(64));
  const exportsBody = (await selected.innerText()) ?? '';
  requireNoClaimOfCertification(exportsBody);

  expect(
    await selected.locator('svg[data-role="seal"], svg.seal-svg').count(),
  ).toBe(0);
  expect(() =>
    requireNoClaimOfCertification(exportsBody + ' 100% verified'),
  ).toThrow('T10');
});

test('Truth Rules T1 & T12 (AI-enabled): consent discloses scope/recipient/5min/decline/revoke/not-recalled and AI output never uses success tone', async ({
  page,
}) => {
  let revokeCalled = false;
  let checked = false;
  let granted = false;
  let dispatches = 0;
  let selectedGrant = false;
  let selectedDispatches = 0;
  const claimId = 'lclaim-' + '1'.repeat(32);
  const report = {
    ...dossierWithAllDimensions(),
    sources: [
      {
        role: 'draft',
        version_id: briefId,
        sha256: '1'.repeat(64),
        filename: 'brief.docx',
      },
    ],
  };
  await page.route('**/dossier/checks', (r) => {
    checked = true;
    expect(granted).toBe(false);
    return r.fulfill({ json: report });
  });
  await page.route('**/dossier?*', (r) => r.fulfill({ json: report }));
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
          expires_at: null,
        },
      });
    }
    expect(r.request().method()).toBe('POST');
    expect(checked).toBe(true);
    expect(r.request().headers()['if-match']).toBe(`snapshot_id:${snapshot}`);
    const item = r.request().postDataJSON().queue_item_id;
    expect(item === null || item === claimId).toBe(true);
    expect(r.request().postDataJSON()).toEqual({
      terms_version: 'caseproof-requesty-eu-v1',
      destination: 'Requesty EU / Azure France Central',
      queue_item_id: item,
    });
    if (item === null) granted = true;
    else {
      expect(granted).toBe(true);
      selectedGrant = true;
    }
    return r.fulfill({
      json: {
        schema: 'caseproof-deep-review-consent-v1',
        case_id: caseId,
        brief_id: briefId,
        snapshot_hash: snapshot,
        terms_version: 'caseproof-requesty-eu-v1',
        destination: 'Requesty EU / Azure France Central',
        queue_item_id: item,
        status: 'granted',
        expires_at: new Date(Date.now() + 300000).toISOString(),
      },
    });
  });
  await page.route('**/deep-review/luna-queue', (r) => {
    if (r.request().method() === 'POST') {
      expect(checked && granted).toBe(true);
      dispatches++;
    }
    return r.fulfill({ json: lunaPayload() });
  });
  await page.route('**/deep-review/claims/*/model-advisory', (r) => {
    if (r.request().method() !== 'POST')
      return r.fulfill({ status: 404, json: { detail: 'not used' } });
    expect(selectedGrant).toBe(true);
    expect(r.request().url()).toContain(`/claims/${claimId}/`);
    selectedDispatches++;
    const draft = 'Contrat signé le 12 mars.';
    const source = 'Changement de circonstances imprévisible.';
    return r.fulfill({
      json: {
        schema: 'caseproof-selected-claim-advisory-v1',
        case_id: caseId,
        brief_id: briefId,
        snapshot_hash: snapshot,
        queue_item_id: claimId,
        reference_id: 'law-' + 'f'.repeat(64),
        source_kind: 'law',
        tier1_override_permitted: false,
        advisory: {
          schema: 'caseproof-dossier-model-advisory-response-v1',
          brief_id: briefId,
          snapshot_hash: snapshot,
          reference_id: claimId,
          state: 'advisory_only',
          advisory: {
            schema: 'caseproof-legal-model-advisory-v1',
            snapshot_hash: snapshot,
            reference_id: claimId,
            disposition: 'no_issue_suggested',
            article_text_sha256: 'b'.repeat(64),
            corpus_pack_sha256: corpusHash,
            legal_support_verified: false,
            release_authorized: false,
            draft_span: {
              start: 0,
              end: Array.from(draft).length,
              quote: draft,
            },
            source_span: {
              start: 0,
              end: Array.from(source).length,
              quote: source,
            },
          },
        },
      },
    });
  });
  await page.route(`**/v2/workspace/intake/matters/${caseId}`, (r) =>
    r.fulfill({
      json: {
        schema: 'caseproof-workspace-intake-v1',
        case_id: caseId,
        brief_id: briefId,
        bundle_signature: 'e'.repeat(64),
        readback_complete: true,
        confirmation_id: '77777777-7777-4777-8777-777777777777',
        inventory_complete: true,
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
        entries: [],
      },
    }),
  );

  // T12 on InventoryScreen: draft-wide consent disclosure (recipient, 5-min, not-recalled, equal-weight decline).
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`/workspace/matters/${caseId}/inventory`);
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(page.locator('.inventory-summary-strip')).toBeVisible();
  const invText = (await page.locator('main').textContent()) ?? '';
  const requireConsentDisclosure = (s: string) => {
    if (
      !/Requesty EU/.test(s) ||
      !/5[\s-]minute/i.test(s) ||
      !/revision/i.test(s) ||
      !/not\s+(?:be\s+)?recalled|already transmitted/i.test(s)
    )
      throw Error('T12: consent scope/recipient/expiry/non-recall missing');
  };
  requireConsentDisclosure(invText);
  expect(() =>
    requireConsentDisclosure(invText.replaceAll('Requesty EU', '')),
  ).toThrow('T12');
  await expect(
    page.getByRole('button', {
      name: 'Verify with the engine only',
      exact: true,
    }),
  ).toBeVisible();

  expect(checked).toBe(false);
  expect(granted).toBe(false);
  expect(dispatches).toBe(0);
  await page
    .getByRole('button', { name: 'Verify dossier', exact: true })
    .click();
  await expect.poll(() => checked && granted).toBe(true);

  // Open AI review tab.
  const aiTab = page.getByRole('tab', { name: /AI review/i });
  await expect(aiTab).toBeVisible();
  await aiTab.click();

  // T1: no AI-origin status carries a pass, and the actual advisory wrapper is dotted.
  const aiCards = page.locator('[data-origin="ai"]');
  await expect(aiCards.first()).toBeVisible();
  await expect(
    page.getByText('Contrat signé le 12 mars.', { exact: true }),
  ).toBeVisible();
  await expect.poll(() => dispatches).toBe(1);
  // Actual selected Decision-1 stub with a separately granted exact claim.
  expect(selectedGrant).toBe(false);
  expect(selectedDispatches).toBe(0);
  await page
    .getByRole('button', { name: 'Examine link to source', exact: true })
    .click();
  await expect(
    page.getByText('No issue suggested; not a legal verification', {
      exact: true,
    }),
  ).toBeVisible();
  expect(selectedGrant).toBe(true);
  expect(selectedDispatches).toBe(1);

  const panel = page.locator('.ai-review-panel, .ai-advisory-card');
  await expect(panel.first()).toBeVisible();
  for (const wrapper of await panel.all()) {
    if (await wrapper.isVisible())
      expect(
        await wrapper.evaluate((el) => getComputedStyle(el).borderTopStyle),
      ).toBe('dotted');
  }
  const aiCheck = await aiCards.evaluateAll((els) =>
    els.map((el) => ({
      tone: el.getAttribute('data-tone'),
      hasSuccessChild: el.querySelector('[data-tone="success"]') !== null,
      text: el.textContent ?? '',
    })),
  );
  const requireAiNonbinding = (cards: typeof aiCheck) => {
    if (
      !cards.length ||
      cards.some(
        (card) =>
          card.tone === 'success' ||
          card.hasSuccessChild ||
          card.text.includes('✓'),
      )
    )
      throw Error('T1: AI appears as verification');
  };
  requireAiNonbinding(aiCheck);
  expect(() =>
    requireAiNonbinding(
      aiCheck.map((card, i) => (i === 0 ? { ...card, tone: 'success' } : card)),
    ),
  ).toThrow('T1');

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

// Resolve and validate the uniquely-created temporary test profile before
// removing it; never inspect or delete any installed browser user profile.
async function removeZoomProfile(sandbox: string) {
  const realSandbox = await realpath(sandbox);
  const realTemp = await realpath(tmpdir());
  if (
    dirname(realSandbox) !== realTemp ||
    !basename(realSandbox).startsWith('caseproof-browser-zoom-')
  )
    throw Error('Refusing to remove unexpected path');
  await rm(realSandbox, { recursive: true, force: true });
}

test('genuine Chromium tab zoom 200% keeps original review evidence accessible in FR and NL', async ({
  browserName,
  baseURL,
}, testInfo) => {
  test.skip(
    browserName !== 'chromium',
    'Chrome tabs.setZoom extension is Chromium-specific; no browser zoom result on this platform',
  );
  test.setTimeout(90_000);
  if (!baseURL) throw Error('A synthetic local baseURL is required');
  // No existing browser profile or extension is touched. Only this test's
  // temporary Chromium profile can load this inert MV3 test helper.
  const sandbox = await mkdtemp(join(tmpdir(), 'caseproof-browser-zoom-'));
  const extension = join(sandbox, 'extension');
  const profile = join(sandbox, 'profile');
  let context:
    Awaited<ReturnType<typeof chromium.launchPersistentContext>> | undefined;
  try {
    await mkdir(extension);
    await writeFile(
      join(extension, 'manifest.json'),
      JSON.stringify({
        manifest_version: 3,
        name: 'CaseProof local browser zoom test',
        version: '1.0',
        permissions: ['tabs'],
        background: { service_worker: 'worker.js' },
      }),
    );
    await writeFile(
      join(extension, 'worker.js'),
      'chrome.runtime.onInstalled.addListener(() => {});',
    );
    context = await chromium.launchPersistentContext(profile, {
      channel: 'chromium',
      headless: true,
      baseURL,
      viewport: null,
      args: [
        '--window-size=1440,900',
        `--disable-extensions-except=${extension}`,
        `--load-extension=${extension}`,
      ],
    });
    const worker =
      context
        .serviceWorkers()
        .find((w) => w.url().startsWith('chrome-extension://')) ??
      (await context.waitForEvent('serviceworker', {
        predicate: (w) => w.url().startsWith('chrome-extension://'),
        timeout: 15000,
      }));
    const page = context.pages()[0] ?? (await context.newPage());
    await installTruthFixtures(page);
    await page.route('**/deep-review/**', (r) =>
      r.fulfill({
        status: 404,
        json: { detail: 'AI disabled in synthetic zoom test' },
      }),
    );
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${briefId}?snapshot=${snapshot}&finding=r-match`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    await expect(page.locator('.report-overview-bar')).toBeVisible();
    const geometry = () =>
      page.evaluate(() => ({
        width: innerWidth,
        height: innerHeight,
        dpr: devicePixelRatio,
        visualScale: visualViewport?.scale ?? 1,
        overflow: document.documentElement.scrollWidth - innerWidth,
      }));
    const normal = await geometry();
    expect(normal.width).toBeGreaterThanOrEqual(1280);
    // Browser extension API, not viewport resizing, CSS zoom, or CDP pinch zoom.
    // Verify both the actual reported zoom factor and the real change to layout CSS
    // viewport / devicePixelRatio. visualViewport.scale remains desktop (1).
    const setTabZoom = async (factor: number) =>
      worker.evaluate(
        async ({ url, factor }) => {
          const chromeApi = (
            globalThis as unknown as {
              chrome: {
                tabs: {
                  query: (
                    query: Record<string, never>,
                  ) => Promise<{ id?: number; url?: string }[]>;
                  setZoom: (id: number, factor: number) => Promise<void>;
                  getZoom: (id: number) => Promise<number>;
                };
              };
            }
          ).chrome;
          const tab = (await chromeApi.tabs.query({})).find(
            (t) => t.url === url,
          );
          if (tab?.id === undefined) throw new Error('test tab not found');
          await chromeApi.tabs.setZoom(tab.id, factor);
          return chromeApi.tabs.getZoom(tab.id);
        },
        { url: page.url(), factor },
      );
    expect(await setTabZoom(2)).toBe(2);
    await expect
      .poll(async () => (await geometry()).dpr / normal.dpr)
      .toBeCloseTo(2, 1);
    await expect
      .poll(async () => (await geometry()).width / normal.width)
      .toBeLessThan(0.6);
    const twice = await geometry();
    expect(twice.visualScale).toBeCloseTo(1, 1);
    const measurements: Record<string, unknown> = {
      method: 'chrome.tabs.setZoom(tab.id,2)',
      normal,
      factor: 2,
      geometry: twice,
      locales: {},
    };
    const localeMetrics: Record<string, unknown> = {};
    for (const lang of ['FR', 'NL'] as const) {
      await page.getByRole('button', { name: lang, exact: true }).click();
      await page.evaluate(() => window.scrollTo(0, 0));
      const switcher = page.locator('.mobile-pane-switcher');
      await expect(switcher).toBeInViewport();
      const pane = await switcher.boundingBox();
      expect(pane).not.toBeNull();
      expect(pane!.y + pane!.height).toBeLessThanOrEqual(
        (await geometry()).height,
      );
      await switcher.getByRole('button').nth(2).click();
      const canvas = page.locator('.source-viewer canvas').first();
      await expect(canvas).toBeInViewport({ ratio: 0.05 });
      await expect(page.locator('.viewer-status-bar')).toContainText(
        lang === 'FR' ? 'Page originale affichée.' : 'Bronpagina weergegeven.',
      );
      await expect
        .poll(async () => (await evidenceFilters(page)).nonwhite)
        .toBeGreaterThan(10);
      const rendered = await evidenceFilters(page);
      requireOriginalVisual(rendered, rendered.pixels);
      const resized = await geometry();
      expect(resized.overflow).toBeLessThanOrEqual(1);
      const box = await canvas.boundingBox();
      localeMetrics[lang] = {
        ...resized,
        pane,
        source: box,
        nonwhite_pixels: rendered.nonwhite,
      };
      await testInfo.attach(`actual-browser-zoom-200-${lang}`, {
        body: await page.screenshot(),
        contentType: 'image/png',
      });
    }
    measurements.locales = localeMetrics;
    await testInfo.attach('genuine-browser-zoom-metrics', {
      body: JSON.stringify(measurements, null, 2),
      contentType: 'application/json',
    });
    expect(await setTabZoom(1)).toBe(1);
  } finally {
    await context?.close();
    await removeZoomProfile(sandbox);
  }
});
