import { expect, test } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const brief = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const euRoute = `/v2/matters/${caseId}/briefs/${brief}/dossier/snapshots/${snapshot}/eu-legal-check`;

for (const fixture of [
  {
    lang: 'fr',
    status: 200,
    tampered: false,
    output: 'Publication officielle',
  },
  { lang: 'nl', status: 200, tampered: false, output: 'Officiële publicatie' },
  {
    lang: 'fr',
    status: 404,
    tampered: false,
    output: 'Aucune source UE approuvée',
  },
  {
    lang: 'fr',
    status: 409,
    tampered: false,
    output: 'La vérification est indisponible',
  },
  {
    lang: 'nl',
    status: 200,
    tampered: true,
    output: 'De controle is niet beschikbaar',
  },
]) {
  test(`reviewed EU dossier: ${fixture.lang}, ${fixture.status}, tamper=${fixture.tampered}`, async ({
    page,
  }) => {
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/deep-review/**', (route) =>
      route.fulfill({ status: 404, json: {} }),
    );
    let requests = 0;
    await page.route('**/dossier?*', (route) =>
      route.fulfill({
        json: {
          schema: 'caseproof-dossier-v1',
          case_id: caseId,
          brief_id: brief,
          snapshot_hash: snapshot,
          coverage: { legal_findings_for_review: 0 },
          findings: [],
        },
      }),
    );
    await page.route('**/dossier/reviews?*', (route) =>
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
    await page.route('**/eu-legal-check', (route) => {
      requests++;
      expect(route.request().method()).toBe('GET');
      expect(new URL(route.request().url()).pathname).toBe(euRoute);
      expect(route.request().headers().authorization).toBe(
        'Bearer synthetic-owner',
      );
      return route.fulfill({
        status: fixture.status,
        json: {
          schema: 'caseproof-reviewed-eu-dossier-v1',
          source_selection_basis: 'approved_at_inspection_not_frozen_history',
          inspected_at: '2026-12-23T09:00:00+00:00',
          case_id: caseId,
          brief_id: brief,
          snapshot_hash: fixture.tampered ? 'f'.repeat(64) : snapshot,
          server_receipt: 'b'.repeat(64),
          rows: [
            {
              reference_id: 'eu-' + 'c'.repeat(64),
              locator: 'article:5:paragraph:1',
              edition_celex: '32016R0679',
              status: 'PASS',
              source_basis: 'reviewed_publication',
            },
          ],
        },
      });
    });
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=${fixture.lang}&view=legal`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const region = page.getByRole('region', {
      name: /Références UE|EU-verwijzingen/,
    });
    await expect(region).toBeVisible();
    expect(requests).toBe(0);
    await region.getByRole('button').click();
    await expect(region).toContainText(fixture.output);
    if (fixture.status === 200 && !fixture.tampered) {
      await expect(region.getByRole('listitem')).toContainText('32016R0679');
    } else {
      await expect(region.getByRole('listitem')).toHaveCount(0);
    }
    expect(requests).toBe(1);
  });
}
