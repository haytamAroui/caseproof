export type ClaimCoverageScope = {
  caseId: string;
  briefId: string;
  snapshot: string;
  draftHash: string;
};

type NearbyReference = {
  id: string;
  text: string;
  direction: 'before' | 'after';
};

type ReviewCue = 'legal_effect' | 'factual_dispute';

function isReviewCue(value: unknown): value is ReviewCue {
  return value === 'legal_effect' || value === 'factual_dispute';
}

type Passage = {
  id: string;
  text: string;
  referenceDetected: boolean;
  nearby: NearbyReference[];
  reviewCues: ReviewCue[];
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
  const scoped: {
    id: string;
    text: string;
    referenceDetected: boolean;
    nearbyIds: string[];
    reviewCues: ReviewCue[];
    region: string;
    regionHash: string;
    start: number;
    end: number;
  }[] = [];
  for (const candidate of data.candidates) {
    const row = record(candidate);
    if (
      !row ||
      typeof row.claim_id !== 'string' ||
      !/^claim-[0-9a-f]{24}$/.test(row.claim_id) ||
      seen.has(row.claim_id) ||
      typeof row.region !== 'string' ||
      !row.region ||
      typeof row.region_sha256 !== 'string' ||
      !/^[a-f0-9]{64}$/.test(row.region_sha256) ||
      !Array.isArray(row.nearby_reference_ids) ||
      row.nearby_reference_ids.length > 2 ||
      !row.nearby_reference_ids.every(
        (id: unknown) => typeof id === 'string',
      ) ||
      new Set(row.nearby_reference_ids).size !==
        row.nearby_reference_ids.length ||
      !Array.isArray(row.review_cues) ||
      row.review_cues.length > 2 ||
      !row.review_cues.every(isReviewCue) ||
      new Set(row.review_cues).size !== row.review_cues.length ||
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
    scoped.push({
      id: row.claim_id,
      text: row.text,
      referenceDetected: row.reference_hint === 'detected',
      nearbyIds: row.nearby_reference_ids,
      reviewCues: row.review_cues,
      region: row.region,
      regionHash: row.region_sha256,
      start: row.start,
      end: row.end,
    });
  }
  const passages: Passage[] = scoped.map((row, i) => {
    const nearby: NearbyReference[] = [];
    for (const id of row.nearbyIds) {
      const before = scoped[i - 1];
      const after = scoped[i + 1];
      const direction = before?.id === id ? 'before' : 'after';
      const other = direction === 'before' ? before : after;
      const gap = other
        ? direction === 'before'
          ? row.start - other.end
          : other.start - row.end
        : -1;
      if (
        row.referenceDetected ||
        !other ||
        other.id !== id ||
        !other.referenceDetected ||
        other.region !== row.region ||
        other.regionHash !== row.regionHash ||
        gap <= 0 ||
        gap > 64
      )
        throw new Error('Unsupported nearby reference context');
      nearby.push({ id, text: other.text, direction });
    }
    return {
      id: row.id,
      text: row.text,
      referenceDetected: row.referenceDetected,
      nearby,
      reviewCues: row.reviewCues,
    };
  });
  return {
    passages,
    partial: coverage.status === 'partial',
    omitted: coverage.omitted_candidate_segments,
    unscanned: coverage.unscanned_parts.length,
  };
}
