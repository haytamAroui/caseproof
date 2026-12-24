import { useState } from 'react';
import type { DossierView, FindingView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { Button, Notice } from '../../shared/ui';
import { WordParagraphScope } from '../../shared/ui/WordParagraphScope';
import { findingReasons } from './comparison';

type DeltaFilter = 'changed_unresolved' | 'all_previous' | 'all_rechecked';

type FindingDeltaStatus =
  | 'resolved'
  | 'newly_broken'
  | 'changed'
  | 'added'
  | 'removed'
  | 'still_unresolved'
  | 'unchanged_clean';

function isUnresolved(f: FindingView): boolean {
  return (
    f.identity !== 'resolved' ||
    f.page_mapping !== 'mapped' ||
    f.fidelity !== 'exact_match' ||
    f.support === 'contradicted' ||
    f.support === 'qualified'
  );
}

function classifyDelta(
  prev: FindingView | undefined,
  curr: FindingView | undefined,
): FindingDeltaStatus {
  if (!prev && curr) {
    return isUnresolved(curr) ? 'newly_broken' : 'added';
  }
  if (prev && !curr) {
    // Missing references after recheck may have been re-identified or deleted;
    // never classify them as resolved without direct inspection.
    return 'removed';
  }
  if (!prev || !curr) return 'unchanged_clean';
  const prevBad = isUnresolved(prev);
  const currBad = isUnresolved(curr);
  const sameDims =
    prev.identity === curr.identity &&
    prev.page_mapping === curr.page_mapping &&
    prev.fidelity === curr.fidelity &&
    prev.support === curr.support &&
    prev.pdf_page === curr.pdf_page &&
    prev.source_version_id === curr.source_version_id &&
    prev.literal === curr.literal &&
    prev.quoted_text === curr.quoted_text &&
    prev.identity_reason === curr.identity_reason &&
    prev.page_mapping_reason === curr.page_mapping_reason &&
    JSON.stringify(prev.page_spaces ?? null) ===
      JSON.stringify(curr.page_spaces ?? null) &&
    JSON.stringify(prev.literal_assessment ?? null) ===
      JSON.stringify(curr.literal_assessment ?? null) &&
    JSON.stringify(prev.visual_assessment ?? null) ===
      JSON.stringify(curr.visual_assessment ?? null);
  if (prevBad && !currBad) return 'resolved';
  if (!prevBad && currBad) return 'newly_broken';
  if (!sameDims) return 'changed';
  if (currBad) return 'still_unresolved';
  return 'unchanged_clean';
}

function statusLabelKey(status: FindingDeltaStatus) {
  switch (status) {
    case 'resolved':
      return 'recheckStatusResolved' as const;
    case 'newly_broken':
      return 'recheckStatusNewlyBroken' as const;
    case 'changed':
      return 'recheckStatusChanged' as const;
    case 'added':
      return 'recheckStatusAdded' as const;
    case 'removed':
      return 'recheckStatusRemoved' as const;
    case 'still_unresolved':
      return 'recheckStatusStillUnresolved' as const;
    case 'unchanged_clean':
      return 'recheckStatusUnchanged' as const;
  }
}

/**
 * Delta-first recheck comparison (M4.1 / UX-09).
 * Surfaces changed and unresolved findings first; raw JSON coverage and hashes
 * stay accessible inside an expandable technical details disclosure.
 */
export function RecheckDeltaTable({
  caseId,
  previous,
  current,
  onOpenFinding,
}: {
  caseId: string;
  previous: DossierView;
  current: DossierView;
  onOpenFinding: (url: string) => void;
}) {
  const { t, stateLabel } = useLocale();
  const [filter, setFilter] = useState<DeltaFilter>('changed_unresolved');

  const prevById = new Map(previous.findings.map((f) => [f.reference_id, f]));
  const currById = new Map(current.findings.map((f) => [f.reference_id, f]));
  const orderedIds = Array.from(
    new Set([
      ...current.findings.map((f) => f.reference_id),
      ...previous.findings.map((f) => f.reference_id),
    ]),
  );

  const rows = orderedIds.map((id) => {
    const prev = prevById.get(id);
    const curr = currById.get(id);
    return { id, prev, curr, status: classifyDelta(prev, curr) };
  });

  const counts = {
    changed: rows.filter((r) => r.status === 'changed' || r.status === 'added')
      .length,
    resolved: rows.filter((r) => r.status === 'resolved').length,
    newly_broken: rows.filter((r) => r.status === 'newly_broken').length,
    still_unresolved: rows.filter((r) => r.status === 'still_unresolved')
      .length,
    removed: rows.filter((r) => r.status === 'removed').length,
  };

  const visibleRows = rows.filter((row) => {
    if (filter === 'all_previous') return Boolean(row.prev);
    if (filter === 'all_rechecked') return Boolean(row.curr);
    return row.status !== 'unchanged_clean';
  });

  const openUrl = (report: DossierView, refId: string) =>
    `/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(report.brief_id)}?snapshot=${encodeURIComponent(report.snapshot_hash)}&finding=${encodeURIComponent(refId)}`;

  return (
    <section
      className="recheck-delta-section"
      aria-label={t('recheckDeltaAria')}
    >
      <Notice>{t('recheckNoTransferNotice')}</Notice>
      <div className="inventory-summary-strip tabular-nums" role="status">
        <span>
          <strong>{counts.changed}</strong> {t('recheckCountChanged')}
        </span>
        <span>
          <strong>{counts.resolved}</strong> {t('recheckCountResolved')}
        </span>
        <span>
          <strong>{counts.newly_broken}</strong> {t('recheckCountNewlyBroken')}
        </span>
        <span>
          <strong>{counts.still_unresolved}</strong>{' '}
          {t('recheckCountStillUnresolved')}
        </span>
        <span>
          <strong>{counts.removed}</strong> {t('recheckCountRemoved')}
        </span>
      </div>
      <div
        className="catalog-actions"
        role="group"
        aria-label={t('recheckFilterAria')}
      >
        {(
          [
            ['changed_unresolved', t('recheckFilterChanged')],
            [
              'all_previous',
              `${t('recheckFilterAllPrev')} (${previous.findings.length})`,
            ],
            [
              'all_rechecked',
              `${t('recheckFilterAllCurr')} (${current.findings.length})`,
            ],
          ] as const
        ).map(([kind, label]) => (
          <button
            key={kind}
            type="button"
            className="button button-secondary button-compact"
            aria-pressed={filter === kind}
            onClick={() => setFilter(kind)}
          >
            {label}
          </button>
        ))}
      </div>
      {visibleRows.length === 0 ? (
        <p className="small">{t('recheckEmptyFilter')}</p>
      ) : (
        <div className="intake-table-scroll">
          <table className="intake-table">
            <thead>
              <tr>
                <th>{t('recheckColStatus')}</th>
                <th>{t('recheckColRef')}</th>
                <th>{t('recheckColPrev')}</th>
                <th>{t('recheckColCurr')}</th>
                <th>{t('recheckColInspect')}</th>
              </tr>
            </thead>
            <tbody>
              {visibleRows.map(({ id, prev, curr, status }) => {
                const target = curr ?? prev;
                return (
                  <tr key={id} data-delta-status={status}>
                    <td>
                      <strong>{t(statusLabelKey(status))}</strong>
                    </td>
                    <td>
                      {target?.literal ?? id}
                      <div className="small">
                        <code>{id}</code>
                      </div>
                    </td>
                    <td className="small">
                      {prev ? (
                        <>
                          {stateLabel(prev.identity, 'identity')} ·{' '}
                          {stateLabel(prev.page_mapping, 'page_mapping')} ·{' '}
                          {stateLabel(prev.fidelity, 'fidelity')} ·{' '}
                          {stateLabel(prev.support, 'support')}
                          {findingReasons(prev).length > 0 && (
                            <ul
                              aria-label={`Reasons for ${id} in Previous report`}
                            >
                              {findingReasons(prev).map(([name, reason]) => (
                                <li key={name}>
                                  {name}: {reason}
                                </li>
                              ))}
                            </ul>
                          )}
                        </>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="small">
                      {curr ? (
                        <>
                          {stateLabel(curr.identity, 'identity')} ·{' '}
                          {stateLabel(curr.page_mapping, 'page_mapping')} ·{' '}
                          {stateLabel(curr.fidelity, 'fidelity')} ·{' '}
                          {stateLabel(curr.support, 'support')}
                          {findingReasons(curr).length > 0 && (
                            <ul
                              aria-label={`Reasons for ${id} in Rechecked report`}
                            >
                              {findingReasons(curr).map(([name, reason]) => (
                                <li key={name}>
                                  {name}: {reason}
                                </li>
                              ))}
                            </ul>
                          )}
                        </>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>
                      <div className="catalog-actions">
                        {prev && (
                          <Button
                            className="button-secondary button-compact"
                            onClick={() => onOpenFinding(openUrl(previous, id))}
                          >
                            {t('recheckOpenPrevPrefix')} {id}{' '}
                            {t('recheckOpenPrevSuffix')}
                          </Button>
                        )}
                        {curr && (
                          <Button
                            className="button-secondary button-compact"
                            onClick={() => onOpenFinding(openUrl(current, id))}
                          >
                            {t('recheckOpenPrevPrefix')} {id}{' '}
                            {t('recheckOpenCurrSuffix')}
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <details className="recheck-tech-details">
        <summary>{t('recheckTechDetailsSummary')}</summary>
        {(
          [
            ['Previous report', previous],
            ['Rechecked report', current],
          ] as const
        ).map(([label, report]) => (
          <section key={report.snapshot_hash}>
            <h4>{label}</h4>
            <p className="small">
              Draft: <code>{report.brief_id}</code> · Snapshot:{' '}
              <code>{report.snapshot_hash}</code>
            </p>
            <WordParagraphScope value={report.coverage.word_paragraph_scan} />
            <pre>{JSON.stringify(report.coverage, null, 2)}</pre>
          </section>
        ))}
      </details>
    </section>
  );
}
