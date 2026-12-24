import { useState } from 'react';
import { workbenchCopy } from './workbenchCopy';
import { useLocale, type ResultCategory } from '../../shared/i18n';
import { IconTone } from '../../shared/ui';
import {
  TRIAGE_TONE,
  type FilterableFailureBannerKind,
} from './triageCategory';

function shortHash(hash: string): string {
  if (hash.length <= 12) return hash;
  return `${hash.slice(0, 4)}…${hash.slice(-4)}`;
}

function CopyableHash({ label, hash }: { label: string; hash: string }) {
  const { t } = useLocale();
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(hash);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  }

  return (
    <span className="overview-hash-item">
      <span className="small">{label}</span>{' '}
      <code className="hash-chip" title={hash}>
        {shortHash(hash)}
      </code>
      <button
        type="button"
        className="button button-ghost button-compact overview-copy-btn"
        aria-label={`${t('wbCopyHash')} ${label}`}
        onClick={() => void copy()}
      >
        {copied ? t('wbCopiedHash') : t('wbCopyHash')}
      </button>
    </span>
  );
}

/**
 * Compact Matter/Revision provenance strip and canonical category count bar (§6.3a, UX-07).
 * Never shows percentages or a global "verified" badge.
 */
export function ReportOverviewBar({
  snapshotHash,
  corpusHash,
  matterTitle,
  revisionId,
  draftFilename,
  legalCount,
  unknownLegalCount,
  triageCounts,
  showCounts,
  activeFilter,
  onToggleCategory,
}: {
  snapshotHash: string;
  matterTitle?: string | undefined;
  revisionId?: string | undefined;
  draftFilename?: unknown;
  legalCount?: number | undefined;
  unknownLegalCount?: number | undefined;
  corpusHash?: string | null | undefined;
  triageCounts: Record<ResultCategory, number>;
  showCounts: boolean;
  activeFilter:
    'attention' | 'all' | ResultCategory | FilterableFailureBannerKind;
  onToggleCategory: (category: ResultCategory) => void;
}) {
  const { t, locale, categoryLabel } = useLocale();
  const copy = workbenchCopy[locale];

  return (
    <div className="report-overview-bar">
      <div className="report-provenance-line">
        {matterTitle && (
          <span>
            {copy.matter}: <strong>{matterTitle}</strong>
          </span>
        )}
        {revisionId && (
          <span className="small" title={revisionId}>
            {copy.revision}:{' '}
            {typeof draftFilename === 'string' && draftFilename
              ? draftFilename + ' · '
              : ''}
            <code>{shortHash(revisionId)}</code>
          </span>
        )}
        <CopyableHash label={t('wbSnapshotShortLabel')} hash={snapshotHash} />
        {corpusHash && (
          <CopyableHash label={t('wbCorpusShortLabel')} hash={corpusHash} />
        )}
      </div>
      {(legalCount !== undefined || unknownLegalCount !== undefined) && (
        <p className="small">
          {copy.legal}: {legalCount ?? '—'}
          {unknownLegalCount !== undefined && (
            <>
              {' '}
              · {copy.legalNotExamined}: {unknownLegalCount}
            </>
          )}
        </p>
      )}
      {showCounts && <p className="small">{copy.exhibits}</p>}
      {showCounts && (
        <div
          className="legal-kpi-strip report-triage-strip report-overview-counts"
          role="group"
          aria-label={t('triageSummaryLabel')}
        >
          {(
            [
              ['ecart', triageCounts.ecart],
              ['impossible', triageCounts.impossible],
              ['appreciation', triageCounts.appreciation],
              ['correspondance', triageCounts.correspondance],
            ] as const
          ).map(([category, count]) => (
            <button
              key={category}
              type="button"
              className="legal-kpi"
              data-tone={TRIAGE_TONE[category]}
              aria-pressed={activeFilter === category}
              onClick={() => onToggleCategory(category)}
            >
              <span className="legal-kpi-count">
                <IconTone tone={TRIAGE_TONE[category]} size={14} /> {count}
              </span>
              <span className="legal-kpi-label">{categoryLabel(category)}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
