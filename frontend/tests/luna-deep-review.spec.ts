import { expect, test } from '@playwright/test';

const caseId = '11111111-1111-4111-8111-111111111111';
const briefV1 = '22222222-2222-4222-8222-222222222222';
const briefV2 = '33333333-3333-4333-8333-333333333333';
const snapV1 = 'a'.repeat(64);
const snapV2 = 'e'.repeat(64);
const ref85 = 'law-' + '8'.repeat(64);
const corpusPackSha = 'b'.repeat(64);
const draftHash = 'd'.repeat(64);
const policy = {
  terms_version: 'caseproof-requesty-eu-v1',
  destination: 'Requesty EU / Azure France Central',
};
const intakePath = `/workspace/matters/${caseId}/inventory`;
function consentPolicy(briefId = briefV1) {
  return {
    schema: 'caseproof-deep-review-consent-policy-v1',
    case_id: caseId,
    brief_id: briefId,
    ...policy,
  };
}
function consentReceipt(
  item: string | null,
  status: 'granted' | 'revoked' = 'granted',
) {
  return {
    schema: 'caseproof-deep-review-consent-v1',
    case_id: caseId,
    brief_id: briefV1,
    snapshot_hash: snapV1,
    ...policy,
    queue_item_id: item,
    status,
    expires_at:
      status === 'granted'
        ? new Date(Date.now() + 300_000).toISOString()
        : null,
  };
}

const LOCALES = {
  fr: {
    engineHeading: 'Constats vérifiés par le moteur',
    passagesHeading: 'Passages à relire',
    runningText: 'Analyse complémentaire des passages en cours en arrière-plan',
    examineBtn: 'Examiner le lien avec la source',
    noAdvice: 'Sans avis IA',
    insufficientSource: 'Avis impossible : source insuffisante',
    qualifierBlocked:
      'Avis non demandé : cet extrait omet une réserve ou une exception. Relisez le paragraphe entier.',
    qualifierQuote: 'Ce principe s’applique sans condition.',
    qualifierContext:
      ' Ce principe ne s’applique pas si une exception est prévue.',
    eligibleFilter: 'Éligibles Decision-1',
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
      'Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. » Donc la demande est fondée.',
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
    qualifierBlocked:
      'Geen advies gevraagd: dit fragment laat een voorbehoud of uitzondering weg. Lees de hele alinea na.',
    qualifierQuote: 'Dit beginsel geldt onvoorwaardelijk.',
    qualifierContext:
      ' Dit beginsel geldt niet als een uitzondering is voorzien.',
    eligibleFilter: 'Geschikt voor Decision-1',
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
      'Artikel 8.5 van het Burgerlijk Wetboek : « Bewijs is nooit nodig. » Daarom is de vordering gegrond.',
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
      dataset_scope: 'synthetic_fixture_not_authority',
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
      | 'authorization_missing'
      | 'budget_exhausted'
      | 'provider_error'
      | 'run_in_progress'
      | 'outcome_unknown'
      | null;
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
      discovered_by: 'pass1',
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
      unscanned_docx_parts: ['word/header1.xml'],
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
          pass2_status: 'not_targeted',
          claims_pass1: opts.status === 'unavailable' ? 0 : 1,
          claims_pass2: 0,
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
      pass2_calls_used: 0,
      total_calls_used: opts.status === 'unavailable' ? 0 : 2,
      budget_calls_limit: 8,
      budget_calls_used_total: opts.status === 'unavailable' ? 0 : 2,
      pass1_claims_count: opts.status === 'unavailable' ? 0 : 1,
      pass2_new_claims_count: 0,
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
    const grants: string[] = [];
    let revoked = false;
    await page.route('**/deep-review/consent-policy', (route) =>
      route.fulfill({ json: consentPolicy() }),
    );
    await page.route('**/deep-review/consent', (route) => {
      const body = route.request().postDataJSON() as {
        queue_item_id: string | null;
      };
      expect(route.request().headers()['if-match']).toBe(
        `snapshot_id:${snapV1}`,
      );
      expect(body).toEqual({ ...policy, queue_item_id: body.queue_item_id });
      if (route.request().method() === 'DELETE') {
        expect(body.queue_item_id).toBeNull();
        revoked = true;
        return route.fulfill({ json: consentReceipt(null, 'revoked') });
      }
      expect(body.queue_item_id).not.toBeNull();
      grants.push(body.queue_item_id!);
      return route.fulfill({ json: consentReceipt(body.queue_item_id) });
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
      expect(route.request().postDataJSON()).toEqual({ enable_pass2: true });
      expect(route.request().headers()['if-match']).toBe(
        `snapshot_id:${snapV1}`,
      );
      await lunaGate;
      const result = makeQueue(lang, briefV1, snapV1);
      const secondClaim = {
        ...result.claims[0],
        discovered_by: 'pass2_omission_recovery',
        queue_item_id: 'lclaim-' + '3'.repeat(32),
        paragraph_ordinal: 2,
        paragraph_sha256: '2'.repeat(64),
        containing_paragraph: copy.omissionQuote,
        exact_quote: copy.omissionQuote,
        end: Array.from(copy.omissionQuote).length,
      };
      const qualifiedClaim = {
        ...result.claims[0],
        queue_item_id: 'lclaim-' + '4'.repeat(32),
        paragraph_ordinal: 3,
        paragraph_sha256: '3'.repeat(64),
        exact_quote: copy.qualifierQuote,
        containing_paragraph: copy.qualifierQuote + copy.qualifierContext,
        end: Array.from(copy.qualifierQuote).length,
        quote_omits_paragraph_qualifier: true,
      };
      await route.fulfill({
        json: {
          ...result,
          claims: [...result.claims, secondClaim, qualifiedClaim],
          metrics: {
            ...result.metrics,
            pass1_claims_count: 3,
            pass2_calls_used: 1,
            pass2_new_claims_count: 1,
          },
          coverage: {
            ...result.coverage,
            total_paragraphs: 4,
            analyzed_by_luna_count: 3,
            paragraphs: [
              result.coverage.paragraphs[0],
              {
                ...result.coverage.paragraphs[1],
                pass2_status: 'done',
                claims_pass2: 1,
              },
              {
                ordinal: 3,
                state: 'analyzed_by_luna',
                pass1_status: 'done',
                pass2_status: 'not_targeted',
                claims_pass1: 1,
                claims_pass2: 0,
              },
              { ...result.coverage.paragraphs[2], ordinal: 4 },
            ],
          },
        },
      });
    });
    const received: string[] = [];
    await page.route('**/model-advisory', (route) => {
      if (route.request().method() === 'GET') {
        return route.fulfill({
          status: 404,
          json: { detail: 'not used here' },
        });
      }
      const id = route
        .request()
        .url()
        .match(
          /\/deep-review\/claims\/(lclaim-[a-f0-9]{32})\/model-advisory$/,
        )?.[1];
      expect(id).toBeTruthy();
      expect(grants).toContain(id);
      received.push(id!);
      expect(route.request().postDataJSON()).toEqual({});
      const draftQuote =
        id === 'lclaim-' + '3'.repeat(32) ? copy.omissionQuote : copy.draft85;
      // Simulate the exact live benchmark failure: Decision-1 wrongly returns no_issue_suggested!
      return route.fulfill({
        json: {
          schema: 'caseproof-selected-claim-advisory-v1',
          case_id: caseId,
          brief_id: briefV1,
          snapshot_hash: snapV1,
          queue_item_id: id,
          reference_id: ref85,
          source_kind: 'law',
          tier1_override_permitted: false,
          advisory: {
            schema: 'caseproof-dossier-model-advisory-response-v1',
            brief_id: briefV1,
            snapshot_hash: snapV1,
            reference_id: id,
            state: 'advisory_only',
            advisory: {
              schema: 'caseproof-legal-model-advisory-v1',
              snapshot_hash: snapV1,
              reference_id: id,
              disposition: 'no_issue_suggested',
              article_text_sha256: 'c'.repeat(64),
              corpus_pack_sha256: corpusPackSha,
              legal_support_verified: false,
              release_authorized: false,
              draft_span: {
                start: 0,
                end: Array.from(draftQuote).length,
                quote: draftQuote,
              },
              source_span: {
                start: 0,
                end: Array.from(copy.source85).length,
                quote: copy.source85,
              },
            },
          },
        },
      });
    });

    await page.goto(
      `/workspace/matters/${caseId}/briefs/${briefV1}?snapshot=${snapV1}&lang=${lang}`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();

    // 1. Engine findings appear IMMEDIATELY on Legal sources before Luna finishes!
    const legalTab = page.getByRole('tab', {
      name: lang === 'fr' ? /Sources juridiques/ : /Juridische bronnen/,
    });
    const aiTab = page.getByRole('tab', {
      name: lang === 'fr' ? /Revue IA/ : /AI-beoordeling/,
    });
    const reviewTab = page.getByRole('tab', {
      name: lang === 'fr' ? /Vérification/ : /Verificatie/,
    });
    await legalTab.click();
    await expect(
      page.getByRole('heading', { name: copy.engineHeading }),
    ).toBeVisible();
    await expect(page.getByText(copy.articleCite).first()).toBeVisible();
    await expect(
      page.getByText(
        lang === 'fr'
          ? 'Sources fictives de test. Il ne s’agit pas d’un corpus juridique officiel.'
          : 'Fictieve testbronnen. Dit is geen officiële juridische collectie.',
      ),
    ).toBeVisible();
    // Luna automatically started in background (no "Activate Luna" button, no model selector).
    await aiTab.click();
    const passagesRegion = page.getByRole('region', {
      name: copy.passagesHeading,
    });
    await expect(passagesRegion.getByText(copy.runningText)).toBeVisible();
    await expect(page.getByText('Activer Luna')).toHaveCount(0);
    await expect(page.getByText('azure/gpt-6-luna')).toHaveCount(0);

    // 2. Filtering on Verification tab does NOT abort or re-dispatch in-flight Luna!
    await reviewTab.click();
    const search = page.getByLabel(
      lang === 'fr'
        ? 'Filtrer les renvois (session en cours)'
        : 'Verwijzingen filteren (huidige sessie)',
    );
    await search.fill('x');
    await search.clear();
    await aiTab.click();
    releaseLuna();
    await expect(
      passagesRegion.getByText(copy.analyzedLabel, { exact: true }),
    ).toBeVisible();
    await expect(
      passagesRegion.getByText(copy.notExaminedLabel, { exact: true }),
    ).toBeVisible();
    await expect(
      passagesRegion.getByText(copy.omissionQuote).first(),
    ).toBeVisible();
    await expect(passagesRegion.getByText('word/header1.xml')).toBeVisible();
    await expect(passagesRegion.getByText(copy.noAdvice).first()).toBeVisible();
    expect(lunaPosts).toBe(1);
    // Review recovered claims directly, before any Decision-1 request.
    await passagesRegion
      .getByRole('button', {
        name: lang === 'fr' ? 'Omissions passe 2' : 'Omissies ronde 2',
      })
      .click();
    const recovered = passagesRegion
      .getByRole('listitem')
      .filter({ hasText: copy.omissionQuote });
    await expect(recovered).toHaveCount(1);
    await expect(recovered).toBeVisible();
    await expect(
      passagesRegion.getByRole('listitem').filter({ hasText: copy.draft85 }),
    ).toHaveCount(0);
    expect(received).toEqual([]);
    expect(grants).toEqual([]);
    await passagesRegion
      .getByRole('button', {
        name: lang === 'fr' ? 'Tous' : 'Alle',
        exact: true,
      })
      .click();
    // Even when Tier 1 has a source and the queue says the claim is eligible,
    // a truncated qualifier must not offer Decision-1 or request consent.
    const qualifiedCard = passagesRegion
      .getByRole('listitem')
      .filter({ hasText: copy.qualifierQuote });
    await expect(qualifiedCard.getByText(copy.qualifierBlocked)).toBeVisible();
    await expect(
      qualifiedCard.getByRole('button', { name: copy.examineBtn }),
    ).toHaveCount(0);
    await passagesRegion
      .getByRole('button', { name: copy.eligibleFilter })
      .click();
    await expect(qualifiedCard).toHaveCount(0);
    await passagesRegion
      .getByRole('button', {
        name: lang === 'fr' ? 'Tous' : 'Alle',
        exact: true,
      })
      .click();
    await expect(qualifiedCard).toBeVisible();
    expect(grants).toEqual([]);
    expect(received).toEqual([]);

    // 3. Click "Examiner le lien avec la source" on the inference attached to a fabricated Art. 8.5 quote -> Decision-1 returns no_issue_suggested,
    //    yet engine FAIL remains visible and conflict banner fires!
    const buttons = passagesRegion.getByRole('button', {
      name: copy.examineBtn,
    });
    await buttons.nth(0).click();
    await expect(passagesRegion.getByText(copy.conflictBanner)).toBeVisible();
    await expect(passagesRegion.getByText('FAIL').first()).toBeVisible();

    // 4. Click "Examiner le lien avec la source" on uncited omission -> insufficient_source notice, 0 extra Decision-1 calls.
    await expect(
      passagesRegion.getByText(copy.insufficientSource),
    ).toBeVisible();
    // Two distinct selections happen to cite the same law; the second action
    // must use the second claim ID, not reuse the first row's opinion.
    await expect(buttons).toHaveCount(2);
    await buttons.nth(1).click();
    await expect(passagesRegion.getByText(copy.conflictBanner)).toHaveCount(2);
    expect(received).toEqual([
      'lclaim-' + '1'.repeat(32),
      'lclaim-' + '3'.repeat(32),
    ]);
    expect(grants).toEqual(received);
    await expect(qualifiedCard.getByText(copy.qualifierBlocked)).toBeVisible();
    await passagesRegion
      .getByRole('button', {
        name:
          lang === 'fr'
            ? 'Retirer l’autorisation d’analyse'
            : 'Toestemming voor analyse intrekken',
      })
      .click();
    expect(revoked).toBe(true);
    await expect(passagesRegion.getByText(copy.conflictBanner)).toHaveCount(0);
    await legalTab.click();
    await expect(
      page.getByRole('heading', { name: copy.engineHeading }),
    ).toBeVisible();
  });

  test(`[${lang.toUpperCase()}] refresh retrieves saved progress; partial is not unavailable; an unknown outcome is not retried`, async ({
    page,
  }) => {
    const copy = LOCALES[lang];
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
    await page.route('**/deep-review/consent-policy', (route) =>
      route.fulfill({ json: consentPolicy() }),
    );
    let requests = 0;
    await page.route('**/deep-review/luna-queue', (route) => {
      requests++;
      const opts =
        requests === 1
          ? {
              status: 'unavailable' as const,
              unavailableReason: 'run_in_progress' as const,
              claims: [],
            }
          : requests === 2
            ? {
                status: 'partial' as const,
                unavailableReason: 'budget_exhausted' as const,
              }
            : {
                status: 'unavailable' as const,
                unavailableReason: 'outcome_unknown' as const,
                claims: [],
              };
      return route.fulfill({ json: makeQueue(lang, briefV1, snapV1, opts) });
    });
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${briefV1}?snapshot=${snapV1}&lang=${lang}&view=ai`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const region = page.getByRole('region', { name: copy.passagesHeading });
    const refresh = region.getByRole('button', {
      name: lang === 'fr' ? 'Actualiser le suivi' : 'Voortgang vernieuwen',
    });
    await expect(refresh).toBeVisible();
    await refresh.click();
    await expect(
      region.getByText(
        lang === 'fr'
          ? 'Analyse partielle.'
          : 'De analyse is gedeeltelijk afgerond.',
        { exact: false },
      ),
    ).toBeVisible();
    await expect(region.getByText(copy.omissionQuote)).toBeVisible();
    await page.reload();
    await page.getByRole('button', { name: 'Connect session' }).click();
    await expect(
      region.getByText(
        lang === 'fr'
          ? 'Aucun nouvel appel automatique ne sera envoyé.'
          : 'Er wordt niet automatisch een nieuw verzoek verstuurd.',
        { exact: false },
      ),
    ).toBeVisible();
    await expect(refresh).toHaveCount(0);
    await expect(region.getByText(copy.omissionQuote)).toHaveCount(0);
    expect(requests).toBe(3);
  });

  for (const mode of [
    'grant',
    'engine-only',
    'changed-draft',
    'uncertain-receipt',
    'expired-receipt',
    'expires-during-review',
    'revoke-in-flight',
    'revoke-lost',
  ] as const) {
    test(`[${lang.toUpperCase()}] Verify records human consent only for the disclosed Word revision (${mode})`, async ({
      page,
    }) => {
      const copy = LOCALES[lang];
      let checked = false,
        granted = false,
        providerStubDispatches = 0;
      let regranting = false;
      let revoked = false;
      let releaseRevoke!: () => void;
      const revokeGate = new Promise<void>((resolve) => {
        releaseRevoke = resolve;
      });
      let releaseRun!: () => void;
      const runGate = new Promise<void>((resolve) => {
        releaseRun = resolve;
      });
      const expectsRun =
        mode === 'grant' ||
        mode === 'expires-during-review' ||
        mode === 'revoke-in-flight' ||
        mode === 'revoke-lost';
      const snapshotReport = {
        ...makeReport(lang, briefV1, snapV1),
        sources: [
          {
            role: 'draft',
            version_id: briefV1,
            sha256: mode === 'changed-draft' ? '0'.repeat(64) : draftHash,
            filename: 'Draft.docx',
          },
        ],
      };
      await page.addInitScript(() => {
        window.caseproofSession = { getBearer: async () => 'synthetic-owner' };
      });
      await page.route(`**/intake/matters/${caseId}`, (route) =>
        route.fulfill({
          json: {
            schema: 'caseproof-workspace-intake-v1',
            case_id: caseId,
            brief_id: briefV1,
            bundle_signature: 'b'.repeat(64),
            readback_complete: true,
            inventory_complete: true,
            confirmation_id: '44444444-4444-4444-8444-444444444444',
            entries: [],
            sources: (
              [
                [
                  'draft',
                  'Draft.docx',
                  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                ],
                ['inventory', 'Inventory.txt', 'text/plain'],
                ['exhibit', 'Exhibit.pdf', 'application/pdf'],
                ['exhibit', 'Scan.pdf', 'application/pdf'],
              ] as const
            ).map(([role, filename, media_type], index) => {
              const id =
                index === 0
                  ? briefV1
                  : `${(index + 5).toString().repeat(8)}-1111-4111-8111-111111111111`;
              return {
                role,
                filename,
                media_type,
                version_id: id,
                document_id: id,
                sha256: draftHash,
                processing: 'preserved',
                readback: 'verified',
                byte_length: 120,
                page_count: index > 1 ? 1 : null,
              };
            }),
          },
        }),
      );
      await page.route('**/deep-review/consent-policy', (route) =>
        route.fulfill({ json: consentPolicy() }),
      );
      await page.route('**/dossier/checks', (route) => {
        checked = true;
        expect(granted).toBe(false);
        return route.fulfill({ json: snapshotReport });
      });
      await page.route('**/dossier?*', (route) =>
        route.fulfill({ json: snapshotReport }),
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
      await page.route('**/deep-review/consent', async (route) => {
        expect(checked).toBe(true);
        expect(route.request().headers()['if-match']).toBe(
          `snapshot_id:${snapV1}`,
        );
        expect(route.request().postDataJSON()).toEqual({
          ...policy,
          queue_item_id: null,
        });
        if (route.request().method() === 'DELETE') {
          revoked = true;
          if (mode === 'revoke-in-flight' || mode === 'revoke-lost') {
            await revokeGate;
            if (mode === 'revoke-lost') {
              return route.fulfill({
                status: 503,
                json: { detail: 'synthetic lost receipt' },
              });
            }
          }
          return route.fulfill({ json: consentReceipt(null, 'revoked') });
        }
        expect(
          regranting ||
            expectsRun ||
            mode === 'uncertain-receipt' ||
            mode === 'expired-receipt',
        ).toBe(true);
        granted = true;
        const receipt = consentReceipt(null);
        return route.fulfill({
          json:
            !regranting && mode === 'uncertain-receipt'
              ? { ...receipt, snapshot_hash: snapV2 }
              : !regranting && mode === 'expired-receipt'
                ? {
                    ...receipt,
                    expires_at: new Date(Date.now() - 10_000).toISOString(),
                  }
                : receipt,
        });
      });
      await page.route('**/deep-review/luna-queue', async (route) => {
        expect(checked).toBe(true);
        expect(regranting || expectsRun).toBe(true);
        expect(granted).toBe(true);
        if (granted) providerStubDispatches++;
        if (mode === 'revoke-in-flight') await runGate;
        return route
          .fulfill({
            json: granted
              ? makeQueue(lang, briefV1, snapV1)
              : makeQueue(lang, briefV1, snapV1, {
                  status: 'unavailable',
                  unavailableReason: 'authorization_missing',
                  claims: [],
                }),
          })
          .catch((err) => {
            if (!revoked) throw err;
          });
      });
      if (mode === 'expires-during-review') await page.clock.install();
      await page.goto(`${intakePath}?lang=${lang}`);
      await page.getByRole('button', { name: 'Connect session' }).click();
      const names =
        lang === 'fr'
          ? ['Vérifier le dossier', 'Vérifier avec le moteur uniquement']
          : ['Dossier verifiëren', 'Alleen met de engine verifiëren'];
      const button = page.getByRole('button', {
        name: names[mode === 'engine-only' ? 1 : 0]!,
        exact: true,
      });
      await expect(
        page.getByText(policy.destination, { exact: true }),
      ).toBeVisible();
      expect(checked).toBe(false);
      expect(granted).toBe(false);
      expect(providerStubDispatches).toBe(0);
      await button.click();
      await page
        .getByRole('tab', {
          name: lang === 'fr' ? /Sources juridiques/ : /Juridische bronnen/,
        })
        .click();
      await expect(
        page.getByRole('heading', { name: copy.engineHeading }),
      ).toBeVisible();
      if (expectsRun) {
        await page
          .getByRole('tab', {
            name: lang === 'fr' ? /Revue IA/ : /AI-beoordeling/,
          })
          .click();
      }
      const region = page.getByRole('region', { name: copy.passagesHeading });
      if (mode === 'revoke-in-flight' || mode === 'revoke-lost') {
        if (mode === 'revoke-in-flight')
          await expect(
            region.getByText(copy.runningText, { exact: false }),
          ).toBeVisible();
        await region
          .getByRole('button', {
            name:
              lang === 'fr'
                ? 'Retirer l’autorisation d’analyse'
                : 'Toestemming voor analyse intrekken',
          })
          .click();
        await expect.poll(() => revoked).toBe(true);
        // Navigation must not cancel the user's DELETE or erase the pending fence.
        await page.goBack();
        await expect(
          page.getByRole('button', { name: names[0]!, exact: true }),
        ).toBeVisible();
        await page.goForward();
        await expect(
          region.getByText(
            lang === 'fr'
              ? /Retrait de l’autorisation en cours/
              : /Toestemming wordt ingetrokken/,
          ),
        ).toBeVisible();
        expect(providerStubDispatches).toBe(1);
        releaseRevoke();
        releaseRun();
        await expect(
          region.getByText(
            lang === 'fr'
              ? mode === 'revoke-lost'
                ? /retrait n’a pas pu être confirmé/
                : /Autorisation retirée/
              : mode === 'revoke-lost'
                ? /intrekking kon niet worden bevestigd/i
                : /toestemming.*ingetrokken/i,
          ),
        ).toBeVisible();
        await expect(region.getByText(copy.omissionQuote)).toHaveCount(0);
        await page
          .getByRole('tab', {
            name: lang === 'fr' ? /Sources juridiques/ : /Juridische bronnen/,
          })
          .click();
        await page
          .getByRole('tab', {
            name: lang === 'fr' ? /Revue IA/ : /AI-beoordeling/,
          })
          .click();
        expect(providerStubDispatches).toBe(1);
      } else if (expectsRun) {
        await expect(
          region.getByText(copy.analyzedLabel, { exact: true }),
        ).toBeVisible();
        if (mode === 'expires-during-review') {
          await page.clock.fastForward(300_001);
          await expect(
            region.getByText(
              lang === 'fr' ? /Autorisation expirée/ : /Toestemming verlopen/,
            ),
          ).toBeVisible();
          await expect(region.getByText(copy.omissionQuote)).toHaveCount(0);
          expect(providerStubDispatches).toBe(1);
        }
      } else {
        await expect(region).toHaveCount(0);
      }
      expect(granted).toBe(
        expectsRun ||
          mode === 'uncertain-receipt' ||
          mode === 'expired-receipt',
      );
      if (
        mode === 'changed-draft' ||
        mode === 'uncertain-receipt' ||
        mode === 'expired-receipt'
      ) {
        await expect(
          page.getByText(
            lang === 'fr'
              ? 'L’autorisation de l’analyse complémentaire n’a pas pu être confirmée.'
              : 'Toestemming voor de aanvullende analyse kon niet worden bevestigd.',
            { exact: false },
          ),
        ).toBeVisible();
      }
      expect(providerStubDispatches).toBe(expectsRun ? 1 : 0);
      // A real user can decline, or lose the receipt, then explicitly grant on
      // the same frozen revision. The old negative choice cannot latch forever.
      if (
        mode === 'engine-only' ||
        mode === 'uncertain-receipt' ||
        mode === 'expired-receipt'
      ) {
        const article = page
          .locator('summary')
          .filter({ hasText: copy.articleCite });
        await article.click();
        await article
          .locator('..')
          .getByRole('button', {
            name:
              lang === 'fr'
                ? 'Examiner ce constat juridique'
                : 'Deze juridische bevinding beoordelen',
          })
          .click();
        await expect(page.locator('[data-origin="ai"]')).toHaveCount(0);
        await page.goBack();
        await expect(
          page.getByRole('button', { name: names[0]!, exact: true }),
        ).toBeVisible();
        checked = false;
        granted = false;
        regranting = true;
        await page
          .getByRole('button', { name: names[0]!, exact: true })
          .click();
        await expect.poll(() => providerStubDispatches).toBe(1);
        await page
          .getByRole('tab', {
            name: lang === 'fr' ? /Revue IA/ : /AI-beoordeling/,
          })
          .click();
        await expect(
          region.getByText(copy.analyzedLabel, { exact: true }),
        ).toBeVisible();
        expect(granted).toBe(true);
        expect(providerStubDispatches).toBe(1);
      }
    });
  }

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
    await page.route('**/deep-review/consent-policy', (route) =>
      route.fulfill({
        json: consentPolicy(
          route.request().url().includes(briefV2) ? briefV2 : briefV1,
        ),
      }),
    );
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
      `/workspace/matters/${caseId}/briefs/${briefV1}?snapshot=${snapV1}&lang=${lang}&view=legal`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    await expect(
      page.getByRole('heading', { name: copy.engineHeading }),
    ).toBeVisible();
    await expect(page.getByText(copy.articleCite).first()).toBeVisible();
    await page
      .getByRole('tab', {
        name: lang === 'fr' ? /Revue IA/ : /AI-beoordeling/,
      })
      .click();
    const passagesV1 = page.getByRole('region', { name: copy.passagesHeading });
    await expect(
      passagesV1.getByText(copy.providerErrorNotice, { exact: false }),
    ).toBeVisible();

    // 2. Reimport Word (v2 / snapV2) -> old v1 provider error & v1 claims completely gone, only v2 appears!
    await page.goto(
      `/workspace/matters/${caseId}/briefs/${briefV2}?snapshot=${snapV2}&lang=${lang}&view=ai`,
    );
    await page.getByRole('button', { name: 'Connect session' }).click();
    const passagesV2 = page.getByRole('region', { name: copy.passagesHeading });
    await expect(passagesV2.getByText(copy.v2Quote)).toBeVisible();
    await expect(passagesV2.getByText(copy.providerErrorNotice)).toHaveCount(0);
    await expect(passagesV2.getByText(copy.omissionQuote)).toHaveCount(0);
  });
}
