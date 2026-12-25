import { expect, test } from '@playwright/test';

// Browser-only synthetic transport fixtures; no real corpus, external lookup,
// AI dispatch, or signed server acceptance is asserted by these tests.
const matter = '11111111-1111-4111-8111-111111111111';
const brief = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const pin = 'cbfb9da3336b0360cd663b8aadecefabd950ef4e';
const scope = { case_id: matter, brief_id: brief, snapshot_hash: snapshot };

for (const language of ['fr', 'nl'] as const) {
  for (const enabled of [false, true]) {
    test(`${language}: separate discovery remains unverified (enabled=${enabled})`, async ({
      page,
    }) => {
      const modern = {
        region: 'word/document.xml',
        start: 5,
        end: 27,
        article: '8.5',
        language,
      };
      const old = {
        region: 'word/document.xml',
        start: 40,
        end: 74,
        article: '1382',
        language,
      };
      const report = {
        schema: 'caseproof-dossier-v1',
        ...scope,
        coverage: {},
        findings: [],
        legal_check: {
          status: 'not_configured',
          corpus_pack_sha256: null,
          omitted_rows: 0,
          scanned_regions: [],
          skipped_regions: [],
          claim_support: 'not_assessed',
          rows: [],
          unassessed_article_inventory: {
            basis: 'draft_syntax_only',
            source_check: 'not_performed',
            locations: [modern],
            omitted_locations: 0,
            scanned_regions: ['word/document.xml'],
            skipped_regions: [],
          },
        },
      };
      let lookups = 0;
      let forbiddenWrites = 0;
      await page.addInitScript(() => {
        window.caseproofSession = { getBearer: async () => 'synthetic-only' };
      });
      await page.route('**/v2/**', async (route) => {
        const path = new URL(route.request().url()).pathname;
        if (path.endsWith('/dossier')) return route.fulfill({ json: report });
        if (path.endsWith('/reviews') && route.request().method() === 'GET')
          return route.fulfill({
            json: {
              schema: 'caseproof-review-ledger-v1',
              ...scope,
              decisions: [],
            },
          });
        if (path.endsWith('/legal-discovery')) {
          if (!enabled) return route.fulfill({ status: 404, json: {} });
          const base = { schema: 'caseproof-legal-discovery-v1', ...scope };
          if (route.request().method() === 'GET')
            return route.fulfill({
              json: {
                ...base,
                available: true,
                locations: [modern, old],
                partial: true,
              },
            });
          lookups++;
          const anchor = route.request().postDataJSON();
          const isOld = anchor.article === '1382';
          const selected = isOld ? old : modern;
          expect(anchor).toEqual({
            region: selected.region,
            start: selected.start,
            end: selected.end,
            article: selected.article,
          });
          return route.fulfill({
            json: {
              ...base,
              anchor,
              language,
              requested_date: null,
              edition: 'NOT_ESTABLISHED',
              verified: false,
              ...(isOld
                ? {
                    status: 'NOT_FOUND',
                    reason: 'article_not_indexed',
                    candidates: [],
                  }
                : {
                    status: 'CANDIDATE',
                    reason: null,
                    candidates: [
                      {
                        source: 'LawCodex/be',
                        commit: pin,
                        blob_sha256: 'b'.repeat(64),
                        act: 'belgium:code-civil',
                        subdivision: 'book-8',
                        article: '8.5',
                        language,
                        numac: '2019A12168',
                        eli: `https://www.ejustice.just.fgov.be/eli/${language === 'fr' ? 'loi' : 'wet'}/2019/04/13/2019A12168/justel`,
                        snapshot_date: '2026-10-15',
                        last_amended: null,
                      },
                    ],
                  }),
            },
          });
        }
        if (route.request().method() !== 'GET') forbiddenWrites++;
        return route.fulfill({ status: 404, json: {} });
      });
      await page.goto(
        `/workspace/matters/${matter}/briefs/${brief}?snapshot=${snapshot}&lang=${language}&view=legal`,
      );
      const capability = page.waitForResponse(
        (response) =>
          response.url().endsWith('/legal-discovery') &&
          response.request().method() === 'GET',
      );
      await page.getByRole('button', { name: 'Connect session' }).click();
      await capability;
      const button = page.getByRole('button', {
        name: language === 'fr' ? 'Rechercher la source' : 'Bron zoeken',
      });
      await expect(
        page.getByRole('button', { name: 'Connect session' }),
      ).toHaveCount(0);
      if (!enabled) {
        await expect(button).toHaveCount(0);
        await expect(
          page.getByText(
            language === 'fr'
              ? 'Mentions d’articles non évaluées dans le projet'
              : 'Niet-beoordeelde artikelvermeldingen in het ontwerp',
            { exact: false },
          ),
        ).toBeVisible();
        expect(lookups).toBe(0);
        return;
      }
      await expect(button).toBeVisible();
      await expect(
        page.getByText(
          language === 'fr' ? 'Recherche limitée :' : 'Beperkte zoekopdracht:',
          { exact: false },
        ),
      ).toBeVisible();
      const selector = page.getByRole('combobox', {
        name:
          language === 'fr'
            ? 'Référence dans le projet'
            : 'Verwijzing in het ontwerp',
      });
      await selector.selectOption('0');
      await button.focus();
      await button.press('Enter');
      await expect(
        page.getByText(
          language === 'fr'
            ? 'Source possible · non vérifiée'
            : 'Mogelijke bron · niet geverifieerd',
          { exact: true },
        ),
      ).toBeVisible();
      const link = page.getByRole('link', {
        name:
          language === 'fr'
            ? 'Ouvrir la source officielle'
            : 'Officiële bron openen',
      });
      await expect(link).toHaveAttribute('rel', 'noopener noreferrer');
      await expect(link).toHaveAttribute('referrerpolicy', 'no-referrer');
      expect(lookups).toBe(1);
      await selector.selectOption('1');
      await expect(link).toHaveCount(0);
      await button.focus();
      await button.press('Enter');
      await expect(
        page.getByText(
          language === 'fr'
            ? 'Introuvable dans cet index.'
            : 'Niet gevonden in deze index.',
          { exact: false },
        ),
      ).toBeVisible();
      expect(lookups).toBe(2);
      expect(forbiddenWrites).toBe(0);
    });
  }
}
