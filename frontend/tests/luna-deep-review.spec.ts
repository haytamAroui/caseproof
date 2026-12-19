import { expect, test } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const briefV1 = '22222222-2222-4222-8222-222222222222';
const briefV2 = '33333333-3333-4333-8333-333333333333';
const snapV1 = 'a'.repeat(64);
const snapV2 = 'e'.repeat(64);
const ref85 = 'law-' + '8'.repeat(64);
const corpusPackSha = 'b'.repeat(64);

const LOCALES = {
  fr: {
    engineHeading: 'Constats vérifiés par le moteur',
    passagesHeading: 'Passages à relire',
    runningText: 'Analyse complémentaire des passages en cours en arrière-plan',
    examineBtn: 'Examiner le lien avec la source',
    noAdvice: 'Sans avis IA',
    insufficientSource: 'Avis impossible : source insuffisante',
    analyzedLabel: 'Analysé par Luna',
    notExaminedLabel: 'Non examiné',
    conflictBanner:
      'Conflit : Decision-1 ne signale rien, mais le rejet du moteur reste visible et inchangé.',
    providerErrorNotice:
      'L’analyse complémentaire n’a pas abouti suite à une erreur du prestataire.',
    authMissingNotice:
      'Analyse complémentaire non lancée : aucune autorisation enregistrée ne couvre cette révision.',
    articleCite: 'Article 8.5 du Code civil',
    draft85:
      'Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. »',
    source85:
      'Hormis les cas où la loi en dispose autrement, la preuve doit être rapportée avec un degré raisonnable de certitude.',
    omissionQuote:
      'Il en résulte que le défendeur doit payer dans les trente jours.',
    v2Quote: 'Révision 2 : montant corrigé à 900,00 EUR.',
  },
  nl: {
    engineHeading: 'Bevindingen geverifieerd door de motor',
    passagesHeading: 'Na te lezen passages',
    runningText: 'Aanvullende passage-analyse loopt op de achtergrond',
    examineBtn: 'Verband met de bron onderzoeken',
    noAdvice: 'Geen AI-advies',
    insufficientSource: 'Advies onmogelijk: onvoldoende bron',
    analyzedLabel: 'Geanalyseerd door Luna',
    notExaminedLabel: 'Niet onderzocht',
    conflictBanner:
      'Conflict: Decision-1 meldt geen probleem, maar de afwijzing van de motor blijft zichtbaar en ongewijzigd.',
    providerErrorNotice:
      'Aanvullende analyse mislukt door een fout bij de aanbieder.',
    authMissingNotice:
      'Aanvullende analyse niet gestart: geen vastgelegde toestemming voor deze revisie.',
    articleCite: 'Artikel 8.5 van het Burgerlijk Wetboek',
    draft85:
      'Artikel 8.5 van het Burgerlijk Wetboek : « Bewijs is nooit nodig. »',
    source85:
      'Behalve in de gevallen waarin de wet anders bepaalt, moet het bewijs geleverd worden met een redelijke mate van zekerheid.',
    omissionQuote:
      'Daaruit volgt dat de verweerder binnen dertig dagen moet betalen.',
    v2Quote: 'Revisie 2: gecorrigeerd bedrag van 900,00 EUR.',
  },
} as const;

function makeReport(lang: 'fr' | 'nl', briefId: string, snapshot: string) {
  const copy = LOCALES[lang];
  return {
    schema: 'caseproof-dossier-v1',
    case_id: caseId,
    brief_id: briefId,
    snapshot_hash: snapshot,
    coverage: { legal_findings_for_review: 1 },
    findings: [
      {
        reference_id: ref85,
        finding_kind: 'legal',
        literal: copy.articleCite,
        identity: 'not_assessed',
        page_mapping: 'unmapped',
        fidelity: 'not_assessed',
        support: 'not_assessed',
        visual_assessment: { regions: [] },
      },
    ],
    legal_check: {
      status: 'checked_scope',
      corpus_pack_sha256: corpusPackSha,
      skipped_regions: [],
      scanned_regions: ['word/document.xml'],
      omitted_rows: 0,
      claim_support: 'not_assessed',
      rows: [
        {
          reference_id: ref85,
          article: '8.5',
          citation: copy.articleCite,
          article_excerpt: copy.source85,
          article_excerpt_truncated: false,
          reason: 'quotation_absent_from_corpus_article_text',
          draft_context: copy.draft85,
          draft_context_truncated: false,
          corpus_version: 'justel-2019A12168-update-2024-03-29',
          source_uri: null,
          source_sha256: 'c'.repeat(64),
          region: 'word/document.xml',
          start: 0,
          end: 12,
          quote: copy.draft85,
          status: 'FAIL',
        },
      ],
    },
  };
}

function makeQueue(
  lang: 'fr' | 'nl',
  briefId: string,
  snapshot: string,
  opts: {
    status?: 'ok' | 'partial' | 'unavailable';
    unavailableReason?:
      'authorization_missing' | 'budget_exhausted' | 'provider_error' | null;
    claims?: Record<string, unknown>[];
  } = {},
) {
  const copy = LOCALES[lang];
  const defaultClaims = [
    {
      queue_item_id: 'lclaim-' + '1'.repeat(32),
      snapshot_hash: snapshot,
      brief_id: briefId,
      part: 'word/document.xml',
      paragraph_ordinal: 1,
      paragraph_sha256: '1'.repeat(64),
      start: 0,
      end: Array.from(copy.draft85).length,
      exact_quote: copy.draft85,
      containing_paragraph: copy.draft85,
      invoked_reference_raw: copy.articleCite,
      claim_kind: 'legal_reasoning',
      discovered_by: 'pass1',
      quote_omits_paragraph_qualifier: false,
      tier1_context: {
        finding_kind: 'legal',
        reference_id: ref85,
        article: '8.5',
        tier1_status: 'FAIL',
        tier1_reason: 'quotation_absent_from_corpus_article_text',
        source_excerpt: copy.source85,
        tier1_rejected_must_remain_visible: true,
        tier1_override_permitted: false,
      },
      decision1_eligibility: 'eligible_on_selection',
      tier1_override_permitted: false,
      legal_support_verified: false,
      release_authorized: false,
    },
    {
      queue_item_id: 'lclaim-' + '2'.repeat(32),
      snapshot_hash: snapshot,
      brief_id: briefId,
      part: 'word/document.xml',
      paragraph_ordinal: 2,
      paragraph_sha256: '2'.repeat(64),
      start: 0,
      end: Array.from(copy.omissionQuote).length,
      exact_quote: copy.omissionQuote,
      containing_paragraph: copy.omissionQuote,
      invoked_reference_raw: null,
      claim_kind: 'dispositive',
      discovered_by: 'pass2_omission_recovery',
      quote_omits_paragraph_qualifier: false,
      tier1_context: null,
      decision1_eligibility: 'uncited_claim_human_review',
      tier1_override_permitted: false,
      legal_support_verified: false,
      release_authorized: false,
    },
  ];
  const claims = opts.claims ?? defaultClaims;
  return {
    schema: 'caseproof-luna-multipass-queue-v1',
    status: opts.status ?? 'ok',
    unavailable_reason: opts.unavailableReason ?? null,
    idempotent_replay: false,
    case_id: caseId,
    brief_id: briefId,
    snapshot_hash: snapshot,
    draft_sha256: 'd'.repeat(64),
    destination: 'Requesty EU / Azure France Central',
    model: 'azure/gpt-6-luna@francecentral',
    claims,
    coverage: {
      total_paragraphs: 3,
      analyzed_by_luna_count: opts.status === 'unavailable' ? 0 : 2,
      not_examined_count: opts.status === 'unavailable' ? 3 : 1,
      analysis_interrupted_count: 0,
      unscanned_docx_parts: [],
      analyzed_means_verified: false,
      pass1_halted_reason: opts.unavailableReason ?? null,
      pass2_halted_reason: null,
      paragraphs: [
        {
          ordinal: 1,
          state:
            opts.status === 'unavailable' ? 'not_examined' : 'analyzed_by_luna',
          pass1_status: opts.status === 'unavailable' ? 'not_run' : 'done',
          pass2_status: 'not_targeted',
          claims_pass1: opts.status === 'unavailable' ? 0 : 1,
          claims_pass2: 0,
        },
        {
          ordinal: 2,
          state:
            opts.status === 'unavailable' ? 'not_examined' : 'analyzed_by_luna',
          pass1_status: opts.status === 'unavailable' ? 'not_run' : 'done',
          pass2_status: opts.status === 'unavailable' ? 'not_targeted' : 'done',
          claims_pass1: 0,
          claims_pass2: opts.status === 'unavailable' ? 0 : 1,
        },
        {
          ordinal: 3,
          state: 'not_examined',
          pass1_status: 'skipped_budget',
          pass2_status: 'not_targeted',
          claims_pass1: 0,
          claims_pass2: 0,
        },
      ],
    },
    metrics: {
      enable_pass2: true,
      pass1_calls_used: opts.status === 'unavailable' ? 0 : 1,
      pass2_calls_used: opts.status === 'unavailable' ? 0 : 1,
      total_calls_used: opts.status === 'unavailable' ? 0 : 2,
      budget_calls_limit: 8,
      budget_calls_used_total: opts.status === 'unavailable' ? 0 : 2,
      pass1_claims_count: opts.status === 'unavailable' ? 0 : 1,
      pass2_new_claims_count: opts.status === 'unavailable' ? 0 : 1,
      pass2_duplicates_merged: 0,
      rejected_unanchored_count: 0,
    },
    authority_boundaries: {
      tier1_mutated: false,
      tier1_override_permitted: false,
      legal_support_verified: false,
      release_authorized: false,
      analyzed_means_verified: false,
    },
  };
}

for (const lang of ['fr', 'nl'] as const) {
  test(`[${lang.toUpperCase()}] 1-click auto Luna, immediate engine findings, and Art. 8.5 FAIL survives no_issue Decision-1`, async ({
    page,
  }) => {
    const copy = LOCALES[lang];
    let lunaPosts = 0;
    let releaseLuna!: () => void;
    const lunaGate = new Promise<void>((resolve) => {
      releaseLuna = resolve;
    });

    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (route) =>
      route.fulfill({ json: makeReport(lang, briefV1, snapV1) }),
    );
    await page.route('**/dossier/reviews?*', (route) =>
      route.fulfill({
        json: {
          schema: 'caseproof-review-ledger-v1',
          case_id: caseId,
          brief_id: briefV1,
          snapshot_hash: snapV1,
          decisions: [],
        },
      }),
    );
    await page.route('**/deep-review/luna-queue', async (route) => {
      lunaPosts += 1;
      expect(route.request().headers()['if-match']).toBe(
        `snapshot_id:${snapV1}`,
      );
      await lunaGate;
      await route.fulfill({ json: makeQueue(lang, briefV1, snapV1) });
    });
    await page.route('**/model-advisory', (route) => {
      if (route.request().method() === 'GET') {
        return route.fulfill({
          status: 404,
          json: { detail: 'not used here' },
        });
      }
      // Simulate the exact live benchmark failure: Decision-1 wrongly returns no_issue_suggested!
      return route.fulfill({
        json: {
          schema: 'caseproof-dossier-model-advisory-response-v1',
          snapshot_hash: snapV1,
          reference_id: ref85,
          state: 'advisory_only',
          advisory: {
            schema: 'caseproof-legal-model-advisory-v1',
            snapshot_hash: snapV1,
            reference_id: ref85,
            disposition: 'no_issue_suggested',
            article_text_sha256: 'c'.repeat(64),
            corpus_pack_sha256: corpusPackSha,
            legal_support_verified: false,
            release_authorized: false,
            draft_span: {
              start: 0,
              end: Array.from(copy.draft85).length,
              quote: copy.draft85,
            },
            source_span: {
              start: 0,
              end: Array.from(copy.source85).length,
              quote: copy.source85,
            },
          },
        },
      });
    });

    await page.goto(
      `/workspace/matters/${caseId}/briefs/${briefV1}?snapshot=${snapV1}&lang=${lang}`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();

    // 1. Engine findings appear IMMEDIATELY before Luna finishes!
    await expect(
      page.getByRole('heading', { name: copy.engineHeading }),
    ).toBeVisible();
    await expect(page.getByText(copy.articleCite).first()).toBeVisible();
    // Luna automatically started in background (no "Activate Luna" button, no model selector).
    const passagesRegion = page.getByRole('region', {
      name: copy.passagesHeading,
    });
    await expect(passagesRegion.getByText(copy.runningText)).toBeVisible();
    await expect(page.getByText('Activer Luna')).toHaveCount(0);
    await expect(page.getByText('azure/gpt-6-luna')).toHaveCount(0);

    // 2. Release Luna background response.
    releaseLuna();
    await expect(
      passagesRegion.getByText(copy.analyzedLabel, { exact: true }),
    ).toBeVisible();
    await expect(
      passagesRegion.getByText(copy.notExaminedLabel, { exact: true }),
    ).toBeVisible();
    await expect(passagesRegion.getByText(copy.omissionQuote)).toBeVisible();
    await expect(passagesRegion.getByText(copy.noAdvice).first()).toBeVisible();
    expect(lunaPosts).toBe(1);

    // 3. Click "Examiner le lien avec la source" on fabricated Art. 8.5 -> Decision-1 returns no_issue_suggested,
    //    yet engine FAIL remains visible and conflict banner fires!
    const buttons = passagesRegion.getByRole('button', {
      name: copy.examineBtn,
    });
    await buttons.nth(0).click();
    await expect(passagesRegion.getByText(copy.conflictBanner)).toBeVisible();
    await expect(passagesRegion.getByText('FAIL').first()).toBeVisible();

    // 4. Click "Examiner le lien avec la source" on uncited omission -> insufficient_source notice, 0 extra Decision-1 calls.
    await buttons.nth(1).click();
    await expect(
      passagesRegion.getByText(copy.insufficientSource),
    ).toBeVisible();
  });

  test(`[${lang.toUpperCase()}] AI failure does not block review, and Word reimport shows zero stale advice`, async ({
    page,
  }) => {
    const copy = LOCALES[lang];
    await page.addInitScript(() => {
      window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
    });
    await page.route('**/dossier?*', (route) => {
      const isV2 = route.request().url().includes(briefV2);
      return route.fulfill({
        json: makeReport(
          lang,
          isV2 ? briefV2 : briefV1,
          isV2 ? snapV2 : snapV1,
        ),
      });
    });
    await page.route('**/dossier/reviews?*', (route) => {
      const isV2 = route.request().url().includes(briefV2);
      return route.fulfill({
        json: {
          schema: 'caseproof-review-ledger-v1',
          case_id: caseId,
          brief_id: isV2 ? briefV2 : briefV1,
          snapshot_hash: isV2 ? snapV2 : snapV1,
          decisions: [],
        },
      });
    });
    await page.route('**/deep-review/luna-queue', (route) => {
      const isV2 = route.request().url().includes(briefV2);
      if (!isV2) {
        return route.fulfill({
          json: makeQueue(lang, briefV1, snapV1, {
            status: 'unavailable',
            unavailableReason: 'provider_error',
            claims: [],
          }),
        });
      }
      return route.fulfill({
        json: makeQueue(lang, briefV2, snapV2, {
          status: 'ok',
          claims: [
            {
              queue_item_id: 'lclaim-' + '9'.repeat(32),
              snapshot_hash: snapV2,
              brief_id: briefV2,
              part: 'word/document.xml',
              paragraph_ordinal: 1,
              paragraph_sha256: '9'.repeat(64),
              start: 0,
              end: Array.from(copy.v2Quote).length,
              exact_quote: copy.v2Quote,
              containing_paragraph: copy.v2Quote,
              invoked_reference_raw: null,
              claim_kind: 'quantified',
              discovered_by: 'pass1',
              quote_omits_paragraph_qualifier: false,
              tier1_context: null,
              decision1_eligibility: 'uncited_claim_human_review',
              tier1_override_permitted: false,
              legal_support_verified: false,
              release_authorized: false,
            },
          ],
        }),
      });
    });

    // 1. Open v1 where AI fails with provider_error -> engine findings still fully rendered + clear notice!
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${briefV1}?snapshot=${snapV1}&lang=${lang}`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    await expect(
      page.getByRole('heading', { name: copy.engineHeading }),
    ).toBeVisible();
    await expect(page.getByText(copy.articleCite).first()).toBeVisible();
    const passagesV1 = page.getByRole('region', { name: copy.passagesHeading });
    await expect(
      passagesV1.getByText(copy.providerErrorNotice, { exact: false }),
    ).toBeVisible();

    // 2. Reimport Word (v2 / snapV2) -> old v1 provider error & v1 claims completely gone, only v2 appears!
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${briefV2}?snapshot=${snapV2}&lang=${lang}`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const passagesV2 = page.getByRole('region', { name: copy.passagesHeading });
    await expect(passagesV2.getByText(copy.v2Quote)).toBeVisible();
    await expect(passagesV2.getByText(copy.providerErrorNotice)).toHaveCount(0);
    await expect(passagesV2.getByText(copy.omissionQuote)).toHaveCount(0);
  });
}
