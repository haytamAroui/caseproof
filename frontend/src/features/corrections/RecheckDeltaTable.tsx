import { useState } from 'react';
import type { DossierView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { Button, Notice } from '../../shared/ui';
import { WordParagraphScope } from '../../shared/ui/WordParagraphScope';
import { findingReasons } from './comparison';
import {
  buildRecheckRows,
  type DriftRow,
  type FindingDeltaStatus,
} from './deltaRows';

type DeltaFilter = 'changed_unresolved' | 'all_previous' | 'all_rechecked';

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
    case 'uncertain':
      return null;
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
  drift,
  onOpenFinding,
}: {
  caseId: string;
  previous: DossierView;
  current: DossierView;
  drift: readonly DriftRow[] | null;
  onOpenFinding: (url: string) => void;
}) {
  const { t, stateLabel, locale } = useLocale();
  const uncertainLabel = {
    en: 'Uncertain correspondence — inspect both',
    fr: 'Correspondance incertaine : examiner les deux rapports',
    nl: 'Onzekere overeenkomst: controleer beide verslagen',
  }[locale];
  const uncertainCount = { en: 'uncertain', fr: 'incertains', nl: 'onzeker' }[
    locale
  ];
  const resolvedLabel = {
    en: 'Objective defect no longer observed',
    fr: 'Écart objectif non reproduit',
    nl: 'Objectieve afwijking niet opnieuw vastgesteld',
  }[locale];
  const [filter, setFilter] = useState<DeltaFilter>('changed_unresolved');

  const rows = buildRecheckRows(previous.findings, current.findings, drift);

  const counts = {
    changed: rows.filter((r) => r.status === 'changed' || r.status === 'added')
      .length,
    resolved: rows.filter((r) => r.status === 'resolved').length,
    newly_broken: rows.filter((r) => r.status === 'newly_broken').length,
    still_unresolved: rows.filter((r) => r.status === 'still_unresolved')
      .length,
    removed: rows.filter((r) => r.status === 'removed').length,
    uncertain: rows.filter((r) => r.status === 'uncertain').length,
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
          <strong>{counts.resolved}</strong> {resolvedLabel}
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
        <span>
          <strong>{counts.uncertain}</strong> {uncertainCount}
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
                const key = statusLabelKey(status);
                return (
                  <tr key={id} data-delta-status={status}>
                    <td>
                      <strong>
                        {status === 'resolved'
                          ? resolvedLabel
                          : key
                            ? t(key)
                            : uncertainLabel}
                      </strong>
                    </td>
                    <td>
                      {target?.literal}
                      <div className="small">
                        {prev && <code>{prev.reference_id}</code>}
                        {prev &&
                          curr &&
                          prev.reference_id !== curr.reference_id &&
                          ' → '}
                        {curr && curr.reference_id !== prev?.reference_id && (
                          <code>{curr.reference_id}</code>
                        )}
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
                              aria-label={`Reasons for ${prev.reference_id} in Previous report`}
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
                              aria-label={`Reasons for ${curr.reference_id} in Rechecked report`}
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
                            onClick={() =>
                              onOpenFinding(
                                openUrl(previous, prev.reference_id),
                              )
                            }
                          >
                            {t('recheckOpenPrevPrefix')} {prev.reference_id}{' '}
                            {t('recheckOpenPrevSuffix')}
                          </Button>
                        )}
                        {curr && (
                          <Button
                            className="button-secondary button-compact"
                            onClick={() =>
                              onOpenFinding(openUrl(current, curr.reference_id))
                            }
                          >
                            {t('recheckOpenPrevPrefix')} {curr.reference_id}{' '}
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
