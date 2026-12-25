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

const coverageCopy = {
  fr: {
    heading: 'Sources possibles, non vérifiées',
    unexamined: 'Références juridiques non examinées',
    noLanguage: 'langue non déterminée',
    format: 'Format de citation non pris en charge.',
    alias: 'Dénomination du texte non reconnue.',
    identity: 'Identité du texte ou langue non déterminée.',
    range: 'Plage d’articles non résolue.',
    lookup: 'Rechercher la source',
    candidate: 'Source possible · non vérifiée',
    official: 'Ouvrir la source officielle',
    dateTitle: 'Date de référence du projet, non validée',
    dateLocations: 'Emplacements des dates dans le projet (1)',
  },
  nl: {
    heading: 'Mogelijke bronnen, niet geverifieerd',
    unexamined: 'Niet-onderzochte juridische verwijzingen',
    noLanguage: 'taal niet bepaald',
    format: 'Citatievorm niet ondersteund.',
    alias: 'Benaming van de wetgeving niet herkend.',
    identity: 'Identiteit of taal van de wetgeving niet bepaald.',
    range: 'Artikelbereik niet opgelost.',
    lookup: 'Bron zoeken',
    candidate: 'Mogelijke bron · niet geverifieerd',
    official: 'Officiële bron openen',
    dateTitle: 'Referentiedatum in het ontwerp, niet gevalideerd',
    dateLocations: 'Plaatsen van datums in het ontwerp (1)',
  },
  en: {
    heading: 'Possible sources, not verified',
    unexamined: 'Unexamined legal references',
    noLanguage: 'unknown language',
    format: 'Citation format not supported.',
    alias: 'Act name not recognized.',
    identity: 'Act identity or language not determined.',
    range: 'Article range not resolved.',
    lookup: 'Locate source',
    candidate: 'Possible source · not verified',
    official: 'Open official source',
    dateTitle: 'Draft reference date, not validated',
    dateLocations: 'Date locations in the draft (1)',
  },
};

for (const locale of ['fr', 'nl', 'en'] as const) {
  for (const mixed of [false, true]) {
    test(`${locale}: unexamined occurrences remain visible and cannot be looked up (mixed=${mixed})`, async ({
      page,
    }) => {
      const copy = coverageCopy[locale];
      const language = locale === 'nl' ? 'nl' : 'fr';
      const modern = {
        region: 'word/document.xml',
        start: 5,
        end: 27,
        article: '8.5',
        language,
      };
      const unexamined = [
        {
          ...modern,
          start: 80,
          end: 91,
          article: '4',
          language: null,
          status: 'NOT_EXAMINED',
          reason: 'identity_unbound',
        },
        {
          ...modern,
          start: 100,
          end: 120,
          article: '4bis',
          status: 'NOT_EXAMINED',
          reason: 'unrecognized_act_alias',
        },
        {
          ...modern,
          start: 130,
          end: 150,
          article: '4/1',
          status: 'NOT_EXAMINED',
          reason: 'unsupported_citation_format',
        },
        {
          ...modern,
          start: 160,
          end: 180,
          article: '4-6',
          status: 'NOT_EXAMINED',
          reason: 'range_unresolved',
        },
      ];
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
          const base = { schema: 'caseproof-legal-discovery-v2', ...scope };
          if (route.request().method() === 'GET')
            return route.fulfill({
              json: {
                ...base,
                available: true,
                locations: mixed ? [modern] : [],
                unexamined_locations: unexamined,
                partial: false,
              },
            });
          lookups++;
          expect(mixed).toBe(true);
          const anchor = route.request().postDataJSON();
          expect(anchor).toEqual({
            region: modern.region,
            start: modern.start,
            end: modern.end,
            article: modern.article,
          });
          return route.fulfill({
            json: {
              ...base,
              anchor,
              article: modern.article,
              language,
              requested_date: '2024-02-29',
              date_capture: {
                state: 'ATTACHED',
                requested_date: '2024-02-29',
                reason: null,
                rule: `${language}_post_version_date`,
                spans: [{ start: 28, end: 39, iso_date: '2024-02-29' }],
              },
              // Explicit unavailable history does not remove a current candidate
              // or turn its publisher link into an applicable historical edition.
              historical_research: {
                status: 'NOT_CONFIGURED',
                reason: 'not_configured',
                requested_date: '2024-02-29',
                mapping: null,
                source: null,
                pinned_commit: null,
                source_act: null,
                source_article: null,
                language: null,
                lead: null,
                timing: [],
                details: [],
                numac: null,
                edition: 'NOT_ESTABLISHED',
                research_only: true,
                verified: false,
              },
              edition: 'NOT_ESTABLISHED',
              verified: false,
              status: 'CANDIDATE',
              reason: null,
              candidates: [
                {
                  source: 'LawCodex/be',
                  commit: pin,
                  blob_sha256: 'b'.repeat(64),
                  language,
                  numac: '2019A12168',
                  eli: `https://www.ejustice.just.fgov.be/eli/${language === 'fr' ? 'loi' : 'wet'}/2019/04/13/2019A12168/justel`,
                  snapshot_date: '2026-10-15',
                  last_amended: null,
                  title:
                    language === 'fr'
                      ? 'Code civil, Livre 8'
                      : 'Burgerlijk Wetboek, Boek 8',
                  document_type: 'law',
                  jurisdiction: 'be',
                  region: null,
                  signature_date: '2019-04-13',
                  published_date: '2019-05-14',
                  mirror_status: 'in_force',
                },
              ],
            },
          });
        }
        if (route.request().method() !== 'GET') forbiddenWrites++;
        return route.fulfill({ status: 404, json: {} });
      });
      await page.goto(
        `/workspace/matters/${matter}/briefs/${brief}?snapshot=${snapshot}&lang=${locale}&view=legal`,
      );
      const capability = page.waitForResponse(
        (response) =>
          response.url().endsWith('/legal-discovery') &&
          response.request().method() === 'GET',
      );
      await page.getByRole('button', { name: 'Connect session' }).click();
      await capability;
      const panel = page.getByRole('region', { name: copy.heading });
      await expect(
        panel.getByText(`${copy.unexamined} (4)`, { exact: true }),
      ).toBeVisible();
      for (const label of [
        copy.noLanguage,
        copy.format,
        copy.alias,
        copy.identity,
        copy.range,
      ]) {
        await expect(panel.getByText(label, { exact: false })).toBeVisible();
      }
      const button = panel.getByRole('button', { name: copy.lookup });
      const selector = panel.getByRole('combobox');
      expect(lookups).toBe(0);
      if (mixed) {
        await expect(selector.getByRole('option')).toHaveCount(1);
        await expect(button).toBeVisible();
        await button.focus();
        await button.press('Enter');
        await expect(
          panel.getByText(copy.candidate, { exact: true }),
        ).toBeVisible();
        await expect(
          panel.getByRole('link', { name: copy.official }),
        ).toBeVisible();
        const historical = panel.getByRole('region', {
          name: {
            fr: 'Recherche historique · non vérifiée',
            nl: 'Historisch onderzoek · niet geverifieerd',
            en: 'Historical research · not verified',
          }[locale],
        });
        await expect(
          historical.getByText(
            {
              fr: 'La recherche historique n’est pas configurée.',
              nl: 'Historisch zoeken is niet ingesteld.',
              en: 'Historical lookup is not configured.',
            }[locale],
            { exact: false },
          ),
        ).toBeVisible();
        await expect(historical.getByRole('link')).toHaveCount(0);
        const datePanel = panel.getByRole('region', { name: copy.dateTitle });
        await expect(datePanel.locator('time')).toHaveText('2024-02-29');
        await datePanel.getByText(copy.dateLocations, { exact: true }).click();
        await expect(
          datePanel.getByText('word/document.xml [28, 39)', { exact: false }),
        ).toBeVisible();
        await expect(
          panel.getByText(`${copy.unexamined} (4)`, { exact: true }),
        ).toBeVisible();
        expect(lookups).toBe(1);
      } else {
        await expect(button).toHaveCount(0);
        await expect(selector).toHaveCount(0);
        await expect(panel.getByRole('link')).toHaveCount(0);
        expect(lookups).toBe(0);
      }
      expect(forbiddenWrites).toBe(0);
    });
  }
}
