import { expect, test } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const brief = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const reference = 'law-' + 'd'.repeat(64);
const draft = 'Le juge doit décider.';
const source = 'Le juge peut décider.';
const scope = { snapshot_hash: snapshot, reference_id: reference };
const report = {
  schema: 'caseproof-dossier-v1',
  case_id: caseId,
  brief_id: brief,
  snapshot_hash: snapshot,
  coverage: { legal_findings_for_review: 1 },
  findings: [
    {
      reference_id: reference,
      finding_kind: 'legal',
      literal: 'Article 8.4',
      identity: 'not_assessed',
      page_mapping: 'unmapped',
      fidelity: 'not_assessed',
      support: 'not_assessed',
      visual_assessment: { regions: [] },
    },
  ],
  legal_check: {
    status: 'checked_scope',
    corpus_pack_sha256: 'b'.repeat(64),
    skipped_regions: [],
    scanned_regions: ['word/document.xml'],
    omitted_rows: 0,
    claim_support: 'not_assessed',
    rows: [
      {
        reference_id: reference,
        article: '8.4',
        citation: 'Article 8.4',
        article_excerpt: source,
        article_excerpt_truncated: false,
        reason: 'fixture',
        draft_context: draft,
        draft_context_truncated: false,
        corpus_version: 'fixture',
        source_uri: null,
        source_sha256: 'c'.repeat(64),
        region: 'word/document.xml',
        start: 0,
        end: 10,
        quote: null,
        status: 'UNDETERMINED',
      },
    ],
  },
};

for (const scenario of [
  'advice',
  'missing annex',
  'uncertain relevance',
  'no relevant passage',
  'provider failure',
] as const) {
  test(`consented ${scenario} runs once and cannot save a legal decision`, async ({
    page,
  }) => {
    const missing = scenario === 'missing annex';
    const uncertain = scenario === 'uncertain relevance';
    const noPassage = scenario === 'no relevant passage';
    const providerFailure = scenario === 'provider failure';
    const gap = "L'annexe B n'est pas reproduite dans cet extrait.";
    const reportForCase = structuredClone(report);
    if (missing) reportForCase.legal_check.rows[0]!.article_excerpt = gap;
    let posts = 0;
    let ledgerWrites = 0;
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (route) =>
      route.fulfill({ json: reportForCase }),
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
    await page.route('**/dossier/reviews', (route) => {
      ledgerWrites += 1;
      return route.abort();
    });
    await page.route('**/model-advisory', (route) => {
      if (route.request().method() === 'GET')
        return route.fulfill({
          json: {
            ...scope,
            schema: 'caseproof-dossier-model-capability-v1',
            available: true,
            destination: 'Approved EU provider',
          },
        });
      posts += 1;
      expect(route.request().headers()['if-match']).toBe(
        'snapshot_id:' + snapshot,
      );
      if (uncertain || noPassage || providerFailure) {
        return route.fulfill({
          json: {
            ...scope,
            schema: 'caseproof-dossier-model-advisory-response-v1',
            state: 'not_evaluated',
            reason: noPassage
              ? 'insufficient_context'
              : providerFailure
                ? 'verifier_unavailable'
                : 'uncertain_source_relevance',
          },
        });
      }
      if (missing) {
        return route.fulfill({
          json: {
            ...scope,
            schema: 'caseproof-dossier-model-advisory-response-v1',
            state: 'not_evaluated',
            reason: 'missing_source_context',
            source_gap: {
              kind: 'annex',
              source_span: { start: 0, end: gap.length, quote: gap },
            },
          },
        });
      }
      return route.fulfill({
        json: {
          ...scope,
          schema: 'caseproof-dossier-model-advisory-response-v1',
          state: 'advisory_only',
          advisory: {
            ...scope,
            schema: 'caseproof-legal-model-advisory-v1',
            disposition: 'possible_overstatement',
            article_text_sha256: 'c'.repeat(64),
            corpus_pack_sha256: 'b'.repeat(64),
            legal_support_verified: false,
            release_authorized: false,
            draft_span: {
              start: 0,
              end: Array.from(draft).length,
              quote: draft,
            },
            source_span: { start: 8, end: 12, quote: 'peut' },
          },
        },
      });
    });
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const row = page.locator('summary').filter({ hasText: 'Article 8.4' });
    await expect(row).toContainText('Cannot be decided');
    await expect(row).toContainText('Argument not checked');
    await row.click();
    await page
      .getByRole('button', { name: 'Review this legal finding' })
      .click();
    const advice = page.getByRole('region', {
      name: 'Independent model advice',
    });
    await expect(advice.getByText('Approved EU provider')).toBeVisible();
    expect(posts).toBe(0);
    const action = advice.getByRole('button', { name: 'Request model advice' });
    await action.click();
    if (providerFailure) {
      await expect(
        advice.getByText('No model advice could be verified.', {
          exact: false,
        }),
      ).toBeVisible();
      await expect(advice.getByText('Possible overstatement')).toHaveCount(0);
    } else if (noPassage) {
      await expect(
        advice.getByText(
          'No relevant passage was identified in the supplied text.',
          { exact: false },
        ),
      ).toBeVisible();
      await expect(advice.getByText('Possible overstatement')).toHaveCount(0);
    } else if (uncertain) {
      await expect(
        advice.getByText(
          'The verifier could not reliably identify a relevant source passage. Compare the claim with the source manually.',
        ),
      ).toBeVisible();
      await expect(advice.getByText('Possible overstatement')).toHaveCount(0);
      await expect(advice.getByText('peut', { exact: true })).toHaveCount(0);
    } else if (missing) {
      await expect(
        advice.getByText(
          'An annex is missing from this extract. Review it before assessing the claim.',
        ),
      ).toBeVisible();
      await expect(advice.getByText(gap, { exact: true })).toBeVisible();
      await expect(advice.getByText('Possible overstatement')).toHaveCount(0);
    } else {
      await expect(advice.getByText('Possible overstatement')).toBeVisible();
      await expect(advice.getByText(draft, { exact: true })).toBeVisible();
      await expect(advice.getByText('peut', { exact: true })).toBeVisible();
    }
    await expect(action).toBeDisabled();
    await expect(
      page.getByRole('button', { name: 'Save human decision' }),
    ).toBeDisabled();
    expect(posts).toBe(1);
    expect(ledgerWrites).toBe(0);
  });
}

for (const [locale, quoteLabel, scopeLabel] of [
  ['en', 'Quote matches the stored text', 'Argument not checked'],
  ['fr', 'Citation conforme au texte conservé', 'Argument non vérifié'],
  [
    'nl',
    'Citaat komt overeen met de bewaarde tekst',
    'Argument niet gecontroleerd',
  ],
] as const) {
  test(`exact quotation is not legal clearance (${locale})`, async ({
    page,
  }) => {
    const legalRow = {
      ...report.legal_check.rows[0]!,
      quote: source,
      status: 'PASS',
      reason: 'quotation_found_verbatim_in_corpus_article',
    };
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (route) =>
      route.fulfill({
        json: {
          ...report,
          legal_check: { ...report.legal_check, rows: [legalRow] },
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
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=${locale}`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const row = page.locator('summary').filter({ hasText: 'Article 8.4' });
    await expect(row).toContainText(quoteLabel);
    await expect(row).toContainText(scopeLabel);
    await expect(row).not.toContainText('✓');
    await expect(row.locator('..')).not.toHaveAttribute('open');
  });
}
