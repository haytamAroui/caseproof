export type CrossExhibitFamily = 'payment' | 'expert' | 'contract';
export type CrossExhibitResolution =
  | 'contradictory_evidence'
  | 'unresolved_warning'
  | 'corroborated_across_exhibits';
export type CrossExhibitChronology =
  'dated_sequence' | 'partial_dates' | 'undated_order_uncertain';

export interface CrossExhibitAmount {
  value: string;
  currency: string;
}

export interface CrossExhibitEvent {
  exhibitLabel: string;
  sourceId: string;
  versionId: string;
  sourceSha256: string;
  pdfPage: number;
  start: number;
  end: number;
  excerpt: string;
  role: string;
  eventDate: string | null;
  amounts: CrossExhibitAmount[];
  transactionIds: string[];
  parties: string[];
  textOrigin: 'pdf_text_layer' | 'reliable_ocr_scan';
}

export interface CrossExhibitCluster {
  clusterId: string;
  family: CrossExhibitFamily;
  resolution: CrossExhibitResolution;
  humanReviewRequired: true;
  chronologyStatus: CrossExhibitChronology;
  reasonCodes: string[];
  matchedTransactionIds: string[];
  matchedAmounts: CrossExhibitAmount[];
  matchedParties: string[];
  linkedFindingIds: string[];
  events: CrossExhibitEvent[];
}

export interface CrossExhibitExcludedSource {
  versionId: string;
  exhibitLabel: string;
  pdfPage: number | null;
  reason: string;
}

export interface CrossExhibitReconciliationView {
  sourcesScanned: number;
  pagesScanned: number;
  eventsExtracted: number;
  truncated: boolean;
  contradictoryClusters: number;
  warningClusters: number;
  corroboratedClusters: number;
  omittedClusters: number;
  excludedSources: CrossExhibitExcludedSource[];
  clusters: CrossExhibitCluster[];
}

const FAMILIES = new Set<string>(['payment', 'expert', 'contract']);
const RESOLUTIONS = new Set<string>([
  'contradictory_evidence',
  'unresolved_warning',
  'corroborated_across_exhibits',
]);
const CHRONOLOGIES = new Set<string>([
  'dated_sequence',
  'partial_dates',
  'undated_order_uncertain',
]);
const ORIGINS = new Set<string>(['pdf_text_layer', 'reliable_ocr_scan']);
const DECIMAL_RE = /^\d+\.\d{2}$/;
const SHA256_RE = /^[0-9a-f]{64}$/;

const asRecord = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;

const isCount = (value: unknown): value is number =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;

const isStringList = (value: unknown, maxLen: number): value is string[] =>
  Array.isArray(value) &&
  value.length <= maxLen &&
  value.every((item) => typeof item === 'string' && item.length <= 200);

function parseAmounts(value: unknown): CrossExhibitAmount[] | null {
  if (!Array.isArray(value) || value.length > 50) return null;
  const out: CrossExhibitAmount[] = [];
  for (const item of value) {
    const rec = asRecord(item);
    if (
      !rec ||
      typeof rec.value !== 'string' ||
      !DECIMAL_RE.test(rec.value) ||
      typeof rec.currency !== 'string' ||
      !/^[A-Z]{3}$/.test(rec.currency)
    )
      return null;
    out.push({ value: rec.value, currency: rec.currency });
  }
  return out;
}

export function parseCrossExhibitReconciliation(
  input: unknown,
): CrossExhibitReconciliationView | null {
  const data = asRecord(input);
  if (
    !data ||
    data.schema !== 'caseproof-cross-exhibit-reconciliation-v1' ||
    data.rules !== 'cross-exhibit-reconciliation-v1' ||
    !isCount(data.sources_scanned) ||
    !isCount(data.pages_scanned) ||
    !isCount(data.events_extracted) ||
    typeof data.truncated !== 'boolean' ||
    !isCount(data.contradictory_clusters) ||
    !isCount(data.warning_clusters) ||
    !isCount(data.corroborated_clusters) ||
    !isCount(data.omitted_clusters) ||
    !Array.isArray(data.excluded_sources) ||
    data.excluded_sources.length > 1000 ||
    !Array.isArray(data.clusters) ||
    data.clusters.length > 100
  )
    return null;

  const excludedSources: CrossExhibitExcludedSource[] = [];
  for (const raw of data.excluded_sources) {
    const rec = asRecord(raw);
    if (
      !rec ||
      typeof rec.version_id !== 'string' ||
      rec.version_id.length > 200 ||
      typeof rec.exhibit_label !== 'string' ||
      rec.exhibit_label.length > 200 ||
      !(
        rec.pdf_page === null ||
        (isCount(rec.pdf_page) && rec.pdf_page >= 1)
      ) ||
      typeof rec.reason !== 'string' ||
      rec.reason.length > 160
    )
      return null;
    excludedSources.push({
      versionId: rec.version_id,
      exhibitLabel: rec.exhibit_label,
      pdfPage: rec.pdf_page,
      reason: rec.reason,
    });
  }

  const clusters: CrossExhibitCluster[] = [];
  for (const rawCluster of data.clusters) {
    const rec = asRecord(rawCluster);
    if (
      !rec ||
      typeof rec.cluster_id !== 'string' ||
      rec.cluster_id.length === 0 ||
      rec.cluster_id.length > 80 ||
      typeof rec.family !== 'string' ||
      !FAMILIES.has(rec.family) ||
      typeof rec.resolution !== 'string' ||
      !RESOLUTIONS.has(rec.resolution) ||
      rec.human_review_required !== true ||
      typeof rec.chronology_status !== 'string' ||
      !CHRONOLOGIES.has(rec.chronology_status) ||
      !isStringList(rec.reason_codes, 20) ||
      !isStringList(rec.matched_transaction_ids, 50) ||
      !isStringList(rec.matched_parties, 50) ||
      !isStringList(rec.linked_finding_ids, 100) ||
      !Array.isArray(rec.events) ||
      rec.events.length < 2 ||
      rec.events.length > 200
    )
      return null;
    const matchedAmounts = parseAmounts(rec.matched_amounts);
    if (!matchedAmounts) return null;

    const events: CrossExhibitEvent[] = [];
    for (const rawEvent of rec.events) {
      const ev = asRecord(rawEvent);
      if (
        !ev ||
        typeof ev.exhibit_label !== 'string' ||
        !ev.exhibit_label ||
        ev.exhibit_label.length > 200 ||
        typeof ev.source_id !== 'string' ||
        !ev.source_id ||
        ev.source_id.length > 200 ||
        typeof ev.version_id !== 'string' ||
        !ev.version_id ||
        ev.version_id.length > 200 ||
        typeof ev.source_sha256 !== 'string' ||
        !SHA256_RE.test(ev.source_sha256) ||
        !isCount(ev.pdf_page) ||
        ev.pdf_page < 1 ||
        !isCount(ev.start) ||
        !isCount(ev.end) ||
        ev.end < ev.start ||
        typeof ev.excerpt !== 'string' ||
        !ev.excerpt ||
        ev.excerpt.length > 400 ||
        typeof ev.role !== 'string' ||
        !ev.role ||
        ev.role.length > 80 ||
        !(
          ev.event_date === null ||
          (typeof ev.event_date === 'string' &&
            /^\d{4}-\d{2}-\d{2}$/.test(ev.event_date))
        ) ||
        !isStringList(ev.transaction_ids, 50) ||
        !isStringList(ev.parties, 50) ||
        typeof ev.text_origin !== 'string' ||
        !ORIGINS.has(ev.text_origin)
      )
        return null;
      const amounts = parseAmounts(ev.amounts);
      if (!amounts) return null;
      events.push({
        exhibitLabel: ev.exhibit_label,
        sourceId: ev.source_id,
        versionId: ev.version_id,
        sourceSha256: ev.source_sha256,
        pdfPage: ev.pdf_page,
        start: ev.start,
        end: ev.end,
        excerpt: ev.excerpt,
        role: ev.role,
        eventDate: ev.event_date,
        amounts,
        transactionIds: ev.transaction_ids,
        parties: ev.parties,
        textOrigin: ev.text_origin as CrossExhibitEvent['textOrigin'],
      });
    }

    clusters.push({
      clusterId: rec.cluster_id,
      family: rec.family as CrossExhibitFamily,
      resolution: rec.resolution as CrossExhibitResolution,
      humanReviewRequired: true,
      chronologyStatus: rec.chronology_status as CrossExhibitChronology,
      reasonCodes: rec.reason_codes,
      matchedTransactionIds: rec.matched_transaction_ids,
      matchedAmounts,
      matchedParties: rec.matched_parties,
      linkedFindingIds: rec.linked_finding_ids,
      events,
    });
  }

  return {
    sourcesScanned: data.sources_scanned,
    pagesScanned: data.pages_scanned,
    eventsExtracted: data.events_extracted,
    truncated: data.truncated,
    contradictoryClusters: data.contradictory_clusters,
    warningClusters: data.warning_clusters,
    corroboratedClusters: data.corroborated_clusters,
    omittedClusters: data.omitted_clusters,
    excludedSources,
    clusters,
  };
}
