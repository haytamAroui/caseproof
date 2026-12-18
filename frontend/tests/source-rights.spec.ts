import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
const caseId = '11111111-1111-4111-8111-111111111111';
const ids = [3, 4, 5, 6].map(
  (n) => `${n.toString().repeat(8)}-1111-4111-8111-111111111111`,
);
const docx =
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
const sources = ['draft.docx', 'inventory.txt', 'text.pdf', 'scan.pdf'].map(
  (filename, i) => ({
    filename,
    role: i === 0 ? 'draft' : i === 1 ? 'inventory' : 'exhibit',
    document_id: ids[i],
    version_id: ids[i],
    sha256: 'a'.repeat(64),
    byte_length: 12,
    media_type: i === 0 ? docx : i === 1 ? 'text/plain' : 'application/pdf',
    page_count: i >= 2 ? 1 : null,
    processing: i === 3 ? 'partial' : 'preserved',
  }),
);
const inventory = {
  schema: 'caseproof-workspace-intake-v1',
  case_id: caseId,
  brief_id: ids[0],
  bundle_signature: 'b'.repeat(64),
  sources,
  entries: [{ label: 'stuk', number: '1', source_version_id: null, pages: [] }],
  confirmation_id: null,
  inventory_complete: false,
  readback_complete: true,
};
function rights(ready: boolean) {
  return {
    schema: 'caseproof-workspace-source-rights-v1',
    case_id: caseId,
    rights_ready: ready,
    missing_count: ready ? 0 : sources.length,
    recorded_count: ready ? sources.length : 0,
  };
}
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-rights' };
  });
  await page.route('**/v2/**', (route) =>
    route.fulfill({ status: 404, json: {} }),
  );
  await page.route(`**/intake/matters/${caseId}`, (route) =>
    route.fulfill({ json: inventory }),
  );
});
async function open(page: import('@playwright/test').Page) {
  await page.goto(`/workspace/matters/${caseId}/inventory`);
  await page.getByRole('button', { name: 'Connect session' }).click();
}
test('records the authorization reference through the mocked signed transport and re-reads the counts', async ({
  page,
}) => {
  let recorded = false,
    reads = 0;
  let posted: { request_id: string; authorization_reference: string } | null =
    null;
  await page.route(`**/intake/matters/${caseId}/rights`, async (route) => {
    const request = route.request();
    if (request.method() === 'POST') {
      posted = request.postDataJSON();
      recorded = true;
      await route.fulfill({ json: rights(true) });
      return;
    }
    reads += 1;
    await route.fulfill({ json: rights(recorded) });
  });
  await open(page);
  const panel = page.locator('section', {
    has: page.getByRole('heading', {
      name: 'Source processing authorization',
    }),
  });
  await expect(
    panel.getByText(/4 preserved sources have no recorded authorization/),
  ).toBeVisible();
  const record = panel.getByRole('button', {
    name: 'Record source processing authorization',
  });
  await expect(record).toBeDisabled();
  await panel
    .getByLabel('Firm authorization reference')
    .fill('Décision du 12 mars 2026, dossier FR-01');
  await expect(record).toBeEnabled();
  await record.click();
  await expect(
    panel.getByText(
      'Authorization recorded for every preserved source of this matter.',
    ),
  ).toBeVisible();
  expect(posted!.authorization_reference).toBe(
    'Décision du 12 mars 2026, dossier FR-01',
  );
  expect(posted!.request_id).toMatch(
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/,
  );
  await expect(panel.getByLabel('Firm authorization reference')).toHaveValue(
    '',
  );
  expect(reads).toBeGreaterThan(1);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.screenshot({
    path: '/downloads/source-rights-recorded.png',
    fullPage: true,
  });
});
test('a refused record leaves the sources unrecorded and says so without claiming success', async ({
  page,
}) => {
  let reads = 0;
  await page.route(`**/intake/matters/${caseId}/rights`, async (route) => {
    if (route.request().method() === 'POST') {
      await route.fulfill({
        status: 409,
        json: { schema: 'caseproof-error-v1', detail: 'rights not recorded' },
      });
      return;
    }
    reads += 1;
    await route.fulfill({ json: rights(false) });
  });
  await open(page);
  const panel = page.locator('section', {
    has: page.getByRole('heading', {
      name: 'Source processing authorization',
    }),
  });
  await panel
    .getByLabel('Firm authorization reference')
    .fill('Référence non autorisée');
  await panel
    .getByRole('button', { name: 'Record source processing authorization' })
    .click();
  await expect(
    panel.getByText(/The authorization was not recorded/),
  ).toBeVisible();
  await expect(
    panel.getByText(/4 preserved sources have no recorded authorization/),
  ).toBeVisible();
  await expect(
    panel.getByText(/Authorization recorded for every preserved source/),
  ).toHaveCount(0);
  expect(reads).toBe(1);
  await page.screenshot({
    path: '/downloads/source-rights-refused.png',
    fullPage: true,
  });
});
