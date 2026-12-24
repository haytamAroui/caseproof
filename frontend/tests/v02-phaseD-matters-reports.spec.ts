import { test, expect } from '@playwright/test';

const CASE_A = '11111111-1111-4111-8111-111111111111';
const CASE_B = '22222222-2222-4111-8111-222222222222';
const BRIEF = '33333333-3333-4111-8111-333333333333';

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.caseproofSession = {
      getBearer: async () => 'synthetic-phase-d-fixture',
    };
  });
});

test('named matters show titles with legacy fallback and filter by title or ID', async ({
  page,
}) => {
  await page.route('**/v2/workspace/matters', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-workspace-matters-v1',
        matters: [
          {
            case_id: CASE_A,
            case_revision: 3,
            state: 'candidate',
            title: 'Dupont c. SA Exemple — Bail commercial',
            created_at: '2026-12-24T09:15:00Z',
          },
          {
            case_id: CASE_B,
            case_revision: 1,
            state: 'candidate',
            title: null,
            created_at: '2026-12-20T08:00:00Z',
          },
        ],
      },
    }),
  );

  await page.goto('/workspace/');
  await page.getByRole('button', { name: 'Connect session' }).click();

  await expect(
    page.getByText('Dupont c. SA Exemple — Bail commercial'),
  ).toBeVisible();
  await expect(page.getByText('Untitled matter')).toBeVisible();
  await expect(page.locator('.matter-cell-meta code').first()).toHaveText(
    CASE_A.slice(0, 8),
  );

  const search = page.locator('.matter-search-field input');
  await search.fill('Dupont');
  await expect(page.locator('.matter-list li')).toHaveCount(1);
  await expect(
    page.getByText('Dupont c. SA Exemple — Bail commercial'),
  ).toBeVisible();

  await search.fill(CASE_B.slice(0, 8));
  await expect(page.locator('.matter-list li')).toHaveCount(1);
  await expect(page.getByText('Untitled matter')).toBeVisible();

  // Switch locale to FR and verify fallback copy translates cleanly.
  await search.fill('');
  await page.getByRole('button', { name: 'FR', exact: true }).click();
  await expect(page.getByText('Dossier sans titre')).toBeVisible();

  // Switch locale to NL and verify fallback copy translates cleanly.
  await page.getByRole('button', { name: 'NL', exact: true }).click();
  await expect(page.getByText('Dossier zonder titel')).toBeVisible();
});

test('reports page orders newest first with composite keyset cursor and no stale disclaimer', async ({
  page,
}) => {
  await page.route('**/v2/workspace/matters', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-workspace-matters-v1',
        matters: [
          {
            case_id: CASE_A,
            case_revision: 1,
            state: 'candidate',
            title: 'Chronological Matter',
            created_at: '2026-12-24T12:00:00Z',
          },
        ],
      },
    }),
  );

  // 25 reports descending by created_at (newest=index 0, oldest=index 24).
  const allReports = Array.from({ length: 25 }, (_, i) => ({
    brief_id: BRIEF,
    snapshot_hash: String(i).padStart(64, '0'),
    created_at: `2026-12-24T12:00:${String(59 - i).padStart(2, '0')}.000000Z`,
  }));
  const firstCursor = `${allReports[19]!.created_at}_${allReports[19]!.snapshot_hash}`;

  await page.route('**/v2/workspace/matters/*/reports*', (route) => {
    const url = new URL(route.request().url());
    const after = url.searchParams.get('after');
    if (after === null) {
      return route.fulfill({
        json: {
          schema: 'caseproof-workspace-reports-v1',
          case_id: CASE_A,
          reports: allReports.slice(0, 20),
          next_cursor: firstCursor,
        },
      });
    }
    expect(after).toBe(firstCursor);
    return route.fulfill({
      json: {
        schema: 'caseproof-workspace-reports-v1',
        case_id: CASE_A,
        reports: allReports.slice(20, 25),
        next_cursor: null,
      },
    });
  });

  await page.goto(`/workspace/matters/${CASE_A}`);
  await page.getByRole('button', { name: 'Connect session' }).click();

  await expect(page.getByText('ordered newest first')).toBeVisible();
  await expect(page.getByText('not by date')).toHaveCount(0);
  await expect(page.locator('.report-table-item')).toHaveCount(20);
  await expect(
    page.locator('.report-table-item .hash-chip').first(),
  ).toHaveText(allReports[0]!.snapshot_hash);

  await page.getByRole('button', { name: 'Next reports' }).click();
  await expect(page.locator('.report-table-item')).toHaveCount(5);
  await expect(
    page.locator('.report-table-item .hash-chip').first(),
  ).toHaveText(allReports[20]!.snapshot_hash);
});

test('reports page fails closed on out-of-order response', async ({ page }) => {
  await page.route('**/v2/workspace/matters/*/reports*', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-workspace-reports-v1',
        case_id: CASE_A,
        reports: [
          {
            brief_id: BRIEF,
            snapshot_hash: 'a'.repeat(64),
            created_at: '2026-12-24T11:00:00.000000Z',
          },
          {
            brief_id: BRIEF,
            snapshot_hash: 'b'.repeat(64),
            created_at: '2026-12-24T12:00:00.000000Z',
          },
        ],
        next_cursor: null,
      },
    }),
  );

  await page.goto(`/workspace/matters/${CASE_A}`);
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(page.getByRole('alert')).toContainText(
    'Reports are unavailable',
  );
  await expect(page.locator('.report-table-item')).toHaveCount(0);
});

test('old hash-order bookmark goes to chronological first page without replaying its cursor', async ({
  page,
}) => {
  const dispatched: (string | null)[] = [];
  await page.route('**/v2/workspace/matters/*/reports*', (route) => {
    dispatched.push(new URL(route.request().url()).searchParams.get('after'));
    return route.fulfill({
      json: {
        schema: 'caseproof-workspace-reports-v1',
        case_id: CASE_A,
        next_cursor: null,
        reports: [
          {
            brief_id: BRIEF,
            snapshot_hash: 'b'.repeat(64),
            created_at: '2026-12-24T12:00:00.000000Z',
          },
        ],
      },
    });
  });
  await page.goto(`/workspace/matters/${CASE_A}?after=${'a'.repeat(64)}`);
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(
    page.getByText('This saved page used the former order.'),
  ).toBeVisible();
  await expect(page.locator('.report-table-item .hash-chip')).toHaveText(
    'b'.repeat(64),
  );
  expect(dispatched).toEqual([null]);
});
