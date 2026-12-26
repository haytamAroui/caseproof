import { expect, test } from '@playwright/test';

// Browser-only synthetic transport: no external navigation, real authorization,
// signed server session, legal-text retrieval or source verification.
const matter = '11111111-1111-4111-8111-111111111111';
const brief = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const scope = { case_id: matter, brief_id: brief, snapshot_hash: snapshot };
const schema = 'caseproof-legal-discovery-v2';
const baseScope = {
  archive_number: null,
  repeal_date: null,
  income_year: null,
  assessment_year: null,
  updated_through: null,
  amending_numac: null,
  amendment_article: null,
  application_article: null,
};
const tax = {
  status: 'RESEARCH_ONLY',
  kind: 'tax_year_publication',
  edition: 'NOT_ESTABLISHED',
  verified: false,
  target_numac: '1992041050',
  article: '49',
  language: 'fr',
  paragraph: null,
  links: [
    {
      role: 'tax_year_publication',
      url: 'https://finances.wallonie.be/files/NOSTRA/textes%20legaux/code%20des%20impots%20sur%20le%20revenu%20-%20exercice%202022.pdf#page=121',
    },
  ],
  scope: {
    ...baseScope,
    income_year: 2025,
    assessment_year: 2026,
    updated_through: '2024-12-31',
  },
};
const amendment = {
  ...tax,
  kind: 'amending_publication',
  article: '344',
  language: 'nl',
  paragraph: 1,
  links: [
    {
      role: 'amending_publication',
      url: 'https://www.ejustice.just.fgov.be/mopdf/2012/04/06_3.pdf#page=48',
    },
  ],
  scope: {
    ...baseScope,
    amending_numac: '2012021063',
    amendment_article: '167',
    application_article: '169',
  },
};
for (const scenario of [
  'fr-allowed',
  'nl-allowed',
  'en-denied',
  'en-legacy',
  'en-malformed',
] as const) {
  test(`research links do not change the primary result: ${scenario}`, async ({
    page,
  }) => {
    const lang =
      scenario === 'fr-allowed'
        ? 'fr'
        : scenario === 'nl-allowed'
          ? 'nl'
          : 'en';
    const source = scenario === 'nl-allowed' ? amendment : tax;
    const redacted = scenario === 'en-denied' || scenario === 'en-legacy';
    const wireSchema =
      scenario === 'en-legacy' ? 'caseproof-legal-discovery-v1' : schema;
    const anchor = {
      region: 'word/document.xml',
      start: 0,
      end: 64,
      article: source.article,
    };
    const loc = { ...anchor, language: source.language };
    const external: string[] = [];
    const calls: string[] = [];
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-only' };
    });
    await page.route(
      /https:\/\/(?:www\.ejustice\.just\.fgov\.be|finances\.wallonie\.be)/,
      (r) => {
        external.push(r.request().url());
        return r.abort();
      },
    );
    await page.route('**/v2/**', (r) => {
      const path = new URL(r.request().url()).pathname;
      if (path.endsWith('/dossier'))
        return r.fulfill({
          json: {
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
                locations: [loc],
                omitted_locations: 0,
                scanned_regions: ['word/document.xml'],
                skipped_regions: [],
              },
            },
          },
        });
      if (path.endsWith('/reviews') && r.request().method() === 'GET')
        return r.fulfill({
          json: {
            schema: 'caseproof-review-ledger-v1',
            ...scope,
            decisions: [],
          },
        });
      if (!path.endsWith('/legal-discovery'))
        return r.fulfill({ status: 404, json: {} });
      calls.push(r.request().method());
      if (r.request().method() === 'GET')
        return r.fulfill({
          json: {
            ...scope,
            schema: wireSchema,
            available: true,
            locations: [loc],
            partial: false,
            ...(wireSchema === schema ? { unexamined_locations: [] } : {}),
          },
        });
      expect(r.request().postDataJSON()).toEqual(anchor);
      return r.fulfill({
        json: {
          ...scope,
          schema: wireSchema,
          anchor,
          article: source.article,
          language: source.language,
          edition: 'NOT_ESTABLISHED',
          verified: false,
          status: 'NOT_FOUND',
          reason: 'document_not_indexed',
          requested_date: null,
          candidates: [],
          ...(scenario === 'nl-allowed'
            ? {
                locator_qualifier: {
                  status: 'NOT_EXAMINED',
                  scope: 'article_identity_only',
                  start: 18,
                  end: 22,
                },
              }
            : {}),
          ...(!redacted
            ? {
                research_handoff:
                  scenario === 'en-malformed'
                    ? { ...source, verified: true }
                    : source,
              }
            : {}),
        },
      });
    });
    await page.goto(
      `/workspace/matters/${matter}/briefs/${brief}?snapshot=${snapshot}&lang=${lang}&view=legal`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const panel = page.getByRole('region', {
      name: {
        fr: 'Sources possibles, non vérifiées',
        nl: 'Mogelijke bronnen, niet geverifieerd',
        en: 'Possible sources, not verified',
      }[lang],
      exact: true,
    });
    await panel
      .getByRole('button', {
        name: {
          fr: 'Rechercher la source',
          nl: 'Bron zoeken',
          en: 'Locate source',
        }[lang],
      })
      .click();
    await expect(
      panel.getByText(
        {
          fr: 'Introuvable dans cet index.',
          nl: 'Niet gevonden in deze index.',
          en: 'Not found in this index.',
        }[lang],
        { exact: false },
      ),
    ).toBeVisible();
    if (scenario === 'en-malformed')
      await expect(
        panel.getByText(
          'The supplementary research link could not be displayed.',
        ),
      ).toBeVisible();
    if (redacted || scenario === 'en-malformed')
      await expect(panel.getByRole('link')).toHaveCount(0);
    else {
      const link = panel.getByRole('link');
      await expect(link).toHaveCount(1);
      await expect(link).toHaveAttribute('referrerpolicy', 'no-referrer');
      await expect(link).toHaveAttribute('href', source.links[0]!.url);
      await expect(
        panel.getByText(
          lang === 'nl'
            ? 'Dit is geen geconsolideerde versie'
            : 'exercice d’imposition 2026',
          { exact: false },
        ),
      ).toBeVisible();
    }
    expect(calls).toEqual(['GET', 'POST']);
    expect(external).toEqual([]);
  });
}
