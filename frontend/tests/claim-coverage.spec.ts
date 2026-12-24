import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const brief = '22222222-2222-4222-8222-222222222222';
const snapshot = 'a'.repeat(64);
const hash = 'b'.repeat(64);
const bare = 'De opzegging heeft uitwerking.';
const cited = 'Volgens Stuk 3 is de brief verstuurd.';
const scope = { case_id: caseId, brief_id: brief, snapshot_hash: snapshot };
const report = {
  schema: 'caseproof-dossier-v1',
  ...scope,
  coverage: {
    word_paragraph_scan: { paragraphs_encountered: 3, partial: true },
  },
  findings: [],
  sources: [
    {
      role: 'draft',
      version_id: brief,
      sha256: hash,
      byte_length: 300,
      media_type:
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    },
  ],
};

for (const mapped of [false, true]) {
  test(`cited passages preserve the source boundary (mapped exhibit: ${mapped})`, async ({
    page,
  }) => {
    const lawLiteral = 'article 8.5';
    const law = 'La demande est recevable selon ' + lawLiteral + '.';
    const exhibit = 'La lettre a été reçue (Pièce 3).';
    const pdf = mapped
      ? await readFile('tests/viewer-comparison/generated/fixtures/mixed.pdf')
      : null;
    const digest = pdf ? createHash('sha256').update(pdf).digest('hex') : hash;
    let originalReads = 0;
    if (pdf) {
      await page.route('**/sources/exhibit-1/original?*', (route) => {
        originalReads++;
        expect(
          new URL(route.request().url()).searchParams.get('snapshot_hash'),
        ).toBe(snapshot);
        return route.fulfill({
          body: pdf,
          contentType: 'application/octet-stream',
          headers: {
            'X-CaseProof-Snapshot': snapshot,
            'X-CaseProof-Original-SHA256': digest,
          },
        });
      });
    }
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (route) =>
      route.fulfill({ json: report }),
    );
    const withMarker = (
      text: string,
      marker: string,
      index: number,
      start: number,
    ) => ({
      claim_id: 'claim-' + String(index).repeat(24),
      region: 'word/document.xml',
      region_sha256: hash,
      start,
      end: start + Array.from(text).length,
      text,
      nearby_reference_ids: [],
      review_cues: [],
      semantic_support: 'not_assessed',
      claim_classification: 'not_assessed',
      source_link_status: 'not_searched',
      reference_hint: 'detected',
      offset: start + text.indexOf(marker),
    });
    const one = withMarker(law, lawLiteral, 1, 0);
    const two = withMarker(exhibit, 'Pièce 3', 2, law.length + 1);
    let searches = 0;
    await page.route('**/exhibit-passages?*', (route) => {
      searches++;
      const url = new URL(route.request().url());
      expect(url.pathname).toContain(one.claim_id);
      expect(url.searchParams.get('snapshot_hash')).toBe(snapshot);
      return route.fulfill({
        json: {
          schema: 'caseproof-claim-exhibit-leads-v1',
          snapshot_hash: snapshot,
          claim_id: one.claim_id,
          status: 'needs_search_identifier',
          partial: true,
          leads: [],
        },
      });
    });
    await page.route('**/claim-candidates?*', (route) =>
      route.fulfill({
        json: {
          ...scope,
          schema: 'caseproof-claim-candidates-v2',
          original_sha256: hash,
          segmentation_version: 'nl-fr-conservative-segments-v3',
          candidates: [one, two],
          coverage: {
            scope: 'supported_docx_text_regions_only',
            status: 'text_scanned',
            text_coverage_complete: true,
            omitted_candidate_segments: 0,
            unscanned_parts: [],
            claim_semantics_assessed: false,
            factual_claim_recall_measured: false,
            claim_review_coverage_measured: false,
            candidate_count: 2,
          },
          evidence_links: [
            {
              claim_id: one.claim_id,
              omitted_links: 0,
              links: [
                {
                  reference_id: 'law-' + 'c'.repeat(64),
                  kind: 'legal',
                  literal: lawLiteral,
                  start: one.offset,
                  end: one.offset + lawLiteral.length,
                  target: {
                    article: '8.5',
                    version: 'pinned-edition',
                    sha256: hash,
                    pack_sha256: snapshot,
                    excerpt: 'Texte figé dans le dossier.',
                  },
                },
              ],
            },
            {
              claim_id: two.claim_id,
              omitted_links: 0,
              links: [
                {
                  reference_id: 'ref-0002',
                  kind: 'exhibit',
                  literal: 'Pièce 3',
                  start: two.offset,
                  end: two.offset + 'Pièce 3'.length,
                  target: pdf
                    ? {
                        version_id: 'exhibit-1',
                        filename: 'lettre.pdf',
                        sha256: digest,
                        pdf_page: 2,
                        byte_length: pdf.length,
                      }
                    : null,
                },
              ],
            },
          ],
        },
      }),
    );
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en&view=coverage`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    await page.getByRole('button', { name: 'Find passages to review' }).click();
    const coverage = page.getByRole('region', { name: 'Pleading coverage' });
    await expect(
      coverage
        .getByText('Passages listed', { exact: true })
        .locator('..')
        .locator('dd'),
    ).toHaveText('2');
    await expect(
      coverage
        .getByText('Reference detected or linked', { exact: true })
        .locator('..')
        .locator('dd'),
    ).toHaveText('2');
    await expect(
      coverage
        .getByText('No reference detected in passage', { exact: true })
        .locator('..')
        .locator('dd'),
    ).toHaveText('0');
    await expect(
      coverage.getByText('Assertion support not assessed', { exact: false }),
    ).toHaveCount(0);
    await page
      .getByText('Passages with references (2)', { exact: true })
      .click();
    await expect(
      coverage.getByText('Main text · Assertion support not assessed', {
        exact: true,
      }),
    ).toHaveCount(2);
    await expect(
      coverage.getByRole('button', { name: 'Search exhibit passages' }),
    ).toHaveCount(2);
    await expect(page.getByText('Texte figé dans le dossier.')).toBeVisible();
    const open = page.getByRole('button', {
      name: 'Open the original PDF page',
    });
    expect(originalReads).toBe(0);
    if (pdf) {
      await open.click();
      await expect(
        page.getByText('Original PDF page 2 rendered.', { exact: false }),
      ).toBeVisible();
      expect(originalReads).toBe(1);
      await page
        .getByRole('button', { name: 'Close coverage original' })
        .click();
      await expect(
        page.getByRole('img', { name: 'Preserved original PDF page 2' }),
      ).toHaveCount(0);
    } else {
      await expect(
        page.getByText('Pièce 3: Source not resolved in this snapshot'),
      ).toBeVisible();
      await expect(open).toHaveCount(0);
    }
    await expect(
      page.getByText('It does not confirm the assertion is supported.'),
    ).toBeVisible();
    expect(searches).toBe(0);
    await coverage
      .getByRole('button', { name: 'Search exhibit passages' })
      .first()
      .click();
    await expect(
      coverage.getByRole('textbox', {
        name: 'Select an exact phrase from the conclusion below.',
      }),
    ).toBeVisible();
    expect(searches).toBe(1);
  });
}

test('paragraph inventory stays visible with zero assertion candidates', async ({
  page,
}) => {
  const full = 'Geen tekeningen gecontroleerd. '.repeat(5) + 'Slotzin.';
  const preview = full.slice(0, 96);
  let inspections = 0;
  let changed = false;
  await page.route('**/paragraphs/inspection?*', (route) => {
    inspections += 1;
    const url = new URL(route.request().url());
    expect(route.request().method()).toBe('GET');
    expect(url.searchParams.get('ordinal')).toBe('1');
    expect(url.searchParams.get('snapshot_hash')).toBe(snapshot);
    return route.fulfill({
      json: {
        ...scope,
        schema: 'caseproof-paragraph-inspection-v1',
        original_sha256: changed ? 'f'.repeat(64) : hash,
        part: 'word/document.xml',
        ordinal: 1,
        text: full,
        review_recorded: false,
      },
    });
  });

  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
  });
  await page.route('**/dossier?*', (route) => route.fulfill({ json: report }));
  await page.route('**/claim-candidates?*', (route) =>
    route.fulfill({
      json: {
        ...scope,
        schema: 'caseproof-claim-candidates-v2',
        original_sha256: hash,
        segmentation_version: 'nl-fr-conservative-segments-v3',
        candidates: [],
        coverage: {
          scope: 'supported_docx_text_regions_only',
          status: 'partial',
          text_coverage_complete: false,
          omitted_candidate_segments: 1,
          unscanned_parts: ['word/document.xml#structured'],
          claim_semantics_assessed: false,
          factual_claim_recall_measured: false,
          claim_review_coverage_measured: false,
          candidate_count: 0,
          paragraph_inventory: {
            scope: 'encountered_in_supported_text_regions',
            encountered: 3,
            not_listed: 1,
            rows: [
              {
                part: 'word/document.xml',
                ordinal: 1,
                preview,
                clipped: true,
              },
              {
                part: 'word/document.xml',
                ordinal: 2,
                preview: '',
                clipped: false,
              },
            ],
          },
        },
      },
    }),
  );
  await page.goto(
    `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en&view=coverage`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await expect(
    page.getByText('Paragraphs encountered in scanned Word regions: 3'),
  ).toBeVisible();
  await expect(
    page.getByText('Some Word regions were not scanned.', { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText('These counts do not record lawyer review.'),
  ).toBeVisible();
  await page.getByRole('button', { name: 'Find passages to review' }).click();
  await page.getByText('Paragraph inventory (3)').click();
  await expect(page.getByText(preview, { exact: false })).toBeVisible();
  expect(inspections).toBe(0);
  await page.getByRole('button', { name: 'Inspect full paragraph' }).click();
  await expect(
    page.locator('blockquote').filter({ hasText: full }),
  ).toBeVisible();
  await expect(page.getByText('Not reviewed')).toHaveCount(2);
  await page.getByRole('button', { name: 'Close paragraph' }).click();
  await expect(
    page.locator('blockquote').filter({ hasText: full }),
  ).toHaveCount(0);
  changed = true;
  await page.getByRole('button', { name: 'Inspect full paragraph' }).click();
  await expect(
    page.getByText(
      'This paragraph cannot be inspected on the current snapshot.',
      { exact: false },
    ),
  ).toBeVisible();
  await expect(
    page.locator('blockquote').filter({ hasText: full }),
  ).toHaveCount(0);
  expect(inspections).toBe(2);
  await expect(page.getByText('No text extracted')).toBeVisible();
  await expect(page.getByText('Not reviewed')).toHaveCount(2);
  await expect(page.getByText('Paragraphs not listed: 1')).toBeVisible();
  await expect(page.getByText('word/document.xml#structured')).toBeVisible();
});

test('exhibit reconciliation distinguishes a missing label from an uncited upload', async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
  });
  await page.route('**/dossier?*', (route) =>
    route.fulfill({
      json: {
        ...report,
        sources: [
          ...report.sources,
          { role: 'exhibit', version_id: 'p7', filename: 'lettre.pdf' },
        ],
        coverage: {
          exhibit_reconciliation: {
            schema: 'caseproof-exhibit-reconciliation-v1',
            main_body_scanned: true,
            inventory_readable: true,
            bindings_available: true,
            detected_labels: 3,
            detected_inventory_entries: 4,
            uploaded_exhibits: 1,
            omitted_rows: 2,
            rows: [
              {
                kind: 'label_differs',
                label: 'stuk',
                number: '1',
                listed_label: 'piece',
                listed_number: '1',
              },
              { kind: 'cited_not_listed', label: 'piece', number: '9' },
              {
                kind: 'listed_without_confirmed_upload',
                label: 'piece',
                number: '2',
              },
              {
                kind: 'upload_not_detected_in_pleading',
                source_version_id: 'p7',
              },
            ],
          },
        },
      },
    }),
  );
  await page.goto(
    `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en&view=coverage`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await page.getByText('Exhibit reconciliation', { exact: true }).click();
  await expect(
    page.getByText('Different label for the same number: Stuk 1 / Pièce 1'),
  ).toBeVisible();
  await expect(
    page.getByText('Detected citation not found in the list: Pièce 9'),
  ).toBeVisible();
  await expect(
    page.getByText('Listed entry has no confirmed upload link: Pièce 2'),
  ).toBeVisible();
  await expect(
    page.getByText('Upload not detected in the scanned pleading: lettre.pdf'),
  ).toBeVisible();
  await expect(page.getByText('Other issues not shown: 2')).toBeVisible();
});

test('argument review separates evidence and keeps manual markings session-only', async ({
  page,
}) => {
  const premise = 'De kennisgeving is verzonden';
  const join = ', dus ';
  const conclusion =
    'de overeenkomst kan onmiddellijk worden beëindigd (artikel 8.101 van het Burgerlijk Wetboek).';
  const article =
    'De overeenkomst kan pas worden beëindigd na een opzegtermijn van 30 dagen.';
  const text = premise + join + conclusion;
  const candidateId = 'claim-' + '1'.repeat(24);
  let requests = 0;
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
  });
  await page.route('**/dossier?*', (route) => route.fulfill({ json: report }));
  await page.route('**/claim-candidates?*', (route) => {
    requests += 1;
    expect(route.request().method()).toBe('GET');
    return route.fulfill({
      json: {
        ...scope,
        schema: 'caseproof-claim-candidates-v2',
        original_sha256: hash,
        segmentation_version: 'nl-fr-conservative-segments-v3',
        coverage: {
          scope: 'supported_docx_text_regions_only',
          status: 'text_scanned',
          text_coverage_complete: true,
          omitted_candidate_segments: 0,
          unscanned_parts: [],
          claim_semantics_assessed: false,
          factual_claim_recall_measured: false,
          claim_review_coverage_measured: false,
          candidate_count: 1,
        },
        candidates: [
          {
            claim_id: candidateId,
            text,
            start: 0,
            end: text.length,
            region: 'word/document.xml',
            region_sha256: 'c'.repeat(64),
            nearby_reference_ids: [],
            review_cues: [],
            reference_hint: 'detected',
            claim_classification: 'not_assessed',
            semantic_support: 'not_assessed',
            source_link_status: 'not_searched',
          },
        ],
        argument_pairs: [
          {
            candidate_id: candidateId,
            premise_end: premise.length,
            conclusion_start: premise.length + join.length,
            factual_reference_detected: false,
            legal_reference_detected: true,
            possible_condition_conflict: {
              source_text: article,
              source_sha256: 'd'.repeat(64),
              reference_id: 'law-' + 'e'.repeat(64),
            },
          },
        ],
      },
    });
  });
  await page.goto(
    `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en&view=coverage`,
  );
  const open = async () => {
    await page.getByRole('button', { name: 'Connect session' }).click();
    await page.getByRole('button', { name: 'Find passages to review' }).click();
    return page.getByRole('region', { name: 'Review individual assertions' });
  };
  const review = await open();
  await review.locator('summary').filter({ hasText: conclusion }).click();
  await expect(review.getByText(premise, { exact: true })).toBeVisible();
  await expect(
    review.getByText('No reference detected in this assertion'),
  ).toBeVisible();
  await expect(review.getByText(article)).toBeVisible();
  await expect(
    review.getByText(
      'Possible conflict with a notice condition in the cited text',
    ),
  ).toBeVisible();
  await review.getByText('Mark a missed assertion', { exact: true }).click();
  await review.getByLabel('Word passage').selectOption(candidateId);
  const field = review.getByLabel('Exact excerpt from the selected passage');
  await field.fill('Not in the draft');
  await review.getByRole('button', { name: 'Mark excerpt' }).click();
  await expect(
    review.getByText(
      'The exact excerpt must occur once in the selected passage.',
    ),
  ).toBeVisible();
  const excerpt = 'kennisgeving is verzonden';
  const full = review.getByLabel('Full selected passage');
  await expect(full).toHaveValue(text);
  await expect(full).not.toBeEditable();
  const useSelection = review.getByRole('button', {
    name: 'Use highlighted text',
  });
  await useSelection.click();
  await expect(
    review.getByText('Highlight text in the full passage first.'),
  ).toBeVisible();
  await full.evaluate((element, selection) => {
    const textarea = element as HTMLTextAreaElement;
    const start = textarea.value.indexOf(selection);
    textarea.focus();
    textarea.setSelectionRange(start, start + selection.length);
  }, excerpt);
  await useSelection.click();
  await expect(field).toHaveValue(excerpt);
  await review.getByRole('button', { name: 'Mark excerpt' }).click();
  await expect(review.getByText(excerpt, { exact: true })).toBeVisible();
  expect(requests).toBe(1);
  await page.reload();
  const reopened = await open();
  await expect(reopened.getByText(excerpt, { exact: true })).toHaveCount(0);
});

for (const scenario of [
  'partial',
  'nearby',
  'priority',
  'invalid cue',
  'invalid nearby',
  'wrong draft hash',
  'stale snapshot',
] as const) {
  test(`pleading coverage is explicit and fails closed: ${scenario}`, async ({
    page,
  }) => {
    let calls = 0;
    const hasNearby = scenario === 'nearby' || scenario === 'invalid nearby';
    const ordinary = 'De map wordt overgemaakt.';
    const texts =
      scenario === 'priority' ? [ordinary, bare, cited] : [bare, cited];
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (route) =>
      route.fulfill({ json: report }),
    );
    await page.route('**/claim-candidates?*', (route) => {
      calls += 1;
      expect(route.request().method()).toBe('GET');
      expect(
        new URL(route.request().url()).searchParams.get('snapshot_hash'),
      ).toBe(snapshot);
      if (scenario === 'stale snapshot')
        return route.fulfill({
          status: 409,
          json: { detail: 'draft superseded' },
        });
      return route.fulfill({
        json: {
          ...scope,
          schema: 'caseproof-claim-candidates-v2',
          original_sha256:
            scenario === 'wrong draft hash' ? 'f'.repeat(64) : hash,
          segmentation_version: 'nl-fr-conservative-segments-v3',
          coverage: {
            scope: 'supported_docx_text_regions_only',
            status: 'partial',
            text_coverage_complete: false,
            omitted_candidate_segments: 1,
            unscanned_parts: ['word/customStory.xml'],
            claim_semantics_assessed: false,
            factual_claim_recall_measured: false,
            claim_review_coverage_measured: false,
            candidate_count: texts.length,
          },
          candidates: texts.map((text, i) => ({
            review_cues:
              i === 0 && scenario === 'invalid cue'
                ? ['verified']
                : text === bare && scenario === 'priority'
                  ? ['legal_effect']
                  : [],
            claim_id: 'claim-' + String(i).repeat(24),
            text,
            start: texts
              .slice(0, i)
              .reduce((sum, passage) => sum + passage.length + 1, 0),
            end:
              texts
                .slice(0, i)
                .reduce((sum, passage) => sum + passage.length + 1, 0) +
              text.length,
            region: 'word/document.xml',
            region_sha256:
              i === 1 && scenario === 'invalid nearby'
                ? 'd'.repeat(64)
                : 'c'.repeat(64),
            nearby_reference_ids:
              i === 0 && hasNearby ? ['claim-' + '1'.repeat(24)] : [],
            reference_hint: text === cited ? 'detected' : 'not_detected',
            claim_classification: 'not_assessed',
            semantic_support: 'not_assessed',
            source_link_status: 'not_searched',
          })),
        },
      });
    });
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en&view=coverage`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const coverage = page.getByRole('region', { name: 'Pleading coverage' });
    const run = coverage.getByRole('button', {
      name: 'Find passages to review',
    });
    await expect(run).toBeVisible();
    expect(calls).toBe(0);
    await run.click();
    if (
      scenario === 'partial' ||
      scenario === 'nearby' ||
      scenario === 'priority'
    ) {
      await expect(coverage.getByText(bare, { exact: true })).toBeVisible();
      await expect(
        coverage
          .getByText('Main text · Assertion support not assessed', {
            exact: true,
          })
          .first(),
      ).toBeVisible();
      await expect(
        coverage.getByText('Scan incomplete.', { exact: false }),
      ).toBeVisible();
      await expect(
        coverage.getByText('Passages not returned: 1'),
      ).toBeVisible();
      if (scenario === 'priority') {
        await expect(
          coverage.getByText('Possible legal conclusion'),
        ).toBeVisible();
        await expect(
          coverage.getByText('These cues are based on wording', {
            exact: false,
          }),
        ).toBeVisible();
        await expect(coverage.locator('ol > li').nth(0)).toContainText(bare);
        await expect(coverage.locator('ol > li').nth(1)).toContainText(
          ordinary,
        );
      }
      if (scenario === 'nearby') {
        await expect(
          coverage.getByText(cited, { exact: true }),
        ).not.toBeVisible();
        await coverage
          .getByText('Nearby reference context', { exact: false })
          .click();
        await expect(coverage.getByText(cited, { exact: true })).toBeVisible();
        await expect(coverage.getByText('Following passage')).toBeVisible();
        await expect(
          coverage.getByText('CaseProof has not established', { exact: false }),
        ).toBeVisible();
      } else {
        await expect(coverage.getByText(cited, { exact: true })).toHaveCount(0);
      }
    } else {
      await expect(
        coverage.getByText('This draft could not be scanned.', {
          exact: false,
        }),
      ).toBeVisible();
      await expect(coverage.getByText(bare, { exact: true })).toHaveCount(0);
    }
    expect(calls).toBe(1);
  });
}

for (const scenario of [
  'stale',
  'original',
  'original mobile',
  'wrong digest',
  'stale preview',
  'wrong preview version',
  'wrong preview cue',
  'selected phrase',
] as const) {
  test(`on-demand exhibit leads: ${scenario}`, async ({ page }) => {
    if (scenario === 'original mobile')
      await page.setViewportSize({ width: 390, height: 844 });
    const claimId = 'claim-' + '3'.repeat(24);
    const phrase =
      'De leverancier heeft de documenten aan de vervoerder gegeven';
    const manual = scenario === 'selected phrase';
    const text = manual
      ? `📎 ${phrase}.`
      : 'Het contract CT-2026-041 werd ondertekend.';
    const phraseSpan = [2, 2 + phrase.length];
    const pdf =
      scenario === 'stale'
        ? null
        : await readFile(
            'tests/viewer-comparison/generated/fixtures/mixed.pdf',
          );
    const digest = pdf ? createHash('sha256').update(pdf).digest('hex') : '';
    const candidate = manual
      ? `${phrase}.`
      : 'Het contract CT-2026-041 werd ter ondertekening verzonden.';
    const pageTextHash = 'f'.repeat(64);
    const start = 10;
    const selection = {
      snapshot_hash: snapshot,
      version_id: 'exhibit-1',
      pdf_page: 2,
      page_text_sha256: pageTextHash,
      start,
      end: start + Array.from(candidate).length,
      ...(manual ? { claim_phrase: phraseSpan } : {}),
    };
    let previews = 0;
    let originalReads = 0;
    if (pdf) {
      await page.route('**/exhibit-passages/preview', (route) => {
        previews++;
        const request = route.request();
        expect(request.method()).toBe('POST');
        expect(request.url()).toContain(claimId);
        expect(request.headers()['if-match']).toBe(`snapshot_id:${snapshot}`);
        expect(request.postDataJSON()).toEqual(selection);
        if (scenario === 'stale preview')
          return route.fulfill({ status: 412, json: { detail: 'superseded' } });
        return route.fulfill({
          json: {
            ...scope,
            ...selection,
            schema: 'caseproof-claim-exhibit-preview-v1',
            version_id:
              scenario === 'wrong preview version' ? 'exhibit-2' : 'exhibit-1',
            draft_sha256: hash,
            claim_id: claimId,
            original_sha256: digest,
            fingerprint: 'd'.repeat(64),
            excerpt: candidate,
            milestone_gap:
              scenario === 'wrong preview cue'
                ? 'payment_not_shown'
                : manual
                  ? null
                  : 'signature_not_shown',
            review_recorded: false,
          },
        });
      });
      await page.route('**/sources/exhibit-1/original?*', (route) => {
        expect(previews).toBe(1);
        originalReads++;
        expect(
          new URL(route.request().url()).searchParams.get('snapshot_hash'),
        ).toBe(snapshot);
        return route.fulfill({
          body: pdf,
          contentType: 'application/octet-stream',
          headers: {
            'X-CaseProof-Snapshot': snapshot,
            'X-CaseProof-Original-SHA256':
              scenario === 'wrong digest' ? 'd'.repeat(64) : digest,
          },
        });
      });
    }
    let searches = 0;
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (route) =>
      route.fulfill({ json: report }),
    );
    await page.route('**/claim-candidates?*', (route) =>
      route.fulfill({
        json: {
          ...scope,
          schema: 'caseproof-claim-candidates-v2',
          original_sha256: hash,
          segmentation_version: 'nl-fr-conservative-segments-v3',
          coverage: {
            scope: 'supported_docx_text_regions_only',
            status: 'text_scanned',
            text_coverage_complete: true,
            omitted_candidate_segments: 0,
            unscanned_parts: [],
            claim_semantics_assessed: false,
            factual_claim_recall_measured: false,
            claim_review_coverage_measured: false,
            candidate_count: 1,
          },
          candidates: [
            {
              claim_id: claimId,
              text,
              start: 0,
              end: Array.from(text).length,
              region: 'word/document.xml',
              region_sha256: 'c'.repeat(64),
              nearby_reference_ids: [],
              review_cues: [],
              reference_hint: 'not_detected',
              claim_classification: 'not_assessed',
              semantic_support: 'not_assessed',
              source_link_status: 'not_searched',
            },
          ],
        },
      }),
    );
    await page.route('**/exhibit-passages?*', (route) => {
      searches++;
      expect(
        new URL(route.request().url()).searchParams.get('snapshot_hash'),
      ).toBe(snapshot);
      expect(route.request().url()).toContain(claimId);
      const params = new URL(route.request().url()).searchParams;
      if (manual) {
        expect(params.has('claim_phrase_start')).toBe(searches > 1);
        if (searches === 1)
          return route.fulfill({
            json: {
              schema: 'caseproof-claim-exhibit-leads-v1',
              snapshot_hash: snapshot,
              claim_id: claimId,
              status: 'needs_search_identifier',
              partial: true,
              leads: [],
            },
          });
        expect(params.get('claim_phrase_start')).toBe(String(phraseSpan[0]));
        expect(params.get('claim_phrase_end')).toBe(String(phraseSpan[1]));
        expect(params.size).toBe(3);
      }
      if (pdf)
        return route.fulfill({
          json: {
            schema: 'caseproof-claim-exhibit-leads-v1',
            snapshot_hash: snapshot,
            claim_id: claimId,
            ...(manual ? { claim_phrase: phraseSpan } : {}),
            status: 'candidates',
            partial: false,
            leads: [
              {
                version_id: 'exhibit-1',
                original_sha256: digest,
                pdf_page: 2,
                page_text_sha256: pageTextHash,
                start,
                end: selection.end,
                source_byte_length: pdf.length,
                source_filename: 'Supplier contract.pdf',
                milestone_gap: manual ? null : 'signature_not_shown',
                excerpt: candidate,
              },
            ],
          },
        });
      return route.fulfill({
        status: 412,
        json: { detail: 'source snapshot changed' },
      });
    });
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en&view=coverage`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    await page.getByRole('button', { name: 'Find passages to review' }).click();
    await expect(page.getByText(text, { exact: true })).toBeVisible();
    expect(searches).toBe(0);
    await page.getByRole('button', { name: 'Search exhibit passages' }).click();
    if (pdf) {
      if (manual) {
        const field = page.getByRole('textbox', {
          name: 'Select an exact phrase from the conclusion below.',
        });
        await expect(field).toBeVisible();
        await page
          .getByRole('button', { name: 'Search selected phrase' })
          .click();
        await expect(
          page.getByText('Select 5 or more complete words', { exact: false }),
        ).toBeVisible();
        expect(searches).toBe(1);
        await field.evaluate((el: HTMLTextAreaElement) =>
          el.setSelectionRange(3, el.value.length - 1),
        );
        await page
          .getByRole('button', { name: 'Search selected phrase' })
          .click();
      }
      await expect(page.getByText(candidate, { exact: true })).toBeVisible();
      const cue = page.getByText(
        'This passage shows that the contract was sent for signature, not that it was signed. Check for later evidence.',
      );
      if (manual) await expect(cue).toHaveCount(0);
      else await expect(cue).toBeVisible();
      expect(originalReads).toBe(0);
      expect(previews).toBe(0);
      await page
        .getByRole('button', {
          name: 'Open PDF page 2 · Supplier contract.pdf',
        })
        .click();
      const canvas = page.locator('canvas[aria-label="Open PDF page"]');
      if (scenario === 'original' || scenario === 'original mobile' || manual) {
        await expect(canvas).toBeVisible();
        if (!manual) await expect(cue).toBeVisible();
        const comparison = page.getByRole('region', {
          name: 'Compare the assertion and the evidence',
        });
        await expect(comparison.getByText(text, { exact: true })).toBeVisible();
        await expect(
          comparison.getByText(candidate, { exact: true }),
        ).toBeVisible();
        await expect(
          comparison.getByRole('heading', { name: 'Original PDF page 2' }),
        ).toBeVisible();
        await expect(
          comparison.getByText(
            'Inspection only. No review decision has been recorded.',
          ),
        ).toBeVisible();
        const columns = await comparison
          .locator('.claim-exhibit-comparison-grid')
          .evaluate(
            (element) =>
              getComputedStyle(element).gridTemplateColumns.split(' ').length,
          );
        if (scenario === 'original mobile') expect(columns).toBe(1);
      } else {
        await expect(
          page.getByText(
            'Could not open this evidence. If the dossier changed, rerun verification.',
          ),
        ).toBeVisible();
        await expect(canvas).toBeHidden();
        await expect(cue).toBeHidden();
      }
      expect(previews).toBe(1);
      expect(originalReads).toBe(
        scenario === 'stale preview' ||
          scenario === 'wrong preview version' ||
          scenario === 'wrong preview cue'
          ? 0
          : 1,
      );
      expect(searches).toBe(manual ? 2 : 1);
      return;
    }

    await expect(
      page.getByText(
        'Could not open this evidence. If the dossier changed, rerun verification.',
      ),
    ).toBeVisible();
    await expect(
      page.getByRole('button', { name: 'Open PDF page' }),
    ).toHaveCount(0);
    expect(searches).toBe(1);
  });
}

test('grouped references remain visible and no upload is labelled undetected', async ({
  page,
}) => {
  const text = 'Pièces 1 à 3, 8 et 9';
  await page.addInitScript(() => {
    window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
  });
  await page.route('**/dossier?*', (route) =>
    route.fulfill({
      json: {
        ...report,
        coverage: {
          exhibit_reconciliation: {
            schema: 'caseproof-exhibit-reconciliation-v1',
            main_body_scanned: true,
            inventory_readable: false,
            bindings_available: false,
            detected_labels: 1,
            detected_inventory_entries: null,
            uploaded_exhibits: 5,
            omitted_rows: 0,
            rows: [],
            grouped_citations: {
              count: 1,
              previews: [
                { part: 'word/footnotes.xml', start: 4, text, clipped: false },
              ],
            },
          },
        },
      },
    }),
  );
  await page.goto(
    `/workspace/matters/${caseId}/briefs/${brief}?snapshot=${snapshot}&lang=en&view=coverage`,
  );
  await page.getByRole('button', { name: 'Connect session' }).click();
  await page.getByText('Exhibit reconciliation', { exact: true }).click();
  await expect(page.getByText(text, { exact: true })).toBeVisible();
  await expect(
    page.getByText(/possible grouped citations need manual review/),
  ).toBeVisible();
  await expect(
    page.getByText(/^Upload not detected in the scanned pleading:/),
  ).toHaveCount(0);
});
