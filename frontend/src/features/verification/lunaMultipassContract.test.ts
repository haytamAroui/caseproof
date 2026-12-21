import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import {
  parseExhibitDecision1Advisory,
  parseLunaCapability,
  parseSelectionEnvelope,
  parseLunaMultipassQueue,
  type LunaMultipassScope,
} from './lunaMultipassContract';

const scope: LunaMultipassScope = {
  caseId: 'case-1',
  briefId: 'brief-v2',
  snapshot: 'a'.repeat(64),
};

function validQueuePayload(overrides: Record<string, unknown> = {}) {
  const paragraph =
    'Article 8.5 du Code civil : « La preuve n’est jamais nécessaire. »';
  return {
    schema: 'caseproof-luna-multipass-queue-v1',
    case_id: scope.caseId,
    brief_id: scope.briefId,
    snapshot_hash: scope.snapshot,
    status: 'partial',
    unavailable_reason: 'provider_error',
    draft_sha256: 'b'.repeat(64),
    destination: 'Requesty EU / Azure France Central',
    model: 'azure/gpt-6-luna@francecentral',
    claims: [
      {
        queue_item_id: 'lclaim-' + '1'.repeat(32),
        snapshot_hash: scope.snapshot,
        brief_id: scope.briefId,
        part: 'word/document.xml',
        paragraph_ordinal: 1,
        paragraph_sha256: 'c'.repeat(64),
        start: 0,
        end: Array.from(paragraph).length,
        exact_quote: paragraph,
        containing_paragraph: paragraph,
        invoked_reference_raw: 'Article 8.5 du Code civil',
        claim_kind: 'legal_reasoning',
        discovered_by: 'pass1',
        quote_omits_paragraph_qualifier: false,
        tier1_context: {
          finding_kind: 'legal',
          reference_id: 'law-' + '9'.repeat(64),
          article: '8.5',
          tier1_status: 'FAIL',
          tier1_reason: 'quotation_absent_from_corpus_article_text',
          source_excerpt: 'Hormis les cas où la loi en dispose autrement.',
          tier1_rejected_must_remain_visible: true,
          tier1_override_permitted: false,
        },
        decision1_eligibility: 'eligible_on_selection',
        tier1_override_permitted: false,
        legal_support_verified: false,
        release_authorized: false,
      },
    ],
    coverage: {
      total_paragraphs: 3,
      analyzed_by_luna_count: 1,
      not_examined_count: 1,
      analysis_interrupted_count: 1,
      unscanned_docx_parts: [],
      analyzed_means_verified: false,
      pass1_halted_reason: 'provider_error',
      pass2_halted_reason: null,
      paragraphs: [
        {
          ordinal: 1,
          state: 'analyzed_by_luna',
          pass1_status: 'done',
          pass2_status: 'not_targeted',
          claims_pass1: 1,
          claims_pass2: 0,
        },
        {
          ordinal: 2,
          state: 'analysis_interrupted',
          pass1_status: 'interrupted_provider',
          pass2_status: 'not_targeted',
          claims_pass1: 0,
          claims_pass2: 0,
        },
        {
          ordinal: 3,
          state: 'not_examined',
          pass1_status: 'not_run',
          pass2_status: 'not_targeted',
          claims_pass1: 0,
          claims_pass2: 0,
        },
      ],
    },
    metrics: {
      enable_pass2: true,
      pass1_calls_used: 2,
      pass2_calls_used: 0,
      total_calls_used: 2,
      budget_calls_limit: 8,
      budget_calls_used_total: 2,
      pass1_claims_count: 1,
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
    ...overrides,
  };
}

describe('lunaMultipassContract', () => {
  it('accepts valid capability bound to current snapshot and rejects stale brief/snapshot', () => {
    const valid = {
      schema: 'caseproof-luna-multipass-capability-v1',
      snapshot_hash: scope.snapshot,
      brief_id: scope.briefId,
      available: true,
      destination: 'Requesty EU / Azure France Central',
      model: 'azure/gpt-6-luna@francecentral',
      pass2_supported: true,
      total_paragraphs: 12,
      estimated_pass1_blocks: 2,
      budget: {
        limit: 16,
        used: 0,
        remaining: 16,
        max_pass1_calls: 12,
        max_pass2_calls: 4,
      },
    };
    expect(parseLunaCapability(valid, scope)?.budget.remaining).toBe(16);
    expect(
      parseLunaCapability({ ...valid, brief_id: 'brief-v1' }, scope),
    ).toBeNull();
    expect(
      parseLunaCapability({ ...valid, snapshot_hash: '0'.repeat(64) }, scope),
    ).toBeNull();
  });

  it('parses valid queue and preserves immutable Tier-1 FAIL status', () => {
    const parsed = parseLunaMultipassQueue(validQueuePayload(), scope);
    expect(parsed).not.toBeNull();
    expect(parsed?.coverage.analyzedMeansVerified).toBe(false);
    expect(parsed?.coverage.analyzedByLunaCount).toBe(1);
    expect(parsed?.coverage.notExaminedCount).toBe(1);
    expect(parsed?.coverage.analysisInterruptedCount).toBe(1);
    expect(parsed?.claims[0]?.tier1Context?.tier1Status).toBe('FAIL');
    expect(
      parsed?.claims[0]?.tier1Context?.tier1RejectedMustRemainVisible,
    ).toBe(true);
  });

  it('rejects unknown status, incomplete paragraph ledgers, duplicated IDs and stale or sibling claim advice', () => {
    const raw = validQueuePayload();
    expect(
      parseLunaMultipassQueue({ ...raw, status: 'verified' }, scope),
    ).toBeNull();
    expect(
      parseLunaMultipassQueue(
        { ...raw, coverage: { ...raw.coverage, paragraphs: [] } },
        scope,
      ),
    ).toBeNull();
    expect(
      parseLunaMultipassQueue(
        { ...raw, claims: [...raw.claims, ...raw.claims] },
        scope,
      ),
    ).toBeNull();
    const [claim] = parseLunaMultipassQueue(raw, scope)!.claims;
    if (!claim) throw Error('missing fixture claim');
    const envelope = {
      schema: 'caseproof-selected-claim-advisory-v1',
      case_id: scope.caseId,
      brief_id: scope.briefId,
      snapshot_hash: scope.snapshot,
      queue_item_id: claim.queueItemId,
      reference_id: claim.tier1Context!.referenceId,
      source_kind: 'law',
      tier1_override_permitted: false,
      advisory: {
        state: 'not_evaluated',
        reference_id: claim.queueItemId,
        snapshot_hash: scope.snapshot,
        brief_id: scope.briefId,
      },
    };
    expect(parseSelectionEnvelope(envelope, scope, claim)).not.toBeNull();
    for (const delta of [
      { queue_item_id: 'sibling' },
      { snapshot_hash: 'stale' },
      { case_id: 'other' },
      { source_kind: 'exhibit' },
      { reference_id: 'other' },
      { tier1_override_permitted: true },
    ])
      expect(
        parseSelectionEnvelope({ ...envelope, ...delta }, scope, claim),
      ).toBeNull();
  });

  it('does not attach exhibit advice to another page, source version, or page text', () => {
    const [claim] = parseLunaMultipassQueue(validQueuePayload(), scope)!.claims;
    if (!claim?.tier1Context) throw Error('missing fixture claim');
    const target = {
      ...claim,
      tier1Context: {
        ...claim.tier1Context,
        findingKind: 'exhibit',
        referenceId: 'ref-1',
        versionId: 'v1',
        pdfPage: 2,
        sourceSha256: 'c'.repeat(64),
        sourceTextSha256: 'd'.repeat(64),
      },
    };
    const inner = {
      state: 'advisory_only',
      brief_id: scope.briefId,
      reference_id: claim.queueItemId,
      snapshot_hash: scope.snapshot,
      source_kind: 'verified_exhibit_page',
      exhibit_reference_id: 'ref-1',
      version_id: 'v1',
      pdf_page: 2,
      exhibit_source_sha256: 'c'.repeat(64),
      exhibit_page_text_sha256: 'd'.repeat(64),
    };
    const envelope = {
      schema: 'caseproof-selected-claim-advisory-v1',
      case_id: scope.caseId,
      brief_id: scope.briefId,
      snapshot_hash: scope.snapshot,
      queue_item_id: claim.queueItemId,
      reference_id: 'ref-1',
      source_kind: 'exhibit',
      tier1_override_permitted: false,
      advisory: inner,
    };
    expect(parseSelectionEnvelope(envelope, scope, target)).not.toBeNull();
    for (const delta of [
      { version_id: 'v2' },
      { pdf_page: 3 },
      { exhibit_source_sha256: 'e'.repeat(64) },
      { exhibit_page_text_sha256: 'a'.repeat(64) },
      { reference_id: 'sibling' },
    ])
      expect(
        parseSelectionEnvelope(
          { ...envelope, advisory: { ...inner, ...delta } },
          scope,
          target,
        ),
      ).toBeNull();
  });

  it('Gate 2: rejects queue payloads from a previous Word revision (zero carryover)', () => {
    expect(
      parseLunaMultipassQueue(
        validQueuePayload({ brief_id: 'brief-v1' }),
        scope,
      ),
    ).toBeNull();
    expect(
      parseLunaMultipassQueue(
        validQueuePayload({ snapshot_hash: '9'.repeat(64) }),
        scope,
      ),
    ).toBeNull();
  });

  it('rejects any attempt to claim verified status or Tier-1 override', () => {
    expect(
      parseLunaMultipassQueue(
        validQueuePayload({
          authority_boundaries: {
            tier1_mutated: false,
            tier1_override_permitted: true,
            legal_support_verified: false,
            release_authorized: false,
            analyzed_means_verified: false,
          },
        }),
        scope,
      ),
    ).toBeNull();
    const badCoverage = validQueuePayload();
    (badCoverage.coverage as Record<string, unknown>).analyzed_means_verified =
      true;
    expect(parseLunaMultipassQueue(badCoverage, scope)).toBeNull();
  });

  it('Gate 2 wording: coverage labels use Analysé par Luna / Geanalyseerd door Luna / Scanned by Luna and NEVER Verified', () => {
    const i18nSource = readFileSync(
      resolve(__dirname, '../../shared/i18n/index.tsx'),
      'utf8',
    );
    const matches = Array.from(
      i18nSource.matchAll(/lunaCoverageAnalyzed:\s*'([^']+)'/g),
    ).map((m) => m[1]);
    expect(matches).toEqual([
      'Scanned by Luna',
      'Analysé par Luna',
      'Geanalyseerd door Luna',
    ]);
    for (const label of matches) {
      expect(label).not.toMatch(/v[ée]rifi[ée]|geverifieerd|verified/i);
    }
    const noAdvice = Array.from(
      i18nSource.matchAll(/lunaNoAiAdviceYet:\s*'([^']+)'/g),
    ).map((m) => m[1]);
    expect(noAdvice).toEqual([
      'No AI advice',
      'Sans avis IA',
      'Geen AI-advies',
    ]);
    const insufficient = Array.from(
      i18nSource.matchAll(
        /lunaAdviceUnavailableInsufficientSource:\s*\n?\s*'([^']+)'/g,
      ),
    ).map((m) => m[1]);
    expect(insufficient).toEqual([
      'Advice unavailable: insufficient source',
      'Avis impossible : source insuffisante',
      'Advies onmogelijk: onvoldoende bron',
    ]);
  });

  it('validates exhibit Decision-1 advisories and preserves conflict & insufficient_source states', () => {
    const qid = 'lclaim-' + '7'.repeat(32);
    const validExhibit = {
      schema: 'caseproof-exhibit-decision1-advisory-v1',
      snapshot_hash: scope.snapshot,
      brief_id: scope.briefId,
      queue_item_id: qid,
      state: 'advisory_only',
      exhibit_filename: 'Piece-01.pdf',
      pdf_page: 2,
      tier1_override_permitted: false,
      legal_support_verified: false,
      release_authorized: false,
      advisory: {
        disposition: 'no_issue_suggested',
        draft_span: { start: 0, end: 5, quote: 'draft' },
        source_span: { start: 0, end: 10, quote: 'Total dû :' },
      },
      tier1_projection: {
        tier1_status: 'FAIL',
        tier1_rejected: true,
        tier1_verdict_unchanged: true,
        tier1_override_permitted: false,
        ai_conflict_with_tier1_rejection: true,
      },
    };
    const parsed = parseExhibitDecision1Advisory(validExhibit, scope, qid);
    expect(parsed?.state).toBe('advisory_only');
    if (parsed?.state === 'advisory_only') {
      expect(parsed.aiConflictWithTier1Rejection).toBe(true);
      expect(parsed.pdfPage).toBe(2);
    }
    // Rejects stale snapshot and authority tampering.
    expect(
      parseExhibitDecision1Advisory(
        { ...validExhibit, snapshot_hash: '0'.repeat(64) },
        scope,
        qid,
      ),
    ).toBeNull();
    expect(
      parseExhibitDecision1Advisory(
        { ...validExhibit, tier1_override_permitted: true },
        scope,
        qid,
      ),
    ).toBeNull();
    // Recognizes insufficient_source abstention cleanly.
    const abstained = parseExhibitDecision1Advisory(
      {
        schema: 'caseproof-exhibit-decision1-advisory-v1',
        snapshot_hash: scope.snapshot,
        brief_id: scope.briefId,
        queue_item_id: qid,
        state: 'not_evaluated',
        reason: 'unreliable_ocr_or_visual_conflict',
        ui_status: 'insufficient_source',
        tier1_override_permitted: false,
        legal_support_verified: false,
        release_authorized: false,
      },
      scope,
      qid,
    );
    expect(abstained).toEqual({
      state: 'not_evaluated',
      reason: 'unreliable_ocr_or_visual_conflict',
      uiStatus: 'insufficient_source',
    });
  });
});
