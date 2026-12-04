import { expect, test } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const brief = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const hash = 'b'.repeat(64);
const bare = 'De opzegging heeft uitwerking.';
const cited = 'Volgens Stuk 3 is de brief verstuurd.';
const scope = { case_id: caseId, brief_id: brief, snapshot_hash: snapshot };
const report = {
  schema: 'caseproof-dossier-v1',
  ...scope,
  coverage: {},
  findings: [],
  sources: [
    {
      role: 'draft',
      version_id: brief,
      sha256: hash,
      byte_length: 300,
      media_type:
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    },
  ],
};

for (const scenario of [
  'partial',
  'nearby',
  'priority',
  'invalid cue',
  'invalid nearby',
  'wrong draft hash',
  'stale snapshot',
] as const) {
  test(`pleading coverage is explicit and fails closed: ${scenario}`, async ({
    page,
  }) => {
    let calls = 0;
    const hasNearby = scenario === 'nearby' || scenario === 'invalid nearby';
    const ordinary = 'De map wordt overgemaakt.';
    const texts =
      scenario === 'priority' ? [ordinary, bare, cited] : [bare, cited];
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (route) =>
      route.fulfill({ json: report }),
    );
    await page.route('**/claim-candidates?*', (route) => {
      calls += 1;
      expect(route.request().method()).toBe('GET');
      expect(
        new URL(route.request().url()).searchParams.get('snapshot_hash'),
      ).toBe(snapshot);
      if (scenario === 'stale snapshot')
        return route.fulfill({
          status: 409,
          json: { detail: 'draft superseded' },
        });
      return route.fulfill({
        json: {
          ...scope,
          schema: 'caseproof-claim-candidates-v2',
          original_sha256:
            scenario === 'wrong draft hash' ? 'f'.repeat(64) : hash,
          segmentation_version: 'nl-fr-conservative-segments-v3',
          coverage: {
            scope: 'supported_docx_text_regions_only',
            status: 'partial',
            text_coverage_complete: false,
            omitted_candidate_segments: 1,
            unscanned_parts: ['word/customStory.xml'],
            claim_semantics_assessed: false,
            factual_claim_recall_measured: false,
            claim_review_coverage_measured: false,
            candidate_count: texts.length,
          },
          candidates: texts.map((text, i) => ({
            review_cues:
              i === 0 && scenario === 'invalid cue'
                ? ['verified']
                : text === bare && scenario === 'priority'
                  ? ['legal_effect']
                  : [],
            claim_id: 'claim-' + String(i).repeat(24),
            text,
            start: texts
              .slice(0, i)
              .reduce((sum, passage) => sum + passage.length + 1, 0),
            end:
              texts
                .slice(0, i)
                .reduce((sum, passage) => sum + passage.length + 1, 0) +
              text.length,
            region: 'word/document.xml',
            region_sha256:
              i === 1 && scenario === 'invalid nearby'
                ? 'd'.repeat(64)
                : 'c'.repeat(64),
            nearby_reference_ids:
              i === 0 && hasNearby ? ['claim-' + '1'.repeat(24)] : [],
            reference_hint: text === cited ? 'detected' : 'not_detected',
            claim_classification: 'not_assessed',
            semantic_support: 'not_assessed',
            source_link_status: 'not_searched',
          })),
        },
      });
    });
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const coverage = page.getByRole('region', { name: 'Pleading coverage' });
    const run = coverage.getByRole('button', {
      name: 'Find passages to review',
    });
    await expect(run).toBeVisible();
    expect(calls).toBe(0);
    await run.click();
    if (
      scenario === 'partial' ||
      scenario === 'nearby' ||
      scenario === 'priority'
    ) {
      await expect(coverage.getByText(bare)).toBeVisible();
      await expect(
        coverage.getByText('Scan incomplete.', { exact: false }),
      ).toBeVisible();
      await expect(
        coverage.getByText('Passages not returned: 1'),
      ).toBeVisible();
      if (scenario === 'priority') {
        await expect(
          coverage.getByText('Possible legal conclusion'),
        ).toBeVisible();
        await expect(
          coverage.getByText('These cues are based on wording', {
            exact: false,
          }),
        ).toBeVisible();
        await expect(coverage.locator('ol > li').nth(0)).toContainText(bare);
        await expect(coverage.locator('ol > li').nth(1)).toContainText(
          ordinary,
        );
      }
      if (scenario === 'nearby') {
        await expect(coverage.getByText(cited)).not.toBeVisible();
        await coverage
          .getByText('Nearby reference context', { exact: false })
          .click();
        await expect(coverage.getByText(cited)).toBeVisible();
        await expect(coverage.getByText('Following passage')).toBeVisible();
        await expect(
          coverage.getByText('CaseProof has not established', { exact: false }),
        ).toBeVisible();
      } else {
        await expect(coverage.getByText(cited)).toHaveCount(0);
      }
    } else {
      await expect(
        coverage.getByText('This draft could not be scanned.', {
          exact: false,
        }),
      ).toBeVisible();
      await expect(coverage.getByText(bare)).toHaveCount(0);
    }
    expect(calls).toBe(1);
  });
}
