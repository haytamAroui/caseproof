import { test, expect } from '@playwright/test';
const caseId = '11111111-1111-4111-8111-111111111111',
  brief = '22222222-2222-4222-8222-222222222222',
  snapshot = 'a'.repeat(64),
  ref = 'vl-' + 'b'.repeat(64);
const pin = {
  schema: 'caseproof-frozen-regional-identity-v1',
  collection: 'be.vlaamse-codex.bestuursdecreet.v1',
  issuer: 'be.vlaams-parlement',
  jurisdictions: ['be.vlaamse-gemeenschap', 'be.vlaams-gewest'],
  instrument_type: 'decreet',
  act: 'be:vl:decreet:2018-12-07:2018032457',
  article: 'I.2',
  language: 'nl',
  dataset_scope: 'synthetic_rehearsal',
  release_sha256: '1'.repeat(64),
  manifest_sha256: '2'.repeat(64),
  source_sha256: '3'.repeat(64),
  catalog_sha256: '4'.repeat(64),
  chain_sha256: '5'.repeat(64),
  derived_sha256: '6'.repeat(64),
};
for (const mode of ['held', 'revoked', 'mismatched', 'absent']) {
  test('regional statutory view: ' + mode, async ({ page }) => {
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    let reads = 0;
    await page.route('**/dossier?*', (r) =>
      r.fulfill({
        json: {
          schema: 'caseproof-dossier-v1',
          case_id: caseId,
          brief_id: brief,
          snapshot_hash: snapshot,
          coverage: mode === 'absent' ? {} : { reviewed_vlaamse_codex: pin },
          findings: [],
        },
      }),
    );
    await page.route('**/dossier/reviews?*', (r) =>
      r.fulfill({
        json: {
          schema: 'caseproof-review-ledger-v1',
          case_id: caseId,
          brief_id: brief,
          snapshot_hash: snapshot,
          decisions: [],
        },
      }),
    );
    await page.route('**/regional-law**', (r) => {
      reads++;
      const u = r.request().url(),
        detail = u.endsWith('/check') || u.endsWith('/passage'),
        passage = u.endsWith('/passage');
      if (mode === 'revoked' && detail)
        return r.fulfill({
          status: 409,
          json: { detail: 'source access unavailable' },
        });
      return r.fulfill({
        json: {
          schema: 'caseproof-regional-dossier-v1',
          case_id: caseId,
          brief_id: brief,
          snapshot_hash: snapshot,
          server_receipt: '8'.repeat(64),
          word_sha256: '9'.repeat(64),
          source:
            mode === 'mismatched'
              ? { ...pin, release_sha256: 'f'.repeat(64) }
              : pin,
          legal_applicability: 'not_assessed',
          rows: [
            {
              reference_id: ref,
              article: 'I.2',
              language: 'nl',
              requested_date: '2021-09-01',
              edition_id: detail ? 'reviewed-test-2021' : null,
              reason: detail ? 'dated_edition_evidence_bound' : 'not_checked',
              quote_status: detail ? 'quote_located' : 'not_compared',
              claim_support: 'not_assessed',
              ...(passage
                ? {
                    text: 'Fictieve formulering.',
                    representation: 'vlaamse_codex_consolidation',
                  }
                : {}),
            },
          ],
        },
      });
    });
    await page.goto(
      '/workspace/matters/' +
        caseId +
        '/briefs/' +
        brief +
        '?snapshot=' +
        snapshot +
        '&lang=en&view=legal',
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const panel = page.getByRole('region', { name: 'Vlaamse Codex' });
    if (mode === 'absent') {
      await expect(
        page.getByRole('heading', { name: 'Engine-verified findings' }),
      ).toBeVisible();
      await expect(panel).toHaveCount(0);
      expect(reads).toBe(0);
      return;
    }
    await expect(panel).toContainText('Test materials, not legal authority.');
    await panel
      .getByRole('button', { name: 'Inspect regional references' })
      .click();
    if (mode === 'mismatched') {
      await expect(panel.getByRole('status')).toContainText('unavailable');
      return;
    }
    await panel.getByRole('button', { name: 'Check this reference' }).click();
    if (mode === 'revoked') {
      await expect(panel.getByRole('status')).toContainText('unavailable');
      await expect(panel.locator('blockquote')).toHaveCount(0);
      return;
    }
    await expect(panel).toContainText('Quotation found in the dated edition.');
    await panel
      .getByRole('button', { name: 'Read consolidated wording' })
      .click();
    await expect(panel.locator('blockquote[lang="nl"]')).toHaveText(
      'Fictieve formulering.',
    );
    expect(reads).toBe(3);
  });
}
