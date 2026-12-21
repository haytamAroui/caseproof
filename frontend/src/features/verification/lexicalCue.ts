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
    }
  | {
      kind: 'contradictory_evidence';
      draftCue: string;
      sourceCue: string;
    };

export type ReconciliationResolution =
  | 'no_guard'
  | 'warning'
  | 'confirmed_across_passages'
  | 'contradictory_evidence';

export interface EvidenceStatusReconciliation {
  kind:
    | 'invoice_issued_not_paid'
    | 'preliminary_expert_not_definitive'
    | 'contradictory_evidence'
    | null;
  resolution: ReconciliationResolution;
  claim_cue: string | null;
  passage_cue: string | null;
  warning_passage_index: number | null;
  confirming_passage_index: number | null;
  contradicting_passage_index: number | null;
}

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
const PAYMENT_REVERSED =
  /(?<![\p{L}])(virement\s+rejet[ée]|rejet\s+de\s+pr[ée]l[èe]vement|rejet[ée]e?s?|paiement\s+annul[ée]|annul[ée]e?s?|rembours[ée]e?s?|contrepass[ée]e?s?|sans\s+provision|provision\s+insuffisante|contest[ée]e?s?|impay[ée]\s+constat[ée]|demeure\s+impay[ée]e?|reste\s+impay[ée]e?|teruggeboekt|stornering|geweigerd(?:e)?|geannuleerd(?:e)?|terugbetaald(?:e)?|onvoldoende\s+dekking|betwist(?:e)?|blijft\s+onbetaald|onbetaald\s+gebleven)(?![\p{L}])/iu;
const PAYMENT_NEGATED_IN_SOURCE =
  /(?<![\p{L}])(aucun(?:e)?\s+(?:en\s+)?(?:paiement|virement|r[èe]glement|versement|encaissement|preuve\s+de\s+paiement)|pas\s+de\s+(?:paiement|virement|r[èe]glement|versement|preuve\s+de\s+paiement)|jamais\s+(?:[ée]t[ée]\s+)?(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|ne\s+(?:\w+\s+){0,2}(?:pas|jamais|aucun(?:e)?)\s+(?:[ée]t[ée]\s+)?(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|n['’](?:a|ont)\s+(?:pas|jamais|rien)\s+(?:[ée]t[ée]\s+)?(?:pay[ée]e?s?|r[èe]gl[ée]e?s?|acquitt[ée]e?s?|re[çc]ue?s?|encaiss[ée]e?s?)|sans\s+(?:paiement|r[èe]glement)|absence\s+de\s+paiement|d[ée]faut\s+de\s+paiement|geen\s+(?:enkele\s+)?(?:betaling|overschrijving|betalingsbewijs|ontvangst)|nooit\s+(?:betaald|voldaan|vereffend|ontvangen)|zonder\s+betaling|uitblijven\s+van\s+betaling|heeft\s+(?:\w+\s+)?niet\s+(?:betaald|voldaan|vereffend|ontvangen)|no\s+payment\s+received|never\s+paid|without\s+payment)(?![\p{L}])/iu;
const FUTURE_OR_CONDITIONAL_SOURCE =
  /(?<![\p{L}])(sera|seront|va\s+[êe]tre|doit\s+[êe]tre|devra\s+[êe]tre|devrait|pourrait|prochainement|ult[ée]rieurement|sous\s+peu|[àa]\s+venir|bient[ôo]t|est\s+attendu(?:e)?|en\s+attente|en\s+cours\s+de\s+r[ée]daction|en\s+pr[ée]paration|pr[ée]vu(?:e)?\s+(?:le|pour|en)|promis(?:e)?|annonc[ée](?:e)?|sous\s+r[ée]serve\s+(?:de|que)|[àa]\s+condition\s+que|pour\s+autant\s+que|en\s+cas\s+de|dans\s+l['’]hypoth[èe]se|sauf\s+si|zal|zullen|binnenkort|later|wordt\s+verwacht|in\s+voorbereiding|in\s+opmaak|nog\s+in\s+behandeling|moet\s+nog|zou|zouden|op\s+termijn|aangekondigd|in\s+afwachting|indien|mits|voor\s+zover|in\s+zoverre|onder\s+voorbehoud\s+(?:van|dat)|op\s+voorwaarde\s+dat|ingeval|tenzij|mocht(?:en)?|will\s+be|soon|expected|forthcoming|pending|would|might|could|unless|subject\s+to)(?![\p{L}])|(?:^|[,;:])\s*(?:si|if)\s+/iu;
const EXPERT_NEGATIVE_CONCLUSION =
  /(?<![\p{L}])(aucune\s+(?:responsabilit[ée]|faute|cause|preuve|lien\s+causal)|ne\s+peut\s+(?:[êe]tre\s+[ée]tabli(?:e)?|conclure)|ne\s+retient\s+(?:aucune|pas\s+de)\s+(?:responsabilit[ée]|faute|cause)|exclut\s+(?:toute\s+)?(?:responsabilit[ée]|faute|cause)|pas\s+de\s+(?:responsabilit[ée]|faute|cause)|sans\s+(?:responsabilit[ée]|faute)|non\s+responsable|non\s+fautif(?:ve)?|non\s+[ée]tabli(?:e)?|impossible\s+(?:de\s+d[ée]terminer|d['’][ée]tablir)|ind[ée]termin[ée](?:e)?|ne\s+permet\s+pas\s+d['’][ée]tablir|geen\s+(?:enkele\s+)?(?:aansprakelijkheid|fout|oorzaak|bewijs|causaal\s+verband)|niet\s+(?:kan|kunnen)\s+worden\s+vastgesteld|kan\s+niet\s+worden\s+vastgesteld|sluit\s+(?:elke\s+|iedere\s+)?(?:aansprakelijkheid|fout)\s+uit|niet\s+aansprakelijk|geen\s+schuld|niet\s+vastgesteld|onmogelijk\s+(?:om\s+)?vast\s+te\s+stellen|onbepaald|laat\s+niet\s+toe\s+.*vast\s+te\s+stellen|no\s+(?:liability|fault|cause)|cannot\s+be\s+established|excludes?\s+liability|not\s+liable|inconclusive)(?![\p{L}])/iu;
const EXPERT_AFFIRMATIVE_CONCLUSION =
  /(?<![\p{L}])(concluant|conclut|a\s+conclu|[ée]tablit|[ée]tablissant|[ée]tabli(?:e)?|retient|retenant|confirme|confirmant|impute|imputant|attribue|attribuant|d[ée]montre|d[ée]montrant|vastgesteld|vaststelt|stelt\s+vast|besluit|besloot|heeft\s+besloten|bevestigt|bevestigd|toeschrijft|wijt|concludeert|heeft\s+geconcludeerd|aangetoond|concludes?|concluding|established|establishes|confirms?|confirmed|finds?|found)(?![\p{L}])/iu;
const EXPERT_NEGATED_IN_PASSAGE =
  /(?<![\p{L}])(aucun(?:e)?\s+rapport\s+d[ée]finitif|pas\s+de\s+rapport\s+d[ée]finitif|geen\s+(?:definitief\s+verslag|eindverslag)|niet\s+ingediend|non\s+d[ée]pos[ée]|non\s+remis)(?![\p{L}])/iu;
const TOPIC_LIABILITY =
  /(?<![\p{L}])(responsabilit[ée]|aansprakelijk(?:heid)?|liabilit(?:y|ies)|liable)(?![\p{L}])/iu;
const TOPIC_FAULT =
  /(?<![\p{L}])(fautes?|fout(?:vaststelling)?|faults?)(?![\p{L}])/iu;
const TOPIC_CAUSE =
  /(?<![\p{L}])(causes?|origines?|oorzaa?k(?:en)?|origins?)(?![\p{L}])/iu;

const EXPERT_CONTEXT =
  /(?<![\p{L}])(experts?|expertises?|deskundigen?(?:verslag|onderzoek)?|gerechtsdeskundigen?|rapport\s+(?:d['’]expertise|pr[ée]liminaire|d[ée]finitif)|expert\s+report)(?![\p{L}])/iu;
const EXPERT_DEFINITIVE =
  /(?<![\p{L}])(a\s+conclu|conclu\s+[àa]|conclut\s+[àa]|[ée]tabli\s+d[ée]finitivement|d[ée]finitivement\s+[ée]tabli|responsabilit[ée]\s+exclusive|faute\s+exclusive|faute\s+[ée]tablie|cause\s+[ée]tablie|rapport\s+d[ée]finitif|conclusions\s+d[ée]finitives|besloot\s+(?:de\s+(?:gerechts)?deskundige\s+)?tot|besluit\s+(?:de\s+(?:gerechts)?deskundige\s+)?tot|heeft\s+besloten|definitief\s+vastgesteld|uitsluitende\s+aansprakelijkheid|exclusieve\s+aansprakelijkheid|aansprakelijkheid\s+vastgesteld|fout\s+vastgesteld|vastgestelde\s+fout|oorzaak\s+vastgesteld|vastgestelde\s+oorzaak|definitief\s+verslag|eindverslag|definitieve\s+conclusie|concluded|definitively\s+established|sole\s+liability)(?![\p{L}])/iu;
const EXPERT_PRELIMINARY =
  /(?<![\p{L}])(pr[ée]liminaire|provisoire|demeure\s+[àa]\s+d[ée]terminer|reste\s+[àa]\s+d[ée]terminer|essais\s+compl[ée]mentaires|examens\s+compl[ée]mentaires|investigations\s+compl[ée]mentaires|analyses\s+compl[ée]mentaires|non\s+d[ée]finitif(?:ve)?|en\s+attente\s+des\s+r[ée]sultats|sous\s+r[ée]serve\s+d['’]essais|voorlopige?|kan\s+pas|nog\s+te\s+bepalen|blijft\s+te\s+bepalen|bijkomende\s+labotests|bijkomende\s+testen|bijkomend\s+onderzoek|aanvullend\s+onderzoek|niet\s+definitief(?:ve)?|in\s+afwachting\s+van|verdere\s+analyse|preliminary|provisional|remains\s+to\s+be\s+determined)(?![\p{L}])/iu;
const NON_FINAL_SCRUB =
  /(?<![\p{L}])(non\s+d[ée]finitif(?:ve)?|pas\s+(?:encore\s+)?d[ée]finitif(?:ve)?|avant\s+(?:d[ée]p[ôo]t\s+du\s+)?rapport\s+d[ée]finitif|niet\s+definitief(?:ve)?|nog\s+niet\s+definitief(?:ve)?|voor(?:afgaand\s+aan)?\s+het\s+eindverslag|not\s+(?:yet\s+)?final)(?![\p{L}])/giu;
const EXPERT_FINAL_REPORT =
  /(?<![\p{L}])(rapport\s+d[ée]finitif|conclusions\s+d[ée]finitives|conclu\s+d[ée]finitivement|d[ée]finitivement\s+[ée]tabli|eindverslag|definitief\s+verslag|definitieve\s+conclusie|definitief\s+vastgesteld|final\s+report)(?![\p{L}])/iu;
const EXPERT_CONTRADICTED =
  /(?<![\p{L}])(contredit(?:e)?|r[ée]voqu[ée]e?s?|contest[ée]e?s?|annul[ée]e?s?|[ée]cart[ée]e?s?|responsabilit[ée]\s+partag[ée]e|nouvelle\s+expertise|contre[- ]expertise|tegenspreekt|weerlegd(?:e)?|betwist(?:e)?|vernietigd(?:e)?|terzijde\s+geschoven|gedeelde\s+aansprakelijkheid|tegenexpertise|nieuwe\s+deskundige)(?![\p{L}])/iu;

const NEGATED_REVERSAL_SCRUB =
  /(?<![\p{L}])(sans\s+contestation|non\s+(?:contest[ée]e?s?|rejet[ée]e?s?|annul[ée]e?s?|r[ée]voqu[ée]e?s?|contredit(?:e)?s?)|pas\s+(?:contest[ée]e?s?|rejet[ée]e?s?|annul[ée]e?s?)|zonder\s+betwisting|niet\s+(?:betwist(?:e)?|geweigerd(?:e)?|geannuleerd(?:e)?|weerlegd(?:e)?|vernietigd(?:e)?)|nooit\s+betwist|geen\s+betwisting)(?![\p{L}])/giu;

const REF_ID_RE =
  /(?<![\p{L}])(?:facture|factuur|rapport|dossier|expertise|pi[èe]ce|stuk|lot|verslag|invoice|report)\s+(?:n[°o]\.?|nr\.?|num[ée]ro|#)?\s*([A-Z]{0,4}\d{1,6}(?:[-/]\d{1,6})?)(?![\p{L}\d])/giu;
const BARE_NO_RE =
  /(?<![\p{L}])(?:n[°o]\.?|nr\.?|no\.?)\s*([A-Z]{0,4}\d{2,6}[-/]\d{1,6})(?![\p{L}\d])/giu;
const EUR_AMOUNT_RE =
  /(?:EUR|€)\s*(\d{1,3}(?:[.\s\u00a0]\d{3})*(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)|(\d{1,3}(?:[.\s\u00a0]\d{3})*(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s*(?:EUR|€|euros?)/giu;

const MONTHS: Record<string, number> = {
  janvier: 1,
  januari: 1,
  jan: 1,
  january: 1,
  février: 2,
  fevrier: 2,
  februari: 2,
  feb: 2,
  february: 2,
  mars: 3,
  maart: 3,
  march: 3,
  avril: 4,
  april: 4,
  mai: 5,
  mei: 5,
  may: 5,
  juin: 6,
  juni: 6,
  june: 6,
  juillet: 7,
  juli: 7,
  july: 7,
  août: 8,
  aout: 8,
  augustus: 8,
  august: 8,
  septembre: 9,
  september: 9,
  octobre: 10,
  oktober: 10,
  october: 10,
  novembre: 11,
  november: 11,
  décembre: 12,
  decembre: 12,
  december: 12,
};
const DATE_ISO_RE = /\b(\d{4})-(\d{2})-(\d{2})\b/g;
const DATE_DMY_NUM_RE = /\b(\d{1,2})\/(\d{1,2})\/(\d{4})\b/g;
const DATE_DMY_WORD_RE = new RegExp(
  `(?<!\\d)(\\d{1,2})\\s+(${Object.keys(MONTHS).join('|')})\\.?\\s+(\\d{4})(?!\\d)`,
  'giu',
);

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

function toIsoDate(year: number, month: number, day: number): string | null {
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  const d = new Date(Date.UTC(year, month - 1, day));
  if (
    d.getUTCFullYear() !== year ||
    d.getUTCMonth() !== month - 1 ||
    d.getUTCDate() !== day
  ) {
    return null;
  }
  return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

function latestDate(text: string): string | null {
  const dates: string[] = [];
  DATE_ISO_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = DATE_ISO_RE.exec(text)) !== null) {
    const iso = toIsoDate(Number(m[1]), Number(m[2]), Number(m[3]));
    if (iso) dates.push(iso);
  }
  DATE_DMY_NUM_RE.lastIndex = 0;
  while ((m = DATE_DMY_NUM_RE.exec(text)) !== null) {
    const iso = toIsoDate(Number(m[3]), Number(m[2]), Number(m[1]));
    if (iso) dates.push(iso);
  }
  DATE_DMY_WORD_RE.lastIndex = 0;
  while ((m = DATE_DMY_WORD_RE.exec(text)) !== null) {
    const monthName = m[2]?.toLocaleLowerCase();
    const month = monthName ? MONTHS[monthName] : undefined;
    if (!month) continue;
    const iso = toIsoDate(Number(m[3]), month, Number(m[1]));
    if (iso) dates.push(iso);
  }
  if (dates.length === 0) return null;
  return dates.sort()[dates.length - 1] ?? null;
}

function setsDisjoint(a: Set<string>, b: Set<string>): boolean {
  if (a.size === 0 || b.size === 0) return false;
  for (const v of a) {
    if (b.has(v)) return false;
  }
  return true;
}

function hasIntersection(a: Set<string>, b: Set<string>): boolean {
  for (const v of a) {
    if (b.has(v)) return true;
  }
  return false;
}

function hasConflictingIdentifiers(draft: string, source: string): boolean {
  return (
    setsDisjoint(extractRefs(draft), extractRefs(source)) ||
    setsDisjoint(extractAmounts(draft), extractAmounts(source))
  );
}

function passageIdentityRelation(
  claimText: string,
  anchorText: string,
  candidateText: string,
): 'disjoint' | 'amount_conflict' | 'unmatched' | 'match' {
  const claimRefs = extractRefs(claimText);
  const anchorRefs = extractRefs(anchorText);
  const candRefs = extractRefs(candidateText);
  const claimAmounts = extractAmounts(claimText);
  const anchorAmounts = extractAmounts(anchorText);
  const candAmounts = extractAmounts(candidateText);

  if (setsDisjoint(anchorRefs, candRefs) || setsDisjoint(claimRefs, candRefs)) {
    return 'disjoint';
  }
  const combinedRefs = new Set([...anchorRefs, ...claimRefs]);
  if (hasIntersection(combinedRefs, candRefs)) {
    const refAmounts = anchorAmounts.size > 0 ? anchorAmounts : claimAmounts;
    if (setsDisjoint(refAmounts, candAmounts)) {
      return 'amount_conflict';
    }
    return 'match';
  }
  if (
    setsDisjoint(anchorAmounts, candAmounts) ||
    setsDisjoint(claimAmounts, candAmounts)
  ) {
    return 'disjoint';
  }
  const combinedAmounts = new Set([...anchorAmounts, ...claimAmounts]);
  if (hasIntersection(combinedAmounts, candAmounts)) {
    return 'match';
  }
  if (
    anchorRefs.size > 0 ||
    claimRefs.size > 0 ||
    anchorAmounts.size > 0 ||
    claimAmounts.size > 0
  ) {
    return 'unmatched';
  }
  return 'match';
}

function singleInvoiceMismatch(
  claimText: string,
  source: string,
): { draftCue: string; sourceCue: string } | null {
  const draftPaid = PAYMENT_CLAIM.exec(claimText);
  const sourceIssued = INVOICE_ISSUED.exec(source);
  if (
    draftPaid &&
    INVOICE_ANCHOR.test(source) &&
    sourceIssued &&
    !INVOICE_ISSUED.test(claimText) &&
    !GUARD_NEGATION.test(claimText) &&
    !GUARD_CONDITIONAL.test(claimText) &&
    !PARTIAL_PAYMENT.test(claimText) &&
    !PARTIAL_PAYMENT.test(source) &&
    !isInvoiceConfirmedPassage(source) &&
    !hasConflictingIdentifiers(claimText, source)
  ) {
    return { draftCue: draftPaid[0], sourceCue: sourceIssued[0] };
  }
  return null;
}

function singleExpertMismatch(
  claimText: string,
  source: string,
): { draftCue: string; sourceCue: string } | null {
  const draftDefinitive = EXPERT_DEFINITIVE.exec(claimText);
  const sourcePreliminary = EXPERT_PRELIMINARY.exec(source);
  if (
    draftDefinitive &&
    sourcePreliminary &&
    (EXPERT_CONTEXT.test(claimText) || EXPERT_CONTEXT.test(source)) &&
    !EXPERT_PRELIMINARY.test(claimText) &&
    !GUARD_NEGATION.test(claimText) &&
    !GUARD_CONDITIONAL.test(claimText) &&
    !isExpertConfirmedPassage(source, claimText) &&
    !hasConflictingIdentifiers(claimText, source)
  ) {
    return { draftCue: draftDefinitive[0], sourceCue: sourcePreliminary[0] };
  }
  return null;
}

function isInvoiceConfirmedPassage(text: string): boolean {
  if (
    PARTIAL_PAYMENT.test(text) ||
    PAYMENT_NEGATED_IN_SOURCE.test(text) ||
    FUTURE_OR_CONDITIONAL_SOURCE.test(text)
  ) {
    return false;
  }
  return PAYMENT_CONFIRMED.test(text.replace(UNPAID_PHRASE_SCRUB, ' '));
}

function isExpertFinalReportPassage(text: string): boolean {
  if (
    EXPERT_NEGATED_IN_PASSAGE.test(text) ||
    FUTURE_OR_CONDITIONAL_SOURCE.test(text)
  ) {
    return false;
  }
  return EXPERT_FINAL_REPORT.test(text.replace(NON_FINAL_SCRUB, ' '));
}

function expertTopicsSupported(
  claimText: string,
  passageText: string,
): boolean {
  let matchedAnyTopic = false;
  for (const topicRe of [TOPIC_LIABILITY, TOPIC_FAULT, TOPIC_CAUSE]) {
    if (topicRe.test(claimText)) {
      matchedAnyTopic = true;
      if (!topicRe.test(passageText)) {
        return false;
      }
    }
  }
  return matchedAnyTopic || EXPERT_AFFIRMATIVE_CONCLUSION.test(passageText);
}

// A shared dossier and topic cannot identify the responsible party.
function attributions(text: string): string[] {
  const pattern =
    /(?:^|[\s'’])(?:faute|responsabilité|fout|aansprakelijkheid)(?:\s+(?:établie|exclusive|partagée|vastgesteld))?\s+(?:du |de la |de l['’]|de |van de |van het |van )([^.;:\n]+)/gu;
  const ending = /\s+(?:definitief )?(?:vastgesteld|bevestigd)(?: werd| is)?$/u;
  return Array.from(text.matchAll(pattern), (match) =>
    (match[1] ?? '').trim().replace(ending, ''),
  );
}

function supportsAttribution(claim: string, report: string): boolean {
  const draft = claim.toLowerCase().trim().replace(/\s+/gu, ' ');
  const source = report.toLowerCase().trim().replace(/\s+/gu, ' ');
  const parties = attributions(draft);
  const cited = attributions(source);
  if (
    (TOPIC_LIABILITY.test(draft) || TOPIC_FAULT.test(draft)) &&
    (parties.length !== 1 || cited.length !== 1 || parties[0] !== cited[0])
  ) {
    return false;
  }
  const exclusive =
    /\b(?:exclusive|exclusivement|seule|uitsluitend|uitsluitende|exclusief|exclusieve|enige)\b/u;
  const shared =
    /\b(?:partagée|conjointe|solidaire|gedeelde?|gezamenlijke?|hoofdelijke?)\b/u;
  if (exclusive.test(draft)) {
    return exclusive.test(source) && !shared.test(source);
  }
  if (shared.test(draft)) {
    return shared.test(source) && !exclusive.test(source);
  }
  return true;
}

function isExpertConfirmedPassage(text: string, claimText = ''): boolean {
  if (!isExpertFinalReportPassage(text)) return false;
  if (EXPERT_NEGATIVE_CONCLUSION.test(text)) return false;
  if (!EXPERT_AFFIRMATIVE_CONCLUSION.test(text)) return false;
  if (claimText && !expertTopicsSupported(claimText, text)) return false;
  return supportsAttribution(claimText, text);
}

function findContradictionInPassage(
  family: 'invoice' | 'expert',
  text: string,
  reversalRe: RegExp,
): string | null {
  if (family === 'expert' && isExpertFinalReportPassage(text)) {
    const neg = EXPERT_NEGATIVE_CONCLUSION.exec(text);
    if (neg) return neg[0];
  }
  return findReversal(text, reversalRe);
}

function findReversal(text: string, re: RegExp): string | null {
  const scrubbed = text.replace(NEGATED_REVERSAL_SCRUB, ' ');
  return re.exec(scrubbed)?.[0] ?? null;
}

function emptyReconciliation(): EvidenceStatusReconciliation {
  return {
    kind: null,
    resolution: 'no_guard',
    claim_cue: null,
    passage_cue: null,
    warning_passage_index: null,
    confirming_passage_index: null,
    contradicting_passage_index: null,
  };
}

function reconcileFamily(
  family: 'invoice' | 'expert',
  claimText: string,
  passages: string[],
): EvidenceStatusReconciliation {
  const claimCue =
    family === 'invoice'
      ? (PAYMENT_CLAIM.exec(claimText)?.[0] ?? null)
      : (EXPERT_DEFINITIVE.exec(claimText)?.[0] ?? null);
  if (
    !claimCue ||
    GUARD_NEGATION.test(claimText) ||
    GUARD_CONDITIONAL.test(claimText) ||
    (family === 'invoice'
      ? INVOICE_ISSUED.test(claimText) || PARTIAL_PAYMENT.test(claimText)
      : EXPERT_PRELIMINARY.test(claimText))
  ) {
    return emptyReconciliation();
  }

  const singleFn =
    family === 'invoice' ? singleInvoiceMismatch : singleExpertMismatch;
  const isConfirm =
    family === 'invoice'
      ? (p: string) => isInvoiceConfirmedPassage(p)
      : (p: string) => isExpertConfirmedPassage(p, claimText);
  const reversalRe =
    family === 'invoice' ? PAYMENT_REVERSED : EXPERT_CONTRADICTED;
  const warningKind =
    family === 'invoice'
      ? ('invoice_issued_not_paid' as const)
      : ('preliminary_expert_not_definitive' as const);

  let warningIdx: number | null = null;
  let warningCue: { draftCue: string; sourceCue: string } | null = null;
  for (let i = 0; i < passages.length; i += 1) {
    const p = passages[i] ?? '';
    const hit = singleFn(claimText, p);
    if (hit) {
      warningIdx = i;
      warningCue = hit;
      break;
    }
  }

  const confirmIndices: number[] = [];
  for (let i = 0; i < passages.length; i += 1) {
    const p = passages[i] ?? '';
    if (
      isConfirm(p) &&
      (family === 'invoice' ||
        EXPERT_CONTEXT.test(claimText) ||
        EXPERT_CONTEXT.test(p))
    ) {
      confirmIndices.push(i);
    }
  }

  if (warningIdx === null || warningCue === null) {
    for (const cIdx of confirmIndices) {
      const confirmText = passages[cIdx] ?? '';
      if (hasConflictingIdentifiers(claimText, confirmText)) continue;
      for (let rIdx = 0; rIdx < passages.length; rIdx += 1) {
        const revText = passages[rIdx] ?? '';
        let revCue = findContradictionInPassage(family, revText, reversalRe);
        if (!revCue && family === 'invoice' && rIdx !== cIdx) {
          revCue = PAYMENT_NEGATED_IN_SOURCE.exec(revText)?.[0] ?? null;
        }
        if (!revCue) continue;
        if (rIdx !== cIdx) {
          const rel = passageIdentityRelation(claimText, confirmText, revText);
          if (rel !== 'match' && rel !== 'amount_conflict') continue;
        }
        return {
          kind: 'contradictory_evidence',
          resolution: 'contradictory_evidence',
          claim_cue: claimCue,
          passage_cue: revCue,
          warning_passage_index: null,
          confirming_passage_index: cIdx,
          contradicting_passage_index: rIdx,
        };
      }
    }
    return emptyReconciliation();
  }

  const anchorText = passages[warningIdx] ?? '';

  if (family === 'expert') {
    const dWarn = latestDate(anchorText);
    for (let i = 0; i < passages.length; i += 1) {
      if (i === warningIdx) continue;
      const p = passages[i] ?? '';
      if (!isExpertFinalReportPassage(p)) continue;
      const rel = passageIdentityRelation(claimText, anchorText, p);
      if (rel !== 'match' && rel !== 'amount_conflict') continue;
      const neg = EXPERT_NEGATIVE_CONCLUSION.exec(p);
      if (neg) {
        return {
          kind: 'contradictory_evidence',
          resolution: 'contradictory_evidence',
          claim_cue: warningCue.draftCue,
          passage_cue: neg[0],
          warning_passage_index: warningIdx,
          confirming_passage_index: null,
          contradicting_passage_index: i,
        };
      }
      const dConf = latestDate(p);
      if (dWarn && dConf && dWarn > dConf) {
        return {
          kind: 'contradictory_evidence',
          resolution: 'contradictory_evidence',
          claim_cue: warningCue.draftCue,
          passage_cue: warningCue.sourceCue,
          warning_passage_index: warningIdx,
          confirming_passage_index: i,
          contradicting_passage_index: warningIdx,
        };
      }
    }
  }

  let matchedConfirmIdx: number | null = null;
  for (let i = 0; i < passages.length; i += 1) {
    if (i === warningIdx) continue;
    const p = passages[i] ?? '';
    if (!isConfirm(p)) continue;
    const rel = passageIdentityRelation(claimText, anchorText, p);
    if (rel === 'amount_conflict') {
      return {
        kind: 'contradictory_evidence',
        resolution: 'contradictory_evidence',
        claim_cue: warningCue.draftCue,
        passage_cue: warningCue.sourceCue,
        warning_passage_index: warningIdx,
        confirming_passage_index: i,
        contradicting_passage_index: i,
      };
    }
    if (rel === 'match') {
      const dWarn = latestDate(anchorText);
      const dConf = latestDate(p);
      if (dWarn && dConf && dWarn > dConf) {
        return {
          kind: 'contradictory_evidence',
          resolution: 'contradictory_evidence',
          claim_cue: warningCue.draftCue,
          passage_cue: warningCue.sourceCue,
          warning_passage_index: warningIdx,
          confirming_passage_index: i,
          contradicting_passage_index: warningIdx,
        };
      }
      matchedConfirmIdx = i;
      break;
    }
  }

  if (matchedConfirmIdx !== null) {
    const confirmText = passages[matchedConfirmIdx] ?? '';
    for (let rIdx = 0; rIdx < passages.length; rIdx += 1) {
      const revText = passages[rIdx] ?? '';
      let revCue = findContradictionInPassage(family, revText, reversalRe);
      if (!revCue && family === 'invoice' && rIdx !== matchedConfirmIdx) {
        revCue = PAYMENT_NEGATED_IN_SOURCE.exec(revText)?.[0] ?? null;
      }
      if (!revCue) continue;
      if (rIdx !== matchedConfirmIdx) {
        const rel = passageIdentityRelation(claimText, confirmText, revText);
        if (rel !== 'match' && rel !== 'amount_conflict') continue;
      }
      return {
        kind: 'contradictory_evidence',
        resolution: 'contradictory_evidence',
        claim_cue: warningCue.draftCue,
        passage_cue: revCue,
        warning_passage_index: warningIdx,
        confirming_passage_index: matchedConfirmIdx,
        contradicting_passage_index: rIdx,
      };
    }
    return {
      kind: null,
      resolution: 'confirmed_across_passages',
      claim_cue: warningCue.draftCue,
      passage_cue: warningCue.sourceCue,
      warning_passage_index: warningIdx,
      confirming_passage_index: matchedConfirmIdx,
      contradicting_passage_index: null,
    };
  }

  for (let rIdx = 0; rIdx < passages.length; rIdx += 1) {
    if (rIdx === warningIdx) continue;
    const revText = passages[rIdx] ?? '';
    const revCue = findContradictionInPassage(family, revText, reversalRe);
    if (!revCue) continue;
    const rel = passageIdentityRelation(claimText, anchorText, revText);
    if (rel === 'match' || rel === 'amount_conflict') {
      return {
        kind: 'contradictory_evidence',
        resolution: 'contradictory_evidence',
        claim_cue: warningCue.draftCue,
        passage_cue: revCue,
        warning_passage_index: warningIdx,
        confirming_passage_index: null,
        contradicting_passage_index: rIdx,
      };
    }
  }

  return {
    kind: warningKind,
    resolution: 'warning',
    claim_cue: warningCue.draftCue,
    passage_cue: warningCue.sourceCue,
    warning_passage_index: warningIdx,
    confirming_passage_index: null,
    contradicting_passage_index: null,
  };
}

/**
 * Reconcile evidence-status guards across multiple source passages for one claim.
 * Mirrors application/litigation/evidence_status_guards.py:
 * contradictory_evidence > warning > confirmed_across_passages > no_guard.
 */
export function reconcileEvidenceStatusPassages(
  draftQuote: string | null | undefined,
  passages: ReadonlyArray<string | null | undefined>,
  draftContext?: string | null | undefined,
): EvidenceStatusReconciliation {
  const claim =
    typeof draftContext === 'string' && draftContext.trim()
      ? draftContext.trim()
      : typeof draftQuote === 'string'
        ? draftQuote.trim()
        : '';
  const cleaned = passages
    .map((p) => (typeof p === 'string' ? p.trim() : ''))
    .filter((p) => p.length > 0);
  if (!claim || cleaned.length === 0) return emptyReconciliation();

  const results = [
    reconcileFamily('invoice', claim, cleaned),
    reconcileFamily('expert', claim, cleaned),
  ];
  for (const priority of [
    'contradictory_evidence',
    'warning',
    'confirmed_across_passages',
  ] as const) {
    const match = results.find((r) => r.resolution === priority);
    if (match) return match;
  }
  return emptyReconciliation();
}

/**
 * Targeted deterministic FR/NL/EN lexical cues for lawyer appraisal in
 * ReportScreen. Strictly advisory (! Appréciation requise): never alters
 * finding status and never claims semantic verification.
 */
function serverEvidenceCue(value: unknown): LexicalCueFlag | null {
  if (!value || typeof value !== 'object') return null;
  const row = value as Record<string, unknown>;
  const kind = row.kind;
  if (
    (kind === 'invoice_issued_not_paid' ||
      kind === 'preliminary_expert_not_definitive' ||
      kind === 'contradictory_evidence') &&
    typeof row.claim_cue === 'string' &&
    typeof row.passage_cue === 'string'
  ) {
    return {
      kind,
      draftCue: row.claim_cue,
      sourceCue: row.passage_cue,
    };
  }
  return null;
}

export function detectLexicalCue(
  draftQuote: string | null | undefined,
  sourceContext: string | null | undefined,
  draftContext?: string | null | undefined,
  serverStatus?: unknown,
): LexicalCueFlag | null {
  const advisory = serverEvidenceCue(serverStatus);
  if (advisory) return advisory;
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

  if (serverStatus === undefined) {
    const passages = source
      .split(/\n+/)
      .map((p) => p.trim())
      .filter((p) => p.length > 0);
    const reconciled = reconcileEvidenceStatusPassages(
      draft,
      passages.length > 0 ? passages : [source],
      fullDraft || undefined,
    );
    if (reconciled.kind && reconciled.claim_cue && reconciled.passage_cue) {
      return {
        kind: reconciled.kind,
        draftCue: reconciled.claim_cue,
        sourceCue: reconciled.passage_cue,
      };
    }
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
