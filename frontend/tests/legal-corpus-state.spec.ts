import { test, expect } from '@playwright/test';
const caseId = '11111111-1111-4111-8111-111111111111',
  brief = '33333333-3333-4333-8333-333333333333',
  snap = 'a'.repeat(64),
  pack = 'b'.repeat(64);
const coverage = {
  detected: 0,
  by_status: { PASS: 0, FAIL: 0, UNVERIFIED: 0, UNDETERMINED: 0 },
  analysed: "explicit 'article N' mentions naming a code or act only",
  not_analysed: ['case law and court decisions'],
};
function references(corpus: 'configured' | 'not_configured') {
  return {
    schema: 'caseproof-legal-references-v1',
    brief_version_id: brief,
    snapshot_hash: snap,
    note: 'Article presence and quotation integrity only; no applicability or support claim.',
    corpus,
    corpus_pack_sha256: corpus === 'configured' ? pack : null,
    corpus_articles: corpus === 'configured' ? 2 : 0,
    corpus_failures: [],
    references: [],
    coverage,
    suitability: [],
  };
}
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-legal' };
  });
  await page.route('**/v2/**', (route) => route.fulfill({ json: {} }));
  await page.route('**/reservation-cues**', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-reservation-cues-v1',
        advisory: true,
        brief_version_id: brief,
        rules: '',
        note: 'Advisory only.',
        snapshot_hash: snap,
        rows: [],
      },
    }),
  );
});
async function open(page: import('@playwright/test').Page) {
  await page.goto(`/workspace/matters/${caseId}/briefs/${brief}/legal`);
  // The bundle may not have attached its handlers yet: retry until the session opens.
  await expect(async () => {
    await page.getByRole('button', { name: 'Connect session' }).click();
    await expect(page.getByRole('button', { name: 'End session' })).toBeVisible(
      { timeout: 2000 },
    );
  }).toPass({ timeout: 15000 });
}
test('a matter without a chosen corpus says so and claims no article verdict', async ({
  page,
}) => {
  await page.route(`**/legal-references`, (route) =>
    route.fulfill({ json: references('not_configured') }),
  );
  await open(page);
  const main = page.getByRole('main');
  await expect(
    main.getByText(
      'No corpus is chosen for this matter. No article can be found, so nothing is marked as found.',
    ),
  ).toBeVisible();
  await expect(main.getByText(/Chosen corpus/)).toHaveCount(0);
  await expect(main.getByText(/pack/)).toHaveCount(0);
  // The KPI strip must report zero detected articles, never a found one.
  await expect(
    main.getByRole('group', { name: 'Filter by status' }),
  ).toContainText('0');
  await expect(main.getByText(/Article 8\.5/)).toHaveCount(0);
  await page.screenshot({
    path: '/downloads/legal-no-corpus.png',
    fullPage: true,
  });
});
test('a matter with a pinned pack shows its identity and the no-applicability disclaimer', async ({
  page,
}) => {
  await page.route(`**/legal-references`, (route) =>
    route.fulfill({ json: references('configured') }),
  );
  await open(page);
  const main = page.getByRole('main');
  await expect(main.getByText(/Chosen corpus/)).toBeVisible();
  await expect(main.getByText(pack)).toBeVisible();
  await expect(
    main.getByText('No applicability or currency claim is made about it.'),
  ).toBeVisible();
  await expect(main.getByText(/No corpus is chosen/)).toHaveCount(0);
  await page.screenshot({
    path: '/downloads/legal-corpus-configured.png',
    fullPage: true,
  });
});
