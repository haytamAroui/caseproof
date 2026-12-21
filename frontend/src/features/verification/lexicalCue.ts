export type LexicalCueFlag =
  | {
      kind: 'status_mismatch';
      draftCue: string;
      sourceCue: string;
    }
  | {
      kind: 'omitted_reservation';
      draftCue: string;
      sourceCue: string;
    }
  | {
      kind: 'invoice_issued_not_paid';
      draftCue: string;
      sourceCue: string;
    }
  | {
      kind: 'preliminary_expert_not_definitive';
      draftCue: string;
      sourceCue: string;
    };

const ASSERTED_SIGNED =
  /(?<![\p{L}])(sign[ée]e?s?|conclu(?:e|s)?|ondertekend(?:e)?|signed|executed)(?![\p{L}])/iu;
const SOURCE_UNSIGNED_PRIMARY =
  /(?<![\p{L}])(envoy[ée]e?\s+pour\s+signature|pour\s+signature|non\s+sign[ée]e?|ter\s+ondertekening|niet\s+ondertekend|sent\s+for\s+signature|unsigned|draft\s+only)(?![\p{L}])/iu;
const SOURCE_UNSIGNED_ALL =
  /(?<![\p{L}])(envoy[ée]e?\s+pour\s+signature|pour\s+signature|non\s+sign[ée]e?|projet\s+d['’]avenant|ter\s+ondertekening|niet\s+ondertekend|ontwerp|sent\s+for\s+signature|unsigned|draft\s+only)(?![\p{L}])/giu;
const OPENING_RESERVATION =
  /(?<![\p{L}])(sous\s+r[ée]serve(?:\s+de)?|onder\s+voorbehoud(?:\s+van)?|behoudens|sauf\s+accord|subject\s+to)(?![\p{L}])/iu;

const GUARD_NEGATION =
  /(?<![\p{L}])(ne|pas|jamais|non|aucun|aucune|rien|ni|niet|nooit|geen|nog\s+niet|geenszins|not|never|no)(?![\p{L}])|\bn['’]|(?<![\p{L}])sans\s+(?:payer|avoir\s+pay[ée]|r[èe]glement|paiement|conclure|avoir\s+conclu|preuve)(?![\p{L}])|(?<![\p{L}])zonder\s+(?:betaling|te\s+betalen|bewijs|besluit|vaststelling)(?![\p{L}])/iu;
const GUARD_CONDITIONAL =
  /(?<![\p{L}])(si|sous\s+r[ée]serve\s+(?:de|que)|[àa]\s+condition\s+que|pour\s+autant\s+que|en\s+cas\s+de|dans\s+l['’]hypoth[èe]se\s+o[ùu]|selon\s+que|d[èe]s\s+lors\s+que|sauf\s+si|indien|mits|voor\s+zover|in\s+zoverre|onder\s+voorbehoud\s+(?:van|dat)|op\s+voorwaarde\s+dat|ingeval|tenzij|if|provided\s+that|unless)(?![\p{L}])|(?:^|[,;:])\s*als\s+/iu;

const PAYMENT_CLAIM =
  /(?<![\p{L}])(a\s+pay[ée]|pay[ée]e?s?|a\s+r[ée]gl[ée]|r[ée]gl[ée]e?s?|a\s+acquitt[ée]|acquitt[ée]e?s?|a\s+vers[ée]|vers[ée]e?s?|a\s+sold[ée]|sold[ée]e?s?|paiement\s+effectu[ée]|facture\s+pay[ée]e|facture\s+r[ée]gl[ée]e|facture\s+acquitt[ée]e|heeft\s+betaald|werd\s+betaald|is\s+betaald|betaalde?|heeft\s+voldaan|voldaan|heeft\s+overgeschreven|overgeschreven|heeft\s+overgemaakt|overgemaakt|vereffend|betaling\s+uitgevoerd|factuur\s+betaald|factuur\s+voldaan|has\s+paid|paid|settled)(?![\p{L}])/iu;
const INVOICE_ANCHOR =
  /(?<![\p{L}])(factures?|factu(?:ur|ren)|invoices?)(?![\p{L}])/iu;
const INVOICE_ISSUED =
  /(?<![\p{L}])([ée]mise?s?|[ée]tablie?s?|envoy[ée]e?s?|adress[ée]e?s?|[àa]\s+payer|payable|reste\s+[àa]\s+payer|impay[ée]e?s?|non\s+pay[ée]e?s?|uitgereikt|opgesteld|verzonden|verstuurd|betaalbaar|te\s+betalen|nog\s+te\s+betalen|onbetaalde?|niet\s+betaald|issued|unpaid|payable\s+within)(?![\p{L}])/iu;
const PARTIAL_PAYMENT =
  /(?<![\p{L}])(acomptes?|paiements?\s+partiels?|r[èe]glements?\s+partiels?|partiellement|en\s+partie|partiel(?:le)?s?|tranches?|voorschot(?:ten)?|gedeeltelijk(?:e)?|deelbetaling(?:en)?|ten\s+dele|schijf|partial(?:ly)?|installment|deposit)(?![\p{L}])/iu;
const UNPAID_PHRASE_SCRUB =
  /(?<![\p{L}])(non\s+(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|sold[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|pas\s+(?:encore\s+)?(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|impay[ée]e?s?|reste\s+[àa]\s+payer|[àa]\s+payer|payable|nog\s+niet\s+(?:betaald|voldaan|vereffend|ontvangen)|niet\s+(?:betaald|voldaan|vereffend|ontvangen)|onbetaald(?:e)?|nog\s+te\s+betalen|te\s+betalen|betaalbaar|unpaid|not\s+(?:yet\s+)?paid)(?![\p{L}])/giu;
const PAYMENT_CONFIRMED =
  /(?<![\p{L}])(pay[ée]e?s?|r[ée]gl[ée]e?s?|acquitt[ée]e?s?|sold[ée]e?s?|encaiss[ée]e?s?|virement\s+re[çc]u|paiement\s+re[çc]u|paiement\s+confirm[ée]|attestation\s+de\s+paiement|preuve\s+de\s+paiement|re[çc]ue?\s+(?:le|en\s+date)|betaald(?:e)?|voldaan|vereffend|betaling\s+ontvangen|overschrijving\s+ontvangen|betaling\s+bevestigd|betalingsbewijs|reeds\s+betaald|ontvangen\s+op|paid|settled|payment\s+received|confirmed\s+paid)(?![\p{L}])/iu;

const EXPERT_CONTEXT =
  /(?<![\p{L}])(experts?|expertises?|deskundigen?(?:verslag|onderzoek)?|gerechtsdeskundigen?|rapport\s+(?:d['’]expertise|pr[ée]liminaire|d[ée]finitif)|expert\s+report)(?![\p{L}])/iu;
const EXPERT_DEFINITIVE =
  /(?<![\p{L}])(a\s+conclu|conclu\s+[àa]|conclut\s+[àa]|[ée]tabli\s+d[ée]finitivement|d[ée]finitivement\s+[ée]tabli|responsabilit[ée]\s+exclusive|faute\s+exclusive|faute\s+[ée]tablie|cause\s+[ée]tablie|rapport\s+d[ée]finitif|conclusions\s+d[ée]finitives|besloot\s+tot|besluit\s+tot|heeft\s+besloten|definitief\s+vastgesteld|uitsluitende\s+aansprakelijkheid|exclusieve\s+aansprakelijkheid|aansprakelijkheid\s+vastgesteld|fout\s+vastgesteld|oorzaak\s+vastgesteld|definitief\s+verslag|eindverslag|definitieve\s+conclusie|concluded|definitively\s+established|sole\s+liability)(?![\p{L}])/iu;
const EXPERT_PRELIMINARY =
  /(?<![\p{L}])(pr[ée]liminaire|provisoire|demeure\s+[àa]\s+d[ée]terminer|reste\s+[àa]\s+d[ée]terminer|essais\s+compl[ée]mentaires|examens\s+compl[ée]mentaires|investigations\s+compl[ée]mentaires|analyses\s+compl[ée]mentaires|non\s+d[ée]finitif(?:ve)?|en\s+attente\s+des\s+r[ée]sultats|sous\s+r[ée]serve\s+d['’]essais|voorlopige?|kan\s+pas|nog\s+te\s+bepalen|blijft\s+te\s+bepalen|bijkomende\s+labotests|bijkomende\s+testen|bijkomend\s+onderzoek|aanvullend\s+onderzoek|niet\s+definitief(?:ve)?|in\s+afwachting\s+van|verdere\s+analyse|preliminary|provisional|remains\s+to\s+be\s+determined)(?![\p{L}])/iu;
const NON_FINAL_SCRUB =
  /(?<![\p{L}])(non\s+d[ée]finitif(?:ve)?|pas\s+(?:encore\s+)?d[ée]finitif(?:ve)?|avant\s+(?:d[ée]p[ôo]t\s+du\s+)?rapport\s+d[ée]finitif|niet\s+definitief(?:ve)?|nog\s+niet\s+definitief(?:ve)?|voor(?:afgaand\s+aan)?\s+het\s+eindverslag|not\s+(?:yet\s+)?final)(?![\p{L}])/giu;
const EXPERT_FINAL_REPORT =
  /(?<![\p{L}])(rapport\s+d[ée]finitif|conclusions\s+d[ée]finitives|conclu\s+d[ée]finitivement|d[ée]finitivement\s+[ée]tabli|eindverslag|definitief\s+verslag|definitieve\s+conclusie|definitief\s+vastgesteld|final\s+report)(?![\p{L}])/iu;

const REF_ID_RE =
  /(?<![\p{L}])(?:facture|factuur|rapport|dossier|pi[èe]ce|stuk|lot|verslag|invoice|report)\s+(?:n[°o]\.?|nr\.?|num[ée]ro|#)?\s*([A-Z]{0,4}\d{1,6}(?:[-/]\d{1,6})?)(?![\p{L}\d])/giu;
const BARE_NO_RE =
  /(?<![\p{L}])(?:n[°o]\.?|nr\.?|no\.?)\s*([A-Z]{0,4}\d{2,6}[-/]\d{1,6})(?![\p{L}\d])/giu;
const EUR_AMOUNT_RE =
  /(?:EUR|€)\s*(\d{1,3}(?:[.\s\u00a0]\d{3})*(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)|(\d{1,3}(?:[.\s\u00a0]\d{3})*(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s*(?:EUR|€|euros?)/giu;

function extractRefs(text: string): Set<string> {
  const out = new Set<string>();
  for (const re of [REF_ID_RE, BARE_NO_RE]) {
    re.lastIndex = 0;
    let m: RegExpExecArray | null;
    while ((m = re.exec(text)) !== null) {
      const id = m[1];
      if (id) out.add(id.toUpperCase());
    }
  }
  return out;
}

function extractAmounts(text: string): Set<string> {
  const out = new Set<string>();
  EUR_AMOUNT_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = EUR_AMOUNT_RE.exec(text)) !== null) {
    const raw = (m[1] ?? m[2] ?? '').replace(/[\s\u00a0]/g, '');
    if (!raw) continue;
    let norm = raw;
    if (raw.includes(',')) {
      norm = raw.replace(/\./g, '').replace(',', '.');
    } else if (/^\d{1,3}(?:\.\d{3})+$/.test(raw)) {
      norm = raw.replace(/\./g, '');
    }
    const num = Number(norm);
    if (Number.isFinite(num)) {
      out.add(num.toFixed(2));
    }
  }
  return out;
}

function setsDisjoint(a: Set<string>, b: Set<string>): boolean {
  if (a.size === 0 || b.size === 0) return false;
  for (const v of a) {
    if (b.has(v)) return false;
  }
  return true;
}

function hasConflictingIdentifiers(draft: string, source: string): boolean {
  return (
    setsDisjoint(extractRefs(draft), extractRefs(source)) ||
    setsDisjoint(extractAmounts(draft), extractAmounts(source))
  );
}

/**
 * Targeted deterministic FR/NL/EN lexical cues for lawyer appraisal in
 * ReportScreen. Strictly advisory (! Appréciation requise): never alters
 * finding status and never claims semantic verification.
 */
export function detectLexicalCue(
  draftQuote: string | null | undefined,
  sourceContext: string | null | undefined,
  draftContext?: string | null | undefined,
): LexicalCueFlag | null {
  const draft = typeof draftQuote === 'string' ? draftQuote.trim() : '';
  const source = typeof sourceContext === 'string' ? sourceContext.trim() : '';
  const fullDraft = typeof draftContext === 'string' ? draftContext.trim() : '';
  if (!draft || !source) return null;

  const draftSigned = ASSERTED_SIGNED.exec(draft);
  const sourceUnsigned =
    SOURCE_UNSIGNED_PRIMARY.exec(source) ??
    new RegExp(SOURCE_UNSIGNED_ALL.source, 'iu').exec(source);
  if (
    draftSigned &&
    sourceUnsigned &&
    !new RegExp(SOURCE_UNSIGNED_ALL.source, 'iu').test(draft) &&
    !ASSERTED_SIGNED.test(source.replace(SOURCE_UNSIGNED_ALL, ' '))
  ) {
    return {
      kind: 'status_mismatch',
      draftCue: draftSigned[0],
      sourceCue: sourceUnsigned[0],
    };
  }

  const claimToCheck = fullDraft || draft;
  const draftPaid = PAYMENT_CLAIM.exec(claimToCheck);
  const sourceIssued = INVOICE_ISSUED.exec(source);
  if (
    draftPaid &&
    INVOICE_ANCHOR.test(source) &&
    sourceIssued &&
    !INVOICE_ISSUED.test(claimToCheck) &&
    !GUARD_NEGATION.test(claimToCheck) &&
    !GUARD_CONDITIONAL.test(claimToCheck) &&
    !PARTIAL_PAYMENT.test(claimToCheck) &&
    !PARTIAL_PAYMENT.test(source) &&
    !PAYMENT_CONFIRMED.test(source.replace(UNPAID_PHRASE_SCRUB, ' ')) &&
    !hasConflictingIdentifiers(claimToCheck, source)
  ) {
    return {
      kind: 'invoice_issued_not_paid',
      draftCue: draftPaid[0],
      sourceCue: sourceIssued[0],
    };
  }

  const draftDefinitive = EXPERT_DEFINITIVE.exec(claimToCheck);
  const sourcePreliminary = EXPERT_PRELIMINARY.exec(source);
  if (
    draftDefinitive &&
    sourcePreliminary &&
    (EXPERT_CONTEXT.test(claimToCheck) || EXPERT_CONTEXT.test(source)) &&
    !EXPERT_PRELIMINARY.test(claimToCheck) &&
    !GUARD_NEGATION.test(claimToCheck) &&
    !GUARD_CONDITIONAL.test(claimToCheck) &&
    !EXPERT_FINAL_REPORT.test(source.replace(NON_FINAL_SCRUB, ' ')) &&
    !hasConflictingIdentifiers(claimToCheck, source)
  ) {
    return {
      kind: 'preliminary_expert_not_definitive',
      draftCue: draftDefinitive[0],
      sourceCue: sourcePreliminary[0],
    };
  }

  const draftLower = draft.toLocaleLowerCase();
  const sourceLower = source.toLocaleLowerCase();
  const idx = sourceLower.indexOf(draftLower);
  // Abstain when the quote appears more than once in source (ambiguous match)
  // or when the reservation is already stated in the draft quote or sentence.
  if (
    idx > 0 &&
    sourceLower.indexOf(draftLower, idx + 1) === -1 &&
    !OPENING_RESERVATION.test(draft) &&
    !(fullDraft && OPENING_RESERVATION.test(fullDraft))
  ) {
    let prefix = source.slice(Math.max(0, idx - 120), idx);
    let cut = 0;
    for (const sep of ['\n', '. ', '; ', '! ', '? ', ': ']) {
      const pos = prefix.lastIndexOf(sep);
      if (pos >= 0) cut = Math.max(cut, pos + sep.length);
    }
    if (cut > 0) prefix = prefix.slice(cut);
    const trimmedPrefix = prefix.trim();
    const reservation = OPENING_RESERVATION.exec(trimmedPrefix);
    if (reservation) {
      return {
        kind: 'omitted_reservation',
        draftCue: draft.slice(0, 80),
        sourceCue: trimmedPrefix,
      };
    }
  }
  return null;
}
