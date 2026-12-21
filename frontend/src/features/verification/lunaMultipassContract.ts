export type LunaMultipassScope = {
  caseId: string;
  briefId: string;
  snapshot: string;
};

export type LunaParagraphState =
  'analyzed_by_luna' | 'not_examined' | 'analysis_interrupted';

export type LunaDecision1Eligibility =
  | 'eligible_on_selection'
  | 'skipped_tier1_already_caught'
  | 'blocked_unreliable_source'
  | 'blocked_no_verified_source'
  | 'uncited_claim_human_review';

export type LunaCapability = {
  destination: string;
  model: string;
  pass2Supported: boolean;
  totalParagraphs: number;
  estimatedPass1Blocks: number;
  budget: {
    limit: number;
    used: number;
    remaining: number;
    maxPass1Calls: number;
    maxPass2Calls: number;
  };
};

export type LunaTier1Context = {
  findingKind: string;
  referenceId: string | null;
  tier1Status: string;
  tier1Reason: string;
  article: string | null;
  sourceExcerpt: string | null;
  versionId: string | null;
  pdfPage: number | null;
  sourceSha256: string | null;
  sourceTextSha256: string | null;

  tier1RejectedMustRemainVisible: boolean;
};

export type LunaQueueClaim = {
  queueItemId: string;
  paragraphOrdinal: number;
  paragraphSha256: string;
  start: number;
  end: number;
  exactQuote: string;
  containingParagraph: string;
  invokedReferenceRaw: string | null;
  claimKind: string;
  discoveredBy: 'pass1' | 'pass2_omission_recovery';
  quoteOmitsParagraphQualifier: boolean;
  tier1Context: LunaTier1Context | null;
  decision1Eligibility: LunaDecision1Eligibility;
};

export type LunaParagraphCoverage = {
  ordinal: number;
  state: LunaParagraphState;
  pass1Status: string;
  pass2Status: string;
  claimsPass1: number;
  claimsPass2: number;
};

export type LunaRunStatus = 'ok' | 'partial' | 'unavailable';
export type LunaUnavailableReason =
  | 'authorization_missing'
  | 'budget_exhausted'
  | 'provider_error'
  | 'run_in_progress'
  | 'outcome_unknown'
  | 'result_expired'
  | 'settings_conflict';

export type LunaMultipassQueue = {
  status: LunaRunStatus;
  unavailableReason: LunaUnavailableReason | null;
  idempotentReplay: boolean;
  snapshotHash: string;
  briefId: string;
  destination: string;
  model: string;
  claims: LunaQueueClaim[];
  coverage: {
    totalParagraphs: number;
    analyzedByLunaCount: number;
    notExaminedCount: number;
    analysisInterruptedCount: number;
    unscannedDocxParts: string[];
    analyzedMeansVerified: false;
    pass1HaltedReason: string | null;
    pass2HaltedReason: string | null;
    paragraphs: LunaParagraphCoverage[];
  };
  metrics: {
    enablePass2: boolean;
    pass1CallsUsed: number;
    pass2CallsUsed: number;
    totalCallsUsed: number;
    budgetCallsLimit: number;
    budgetCallsUsedTotal: number;
    pass1ClaimsCount: number;
    pass2NewClaimsCount: number;
    pass2DuplicatesMerged: number;
    rejectedUnanchoredCount: number;
  };
};

const STATES: readonly LunaParagraphState[] = [
  'analyzed_by_luna',
  'not_examined',
  'analysis_interrupted',
];

const ELIGIBILITIES: readonly LunaDecision1Eligibility[] = [
  'eligible_on_selection',
  'skipped_tier1_already_caught',
  'blocked_unreliable_source',
  'blocked_no_verified_source',
  'uncited_claim_human_review',
];

const record = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;

const nonNegInt = (value: unknown): value is number =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0;

const safeText = (value: unknown, maxLen: number): value is string =>
  typeof value === 'string' &&
  value.trim().length > 0 &&
  value.length <= maxLen &&
  !Array.from(value).some((ch) => {
    const code = ch.charCodeAt(0);
    return code < 32 || code === 127;
  });

export function parseLunaCapability(
  value: unknown,
  scope: LunaMultipassScope,
): LunaCapability | null {
  const obj = record(value);
  if (
    !obj ||
    obj.schema !== 'caseproof-luna-multipass-capability-v1' ||
    obj.snapshot_hash !== scope.snapshot ||
    obj.brief_id !== scope.briefId ||
    obj.available !== true ||
    !safeText(obj.destination, 128) ||
    !safeText(obj.model, 128) ||
    typeof obj.pass2_supported !== 'boolean' ||
    !nonNegInt(obj.total_paragraphs) ||
    !nonNegInt(obj.estimated_pass1_blocks)
  ) {
    return null;
  }
  const budget = record(obj.budget);
  if (
    !budget ||
    !nonNegInt(budget.limit) ||
    !nonNegInt(budget.used) ||
    !nonNegInt(budget.remaining) ||
    !nonNegInt(budget.max_pass1_calls) ||
    !nonNegInt(budget.max_pass2_calls)
  ) {
    return null;
  }
  return {
    destination: obj.destination,
    model: obj.model,
    pass2Supported: obj.pass2_supported,
    totalParagraphs: obj.total_paragraphs,
    estimatedPass1Blocks: obj.estimated_pass1_blocks,
    budget: {
      limit: budget.limit,
      used: budget.used,
      remaining: budget.remaining,
      maxPass1Calls: budget.max_pass1_calls,
      maxPass2Calls: budget.max_pass2_calls,
    },
  };
}

function exactParagraphAnchor(
  paragraph: string,
  start: unknown,
  end: unknown,
  quote: unknown,
): string | null {
  const chars = Array.from(paragraph);
  if (
    typeof start !== 'number' ||
    typeof end !== 'number' ||
    !Number.isInteger(start) ||
    !Number.isInteger(end) ||
    start < 0 ||
    end <= start ||
    end > chars.length ||
    typeof quote !== 'string' ||
    !quote.trim() ||
    chars.slice(start, end).join('') !== quote
  ) {
    return null;
  }
  return quote;
}

export function parseLunaMultipassQueue(
  value: unknown,
  scope: LunaMultipassScope,
): LunaMultipassQueue | null {
  const obj = record(value);
  if (
    !obj ||
    obj.schema !== 'caseproof-luna-multipass-queue-v1' ||
    obj.case_id !== scope.caseId ||
    obj.brief_id !== scope.briefId ||
    obj.snapshot_hash !== scope.snapshot ||
    !safeText(obj.destination, 128) ||
    !safeText(obj.model, 128)
  ) {
    return null;
  }
  const boundaries = record(obj.authority_boundaries);
  if (
    !boundaries ||
    boundaries.tier1_mutated !== false ||
    boundaries.tier1_override_permitted !== false ||
    boundaries.legal_support_verified !== false ||
    boundaries.release_authorized !== false ||
    boundaries.analyzed_means_verified !== false
  ) {
    return null;
  }
  const cov = record(obj.coverage);
  if (
    !cov ||
    cov.analyzed_means_verified !== false ||
    !nonNegInt(cov.total_paragraphs) ||
    !nonNegInt(cov.analyzed_by_luna_count) ||
    !nonNegInt(cov.not_examined_count) ||
    !nonNegInt(cov.analysis_interrupted_count) ||
    !Array.isArray(cov.unscanned_docx_parts) ||
    !Array.isArray(cov.paragraphs)
  ) {
    return null;
  }
  if (
    cov.analyzed_by_luna_count +
      cov.not_examined_count +
      cov.analysis_interrupted_count !==
    cov.total_paragraphs
  ) {
    return null;
  }
  const paragraphs: LunaParagraphCoverage[] = [];
  for (const rawPara of cov.paragraphs) {
    const p = record(rawPara);
    if (
      !p ||
      !nonNegInt(p.ordinal) ||
      p.ordinal < 1 ||
      typeof p.state !== 'string' ||
      !STATES.includes(p.state as LunaParagraphState) ||
      typeof p.pass1_status !== 'string' ||
      typeof p.pass2_status !== 'string' ||
      !nonNegInt(p.claims_pass1) ||
      !nonNegInt(p.claims_pass2)
    ) {
      return null;
    }
    paragraphs.push({
      ordinal: p.ordinal,
      state: p.state as LunaParagraphState,
      pass1Status: p.pass1_status,
      pass2Status: p.pass2_status,
      claimsPass1: p.claims_pass1,
      claimsPass2: p.claims_pass2,
    });
  }

  if (
    paragraphs.length !== cov.total_paragraphs ||
    new Set(paragraphs.map((p) => p.ordinal)).size !== paragraphs.length ||
    paragraphs.filter((p) => p.state === 'not_examined').length !==
      cov.not_examined_count ||
    paragraphs.filter((p) => p.state === 'analysis_interrupted').length !==
      cov.analysis_interrupted_count ||
    !cov.unscanned_docx_parts.every((p) => safeText(p, 512))
  )
    return null;

  const metrics = record(obj.metrics);
  if (
    !metrics ||
    typeof metrics.enable_pass2 !== 'boolean' ||
    !nonNegInt(metrics.pass1_calls_used) ||
    !nonNegInt(metrics.pass2_calls_used) ||
    !nonNegInt(metrics.total_calls_used) ||
    !nonNegInt(metrics.budget_calls_limit) ||
    !nonNegInt(metrics.budget_calls_used_total) ||
    !nonNegInt(metrics.pass1_claims_count) ||
    !nonNegInt(metrics.pass2_new_claims_count) ||
    !nonNegInt(metrics.pass2_duplicates_merged) ||
    !nonNegInt(metrics.rejected_unanchored_count)
  ) {
    return null;
  }

  if (!Array.isArray(obj.claims)) return null;
  const claims: LunaQueueClaim[] = [];
  for (const rawClaim of obj.claims) {
    const c = record(rawClaim);
    if (
      !c ||
      typeof c.queue_item_id !== 'string' ||
      !/^lclaim-[0-9a-f]{32}$/.test(c.queue_item_id) ||
      c.snapshot_hash !== scope.snapshot ||
      c.brief_id !== scope.briefId ||
      c.tier1_override_permitted !== false ||
      c.legal_support_verified !== false ||
      c.release_authorized !== false ||
      !nonNegInt(c.paragraph_ordinal) ||
      c.paragraph_ordinal < 1 ||
      typeof c.paragraph_sha256 !== 'string' ||
      typeof c.containing_paragraph !== 'string' ||
      typeof c.claim_kind !== 'string' ||
      typeof c.quote_omits_paragraph_qualifier !== 'boolean' ||
      (c.discovered_by !== 'pass1' &&
        c.discovered_by !== 'pass2_omission_recovery') ||
      typeof c.decision1_eligibility !== 'string' ||
      !ELIGIBILITIES.includes(
        c.decision1_eligibility as LunaDecision1Eligibility,
      )
    ) {
      return null;
    }
    const verifiedQuote = exactParagraphAnchor(
      c.containing_paragraph,
      c.start,
      c.end,
      c.exact_quote,
    );
    if (!verifiedQuote) return null;

    let tier1Context: LunaTier1Context | null = null;
    if (c.tier1_context !== null && c.tier1_context !== undefined) {
      const ctx = record(c.tier1_context);
      if (
        !ctx ||
        ctx.tier1_override_permitted !== false ||
        typeof ctx.finding_kind !== 'string' ||
        typeof ctx.tier1_status !== 'string' ||
        typeof ctx.tier1_reason !== 'string' ||
        typeof ctx.tier1_rejected_must_remain_visible !== 'boolean'
      ) {
        return null;
      }
      tier1Context = {
        findingKind: ctx.finding_kind,
        versionId: typeof ctx.version_id === 'string' ? ctx.version_id : null,
        pdfPage:
          nonNegInt(ctx.pdf_page) && ctx.pdf_page > 0 ? ctx.pdf_page : null,
        sourceSha256:
          typeof ctx.source_sha256 === 'string' &&
          /^[0-9a-f]{64}$/.test(ctx.source_sha256)
            ? ctx.source_sha256
            : null,
        sourceTextSha256:
          typeof ctx.source_text_sha256 === 'string' &&
          /^[0-9a-f]{64}$/.test(ctx.source_text_sha256)
            ? ctx.source_text_sha256
            : null,

        referenceId:
          typeof ctx.reference_id === 'string' ? ctx.reference_id : null,
        tier1Status: ctx.tier1_status,
        tier1Reason: ctx.tier1_reason,
        article: typeof ctx.article === 'string' ? ctx.article : null,
        sourceExcerpt:
          typeof ctx.source_excerpt === 'string' ? ctx.source_excerpt : null,
        tier1RejectedMustRemainVisible: ctx.tier1_rejected_must_remain_visible,
      };
    }

    claims.push({
      queueItemId: c.queue_item_id,
      paragraphOrdinal: c.paragraph_ordinal,
      paragraphSha256: c.paragraph_sha256,
      start: c.start as number,
      end: c.end as number,
      exactQuote: verifiedQuote,
      containingParagraph: c.containing_paragraph,
      invokedReferenceRaw:
        typeof c.invoked_reference_raw === 'string'
          ? c.invoked_reference_raw
          : null,
      claimKind: c.claim_kind,
      discoveredBy: c.discovered_by,
      quoteOmitsParagraphQualifier: c.quote_omits_paragraph_qualifier,
      tier1Context,
      decision1Eligibility: c.decision1_eligibility as LunaDecision1Eligibility,
    });
  }

  if (new Set(claims.map((c) => c.queueItemId)).size !== claims.length)
    return null;
  const rawStatus = obj.status;
  if (
    rawStatus !== 'ok' &&
    rawStatus !== 'partial' &&
    rawStatus !== 'unavailable'
  )
    return null;
  const status: LunaRunStatus = rawStatus;
  const rawReason = obj.unavailable_reason;
  if (
    rawReason !== null &&
    rawReason !== 'authorization_missing' &&
    rawReason !== 'budget_exhausted' &&
    rawReason !== 'provider_error' &&
    rawReason !== 'run_in_progress' &&
    rawReason !== 'outcome_unknown' &&
    rawReason !== 'result_expired' &&
    rawReason !== 'settings_conflict'
  )
    return null;
  const unavailableReason: LunaUnavailableReason | null = rawReason;
  const idempotentReplay = obj.idempotent_replay === true;

  return {
    status,
    unavailableReason,
    idempotentReplay,
    snapshotHash: scope.snapshot,
    briefId: scope.briefId,
    destination: obj.destination,
    model: obj.model,
    claims,
    coverage: {
      totalParagraphs: cov.total_paragraphs,
      analyzedByLunaCount: cov.analyzed_by_luna_count,
      notExaminedCount: cov.not_examined_count,
      analysisInterruptedCount: cov.analysis_interrupted_count,
      unscannedDocxParts: cov.unscanned_docx_parts.filter(
        (x): x is string => typeof x === 'string',
      ),
      analyzedMeansVerified: false,
      pass1HaltedReason:
        typeof cov.pass1_halted_reason === 'string'
          ? cov.pass1_halted_reason
          : null,
      pass2HaltedReason:
        typeof cov.pass2_halted_reason === 'string'
          ? cov.pass2_halted_reason
          : null,
      paragraphs,
    },
    metrics: {
      enablePass2: metrics.enable_pass2,
      pass1CallsUsed: metrics.pass1_calls_used,
      pass2CallsUsed: metrics.pass2_calls_used,
      totalCallsUsed: metrics.total_calls_used,
      budgetCallsLimit: metrics.budget_calls_limit,
      budgetCallsUsedTotal: metrics.budget_calls_used_total,
      pass1ClaimsCount: metrics.pass1_claims_count,
      pass2NewClaimsCount: metrics.pass2_new_claims_count,
      pass2DuplicatesMerged: metrics.pass2_duplicates_merged,
      rejectedUnanchoredCount: metrics.rejected_unanchored_count,
    },
  };
}

// A reference may be shared by multiple claims, but a model opinion may not.
export function parseSelectionEnvelope(
  value: unknown,
  scope: LunaMultipassScope,
  claim: LunaQueueClaim,
) {
  const obj = record(value);
  if (
    !obj ||
    obj.schema !== 'caseproof-selected-claim-advisory-v1' ||
    obj.case_id !== scope.caseId ||
    obj.brief_id !== scope.briefId ||
    obj.snapshot_hash !== scope.snapshot ||
    obj.queue_item_id !== claim.queueItemId ||
    !claim.tier1Context?.referenceId ||
    obj.reference_id !== claim.tier1Context.referenceId ||
    obj.tier1_override_permitted !== false ||
    !record(obj.advisory) ||
    !(
      (obj.source_kind === 'law' &&
        claim.tier1Context.findingKind === 'legal') ||
      (obj.source_kind === 'exhibit' &&
        claim.tier1Context.findingKind === 'exhibit')
    )
  )
    return null;
  const advice = record(obj.advisory);
  if (
    !advice ||
    advice.reference_id !== claim.queueItemId ||
    advice.snapshot_hash !== scope.snapshot ||
    advice.brief_id !== scope.briefId
  )
    return null;
  if (obj.source_kind === 'exhibit') {
    const source = claim.tier1Context;
    if (
      advice.exhibit_reference_id !== source.referenceId ||
      advice.source_kind !== 'verified_exhibit_page'
    )
      return null;
    if (
      advice.state === 'advisory_only' &&
      (!source.versionId ||
        !source.pdfPage ||
        !source.sourceSha256 ||
        !source.sourceTextSha256 ||
        advice.version_id !== source.versionId ||
        advice.pdf_page !== source.pdfPage ||
        advice.exhibit_source_sha256 !== source.sourceSha256 ||
        advice.exhibit_page_text_sha256 !== source.sourceTextSha256)
    )
      return null;
  }
  return { sourceKind: obj.source_kind, advisory: obj.advisory };
}

export type ExhibitDecision1Advisory =
  | {
      state: 'not_evaluated';
      reason: string;
      uiStatus: 'insufficient_source' | 'not_evaluated';
    }
  | {
      state: 'advisory_only';
      disposition:
        | 'no_issue_suggested'
        | 'possible_overstatement'
        | 'possibly_unsupported';
      draftQuote: string;
      sourceQuote: string;
      exhibitFilename: string;
      pdfPage: number;
      tier1Status: string;
      tier1Rejected: boolean;
      aiConflictWithTier1Rejection: boolean;
    };

export function parseExhibitDecision1Advisory(
  value: unknown,
  scope: LunaMultipassScope,
  queueItemId: string,
): ExhibitDecision1Advisory | null {
  const obj = record(value);
  if (
    !obj ||
    obj.schema !== 'caseproof-exhibit-decision1-advisory-v1' ||
    obj.snapshot_hash !== scope.snapshot ||
    obj.brief_id !== scope.briefId ||
    obj.queue_item_id !== queueItemId ||
    obj.tier1_override_permitted !== false ||
    obj.legal_support_verified !== false ||
    obj.release_authorized !== false
  ) {
    return null;
  }
  if (obj.state === 'not_evaluated') {
    const reason =
      typeof obj.reason === 'string' ? obj.reason : 'not_evaluated';
    const uiStatus =
      obj.ui_status === 'insufficient_source' ||
      reason === 'insufficient_context' ||
      reason === 'uncertain_source_relevance' ||
      reason === 'missing_source_context'
        ? 'insufficient_source'
        : 'not_evaluated';
    return { state: 'not_evaluated', reason, uiStatus };
  }
  const adv = record(obj.advisory);
  const proj = record(obj.tier1_projection);
  const draftSpan = adv ? record(adv.draft_span) : null;
  const sourceSpan = adv ? record(adv.source_span) : null;
  if (
    obj.state !== 'advisory_only' ||
    !adv ||
    !proj ||
    proj.tier1_override_permitted !== false ||
    proj.tier1_verdict_unchanged !== true ||
    !(
      adv.disposition === 'no_issue_suggested' ||
      adv.disposition === 'possible_overstatement' ||
      adv.disposition === 'possibly_unsupported'
    ) ||
    !draftSpan ||
    typeof draftSpan.quote !== 'string' ||
    !sourceSpan ||
    typeof sourceSpan.quote !== 'string' ||
    typeof obj.exhibit_filename !== 'string' ||
    !nonNegInt(obj.pdf_page) ||
    obj.pdf_page < 1 ||
    typeof proj.tier1_status !== 'string' ||
    typeof proj.tier1_rejected !== 'boolean' ||
    typeof proj.ai_conflict_with_tier1_rejection !== 'boolean'
  ) {
    return null;
  }
  return {
    state: 'advisory_only',
    disposition: adv.disposition,
    draftQuote: draftSpan.quote,
    sourceQuote: sourceSpan.quote,
    exhibitFilename: obj.exhibit_filename,
    pdfPage: obj.pdf_page,
    tier1Status: proj.tier1_status,
    tier1Rejected: proj.tier1_rejected,
    aiConflictWithTier1Rejection: proj.ai_conflict_with_tier1_rejection,
  };
}
