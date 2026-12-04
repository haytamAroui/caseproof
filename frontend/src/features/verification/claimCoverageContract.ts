export type ClaimCoverageScope = {
  caseId: string;
  briefId: string;
  snapshot: string;
  draftHash: string;
};

type Passage = {
  id: string;
  text: string;
  referenceDetected: boolean;
};

function record(raw: unknown): Record<string, unknown> | null {
  return raw !== null && typeof raw === 'object' && !Array.isArray(raw)
    ? (raw as Record<string, unknown>)
    : null;
}

function isCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
}

export function parseClaimCoverage(raw: unknown, scope: ClaimCoverageScope) {
  const data = record(raw);
  if (
    !data ||
    data.schema !== 'caseproof-claim-candidates-v2' ||
    data.case_id !== scope.caseId ||
    data.brief_id !== scope.briefId ||
    data.snapshot_hash !== scope.snapshot ||
    data.original_sha256 !== scope.draftHash ||
    data.segmentation_version !== 'nl-fr-conservative-segments-v3' ||
    !Array.isArray(data.candidates) ||
    data.candidates.length > 256
  )
    throw new Error('Unsupported or stale passage coverage');
  const coverage = record(data.coverage);
  if (
    !coverage ||
    coverage.scope !== 'supported_docx_text_regions_only' ||
    coverage.claim_semantics_assessed !== false ||
    coverage.factual_claim_recall_measured !== false ||
    coverage.claim_review_coverage_measured !== false ||
    coverage.candidate_count !== data.candidates.length ||
    !isCount(coverage.omitted_candidate_segments) ||
    !Array.isArray(coverage.unscanned_parts) ||
    !coverage.unscanned_parts.every(
      (part: unknown) => typeof part === 'string',
    ) ||
    typeof coverage.text_coverage_complete !== 'boolean' ||
    coverage.status !==
      (!coverage.text_coverage_complete ||
      coverage.omitted_candidate_segments > 0 ||
      coverage.unscanned_parts.length > 0
        ? 'partial'
        : 'text_scanned')
  )
    throw new Error('Unsupported passage coverage counters');
  const seen = new Set<string>();
  const passages: Passage[] = [];
  for (const candidate of data.candidates) {
    const row = record(candidate);
    if (
      !row ||
      typeof row.claim_id !== 'string' ||
      !/^claim-[0-9a-f]{24}$/.test(row.claim_id) ||
      seen.has(row.claim_id) ||
      typeof row.text !== 'string' ||
      !row.text.trim() ||
      !isCount(row.start) ||
      !isCount(row.end) ||
      row.end - row.start !== Array.from(row.text).length ||
      row.end - row.start > 1200 ||
      row.semantic_support !== 'not_assessed' ||
      row.claim_classification !== 'not_assessed' ||
      row.source_link_status !== 'not_searched' ||
      (row.reference_hint !== 'detected' &&
        row.reference_hint !== 'not_detected')
    )
      throw new Error('Unsupported passage coverage row');
    seen.add(row.claim_id);
    passages.push({
      id: row.claim_id,
      text: row.text,
      referenceDetected: row.reference_hint === 'detected',
    });
  }
  return {
    passages,
    partial: coverage.status === 'partial',
    omitted: coverage.omitted_candidate_segments,
    unscanned: coverage.unscanned_parts.length,
  };
}
