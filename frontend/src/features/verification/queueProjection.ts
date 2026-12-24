import type { FindingView } from '../../shared/api';
import type { ResultCategory } from '../../shared/i18n';
import {
  matchesFailureBanner,
  TRIAGE_PRIORITY,
  triageCategoryOf,
  type FilterableFailureBannerKind,
} from './triageCategory';

export type QueueFilter =
  'attention' | 'all' | ResultCategory | FilterableFailureBannerKind;

export function findingNeedsAttention(finding: FindingView): boolean {
  return (
    finding.identity !== 'resolved' ||
    finding.page_mapping !== 'mapped' ||
    finding.fidelity !== 'exact_match' ||
    finding.support !== 'supported'
  );
}

/**
 * Single canonical comparator for queue order, pagination, keyboard j/k,
 * next-finding navigation, and coverage deep-link page resolution (UX-02).
 * Uses stable original-index tie-breaking so order never drifts across renders.
 */
export function sortFindingsCanonical(
  findings: readonly FindingView[],
): FindingView[] {
  return findings
    .map((finding, originalIndex) => ({ finding, originalIndex }))
    .sort((a, b) => {
      const priorityDelta =
        TRIAGE_PRIORITY[triageCategoryOf(a.finding)] -
        TRIAGE_PRIORITY[triageCategoryOf(b.finding)];
      return priorityDelta !== 0
        ? priorityDelta
        : a.originalIndex - b.originalIndex;
    })
    .map(({ finding }) => finding);
}

export function matchesQueueFilter(
  finding: FindingView,
  filter: QueueFilter,
): boolean {
  if (filter === 'all') return true;
  if (filter === 'attention') return findingNeedsAttention(finding);
  if (
    filter === 'inventory_unconfirmed' ||
    filter === 'pagination_unmapped' ||
    filter === 'ocr_unreliable'
  ) {
    return matchesFailureBanner(finding, filter);
  }
  return triageCategoryOf(finding) === filter;
}

export type QueueProjection = {
  orderedAll: FindingView[];
  filtered: FindingView[];
  totalPages: number;
  page: number;
  pageSize: number;
  visible: FindingView[];
  /**
   * Resolves the exact queue page for a reference using the same canonical
   * ordering as display, resetting filters only when the current filter/search
   * excludes the target.
   */
  resolveTarget: (referenceId: string) => {
    page: number;
    resetFilters: boolean;
    index: number;
  } | null;
};

export function buildQueueProjection(
  findings: readonly FindingView[],
  options: {
    filter: QueueFilter;
    search: string;
    rawPage: number;
    pageSize?: number;
  },
): QueueProjection {
  const pageSize = options.pageSize ?? 50;
  const orderedAll = sortFindingsCanonical(findings);
  const needle = options.search.toLocaleLowerCase();
  const filtered = orderedAll
    .filter((finding) => matchesQueueFilter(finding, options.filter))
    .filter((finding) =>
      needle ? finding.literal.toLocaleLowerCase().includes(needle) : true,
    );
  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const page =
    Number.isInteger(options.rawPage) && options.rawPage >= 0
      ? Math.min(options.rawPage, totalPages - 1)
      : 0;
  const visible = filtered.slice(page * pageSize, (page + 1) * pageSize);

  function resolveTarget(referenceId: string) {
    const filteredIndex = filtered.findIndex(
      (item) => item.reference_id === referenceId,
    );
    if (filteredIndex >= 0) {
      return {
        page: Math.floor(filteredIndex / pageSize),
        resetFilters: false,
        index: filteredIndex,
      };
    }
    const allIndex = orderedAll.findIndex(
      (item) => item.reference_id === referenceId,
    );
    if (allIndex < 0) return null;
    return {
      page: Math.floor(allIndex / pageSize),
      resetFilters: true,
      index: allIndex,
    };
  }

  return {
    orderedAll,
    filtered,
    totalPages,
    page,
    pageSize,
    visible,
    resolveTarget,
  };
}
