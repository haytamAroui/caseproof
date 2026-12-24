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
        edition_source: {
          act: 'fixture:civil',
          article: '8.4',
          language: 'fr',
          edition: 'fixture',
          source_kind: 'synthetic',
          acquired_at: '2026-01-01T00:00:00Z',
          consolidated: true,
          original_sha256: 'e'.repeat(64),
          derived_sha256: 'c'.repeat(64),
        },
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
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en&view=legal`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const row = page.locator('summary').filter({ hasText: 'Article 8.4' });
    await expect(row).toContainText('Cannot be decided');
    await expect(row).toContainText('Argument not checked');
    await row.click();
    if (scenario === 'advice') {
      await page.getByText('Inspect this edition', { exact: true }).click();
      await expect(
        page.getByText('Synthetic test source', { exact: true }).first(),
      ).toBeVisible();
      await expect(
        page.getByText('e'.repeat(64), { exact: true }),
      ).toBeVisible();
      expect(posts).toBe(0);
      expect(ledgerWrites).toBe(0);
    }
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

for (const [locale, quoteLabel, scopeLabel, leadLabel, rule, help] of [
  [
    'en',
    'Quote matches the stored text',
    'Argument not checked',
    null,
    null,
    null,
  ],
  [
    'fr',
    'Citation conforme au texte conservé',
    'Argument non vérifié',
    'Règle possiblement exagérée',
    'quoted_condition_omitted_v1',
    'Une condition ou une exception du texte cité',
  ],
  [
    'nl',
    'Citaat komt overeen met de bewaarde tekst',
    'Argument niet gecontroleerd',
    'Mogelijke overdrijving van de regel',
    'quoted_permission_as_obligation_v1',
    'Het ontwerp stelt een bevoegdheid voor als een verplichting.',
  ],
] as const) {
  test(`exact quotation is not legal clearance (${locale})`, async ({
    page,
  }) => {
    const quotedPassage =
      locale === 'nl'
        ? 'De rechter kan de termijn verlengen.'
        : 'Le juge peut prolonger le délai.';
    const preservedPassage =
      locale === 'fr'
        ? quotedPassage +
          ' Cette règle ne s’applique pas si le jugement est définitif.'
        : quotedPassage;
    const conclusion =
      locale === 'nl'
        ? 'Daaruit volgt dat de rechter de termijn moet verlengen.'
        : 'Il en résulte que le juge peut prolonger le délai.';
    const legalRow = {
      ...report.legal_check.rows[0]!,
      quote: quotedPassage,
      article_excerpt: preservedPassage,
      draft_context: `Article 8.4 : « ${quotedPassage} »`,
      status: 'PASS',
      reason: 'quotation_found_verbatim_in_corpus_article',
      semantic_advisory: rule && {
        rule_id: rule,
        disposition: 'possible_overstatement',
        draft_start: 150,
        draft_end: 150 + conclusion.length,
        draft_passage: conclusion,
        source_start: 0,
        source_end: preservedPassage.length,
        source_passage: preservedPassage,
      },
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
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=${locale}&view=legal`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const row = page.locator('summary').filter({ hasText: 'Article 8.4' });
    await expect(row).toContainText(quoteLabel);
    await expect(row).toContainText(scopeLabel);
    await expect(row).not.toContainText('✓');
    await expect(row.locator('..')).not.toHaveAttribute('open');
    if (leadLabel) {
      await expect(row).toContainText(leadLabel);
      await row.click();
      const evidence = row.locator('..').locator('blockquote');
      await expect(evidence).toHaveText([
        legalRow.draft_context,
        preservedPassage,
        conclusion,
        preservedPassage,
      ]);
      if (help) await expect(row.locator('..')).toContainText(help);
    }
  });
}

test('the adjacent paragraph must be previewed and explicitly selected', async ({
  page,
}) => {
  const selection = 'law-' + 'e'.repeat(64);
  const next = 'The filing party says the extension is mandatory.';
  let reads = 0;
  let calls = 0;
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
  });
  await page.route('**/dossier?*', (route) => route.fulfill({ json: report }));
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
  await page.route('**/deep-review/consent-policy', (route) =>
    route.fulfill({
      json: {
        schema: 'caseproof-deep-review-consent-policy-v1',
        case_id: caseId,
        brief_id: brief,
        terms_version: 'caseproof-requesty-eu-v1',
        destination: 'Fixture EU provider',
      },
    }),
  );
  await page.route('**/model-advisory', (route) =>
    route.fulfill({ status: 404 }),
  );
  await page.route('**/model-advisory/selected-claim', (route) => {
    if (route.request().method() === 'GET') {
      reads += 1;
      return route.fulfill({
        json: {
          ...scope,
          schema: 'caseproof-dossier-model-claim-preview-v1',
          candidate: {
            selection_id: selection,
            text: next,
            destination: 'Fixture EU provider',
          },
        },
      });
    }
    calls += 1;
    expect(route.request().postDataJSON()).toEqual({ selection_id: selection });
    expect(route.request().headers()['if-match']).toBe(
      'snapshot_id:' + snapshot,
    );
    return route.fulfill({
      json: {
        snapshot_hash: snapshot,
        reference_id: selection,
        schema: 'caseproof-dossier-model-advisory-response-v1',
        state: 'advisory_only',
        advisory: {
          snapshot_hash: snapshot,
          reference_id: selection,
          schema: 'caseproof-legal-model-advisory-v1',
          disposition: 'possible_overstatement',
          article_text_sha256: 'c'.repeat(64),
          corpus_pack_sha256: 'b'.repeat(64),
          legal_support_verified: false,
          release_authorized: false,
          draft_span: { start: 0, end: next.length, quote: next },
          source_span: { start: 0, end: source.length, quote: source },
        },
      },
    });
  });
  await page.goto(
    `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en&view=legal`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await page.locator('summary').filter({ hasText: 'Article 8.4' }).click();
  await page.getByRole('button', { name: 'Review this legal finding' }).click();
  expect(reads).toBe(0);
  expect(calls).toBe(0);
  await page
    .getByRole('button', { name: 'Preview next extracted paragraph' })
    .click();
  await expect(page.getByText(next, { exact: true })).toBeVisible();
  expect(reads).toBe(1);
  expect(calls).toBe(0);
  await page
    .getByRole('button', { name: 'Send this paragraph and check' })
    .click();
  await expect(
    page.getByText('Possible overstatement', { exact: true }),
  ).toBeVisible();
  expect(calls).toBe(1);
});

for (const [locale, reason, label] of [
  [
    'fr',
    'several_declared_versions_none_chosen',
    'Le corpus contient plusieurs versions.',
  ],
  [
    'nl',
    'requested_version_absent_from_chosen_corpus',
    'Er is geen andere versie gebruikt.',
  ],
] as const) {
  test(`an unresolved corpus edition does not show a substitute (${locale})`, async ({
    page,
  }) => {
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (route) =>
      route.fulfill({
        json: {
          ...report,
          legal_check: {
            ...report.legal_check,
            rows: report.legal_check.rows.map((row) => ({
              ...row,
              reason,
              article_excerpt: null,
              edition_source: null,
              corpus_version: null,
              source_sha256: null,
            })),
          },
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
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=${locale}&view=legal`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const row = page.locator('summary').filter({ hasText: 'Article 8.4' });
    await expect(row).toHaveCount(1);
    await row.click();
    await expect(row.locator('..')).toContainText(label);
    await expect(row.locator('..')).not.toContainText(source);
  });
}

for (const [locale, inspect, download, refused] of [
  [
    'fr',
    'Afficher ou masquer la consolidation relue',
    'Vérifier l’accès et télécharger le PDF original',
    'La source ou l’autorisation',
  ],
  [
    'nl',
    'Toon of verberg de nagekeken consolidatie',
    'Controleer toegang en download de originele pdf',
    'De bron of toestemming',
  ],
] as const) {
  test(`reviewed original and separate consolidation permission (${locale})`, async ({
    page,
  }) => {
    const receipt = '1'.repeat(64);
    const frag =
      locale === 'fr' ? 'Fiction: cercle bleu.' : 'Fictie: blauwe cirkel.';
    const pdf = Buffer.from('%PDF-1.4 FUZZ-FREE-SYNTHETIC-DEMO');
    const pdfSha = (await import('node:crypto'))
      .createHash('sha256')
      .update(pdf)
      .digest('hex');
    let extracts = 0,
      downloads = 0,
      allow = false;
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (r) =>
      r.fulfill({
        json: {
          ...report,
          legal_check: {
            ...report.legal_check,
            rows: report.legal_check.rows.map((v) => ({
              ...v,
              article_excerpt: null,
              reviewed_provenance: {
                release_sha256: '2'.repeat(64),
                manifest_sha256: '3'.repeat(64),
                resource_id: 'test',
                provision_id: 'test:8.4',
                subdivision: 'book-8',
                edition_id: 'test-edition',
                span_basis: 'utf8_capture',
                span_sha256: '4'.repeat(64),
                start: 0,
                end: 10,
                review_receipt_sha256: '5'.repeat(64),
                rights_receipt_sha256: '6'.repeat(64),
                basis: 'consolidation_only',
                publication_digests: [receipt],
              },
            })),
          },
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
    await page.route('**/consolidation', (r) => {
      extracts++;
      return r.fulfill({
        json: {
          schema: 'caseproof-reviewed-consolidation-v1',
          ...scope,
          edition_id: 'test-edition',
          article_sha256: 'c'.repeat(64),
          text: frag,
          truncated: false,
          basis: 'consolidation_only',
          applicability: 'human_review_required',
        },
      });
    });
    await page.route('**/publications/**/metadata', (r) =>
      allow
        ? r.fulfill({
            json: {
              schema: 'caseproof-reviewed-original-v1',
              ...scope,
              receipt_sha256: receipt,
              original_sha256: pdfSha,
              byte_length: pdf.length,
              physical_page: 1,
              printed_page: 'T-1',
            },
          })
        : r.fulfill({ status: 404 }),
    );
    await page.route('**/publications/**/original', (r) => {
      downloads++;
      return r.fulfill({
        body: pdf,
        contentType: 'application/pdf',
        headers: {
          'X-CaseProof-Snapshot': snapshot,
          'X-CaseProof-Original-SHA256': pdfSha,
        },
      });
    });
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=${locale}&view=legal`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    await page.locator('summary').filter({ hasText: 'Article 8.4' }).click();
    expect(extracts).toBe(0);
    await page.getByRole('button', { name: inspect }).click();
    await expect(page.getByText(frag, { exact: true })).toBeVisible();
    await page.getByRole('button', { name: download }).click();
    await expect(page.getByText(refused, { exact: false })).toBeVisible();
    expect(downloads).toBe(0);
    allow = true;
    const saved = page.waitForEvent('download');
    await page.getByRole('button', { name: download }).click();
    expect((await saved).suggestedFilename()).toBe('caseproof-publication.pdf');
    expect(downloads).toBe(1);
  });
}
