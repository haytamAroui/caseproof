import { useState } from 'react';
import type { DossierView, FindingView } from '../../shared/api';
import { Button, Notice } from '../../shared/ui';
import { WordParagraphScope } from '../../shared/ui/WordParagraphScope';
import { findingReasons } from './comparison';

type DeltaFilter = 'changed_unresolved' | 'all_previous' | 'all_rechecked';

type FindingDeltaStatus =
  | 'resolved'
  | 'newly_broken'
  | 'changed'
  | 'still_unresolved'
  | 'unchanged_clean';

function isUnresolved(f: FindingView): boolean {
  return (
    f.identity !== 'resolved' ||
    f.page_mapping !== 'mapped' ||
    f.fidelity !== 'exact_match'
  );
}

function classifyDelta(
  prev: FindingView | undefined,
  curr: FindingView | undefined,
): FindingDeltaStatus {
  if (!prev && curr) {
    return isUnresolved(curr) ? 'newly_broken' : 'changed';
  }
  if (prev && !curr) {
    return isUnresolved(prev) ? 'resolved' : 'changed';
  }
  if (!prev || !curr) return 'unchanged_clean';
  const prevBad = isUnresolved(prev);
  const currBad = isUnresolved(curr);
  const sameDims =
    prev.identity === curr.identity &&
    prev.page_mapping === curr.page_mapping &&
    prev.fidelity === curr.fidelity &&
    prev.support === curr.support;
  if (prevBad && !currBad) return 'resolved';
  if (!prevBad && currBad) return 'newly_broken';
  if (!sameDims) return 'changed';
  if (currBad) return 'still_unresolved';
  return 'unchanged_clean';
}

const DELTA_LABELS: Record<FindingDeltaStatus, string> = {
  resolved: 'Resolved',
  newly_broken: 'Newly broken',
  changed: 'Changed',
  still_unresolved: 'Still unresolved',
  unchanged_clean: 'Unchanged',
};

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
    changed: rows.filter((r) => r.status === 'changed').length,
    resolved: rows.filter((r) => r.status === 'resolved').length,
    newly_broken: rows.filter((r) => r.status === 'newly_broken').length,
    still_unresolved: rows.filter((r) => r.status === 'still_unresolved')
      .length,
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
      aria-label="Delta-first recheck comparison"
    >
      <Notice>
        Previous AI opinions and human decisions are never carried forward to a
        new draft revision. Re-inspect every changed or unresolved finding.
      </Notice>
      <div className="inventory-summary-strip tabular-nums" role="status">
        <span>
          <strong>{counts.changed}</strong> changed
        </span>
        <span>
          <strong>{counts.resolved}</strong> resolved
        </span>
        <span>
          <strong>{counts.newly_broken}</strong> newly broken
        </span>
        <span>
          <strong>{counts.still_unresolved}</strong> still unresolved
        </span>
      </div>
      <div
        className="catalog-actions"
        role="group"
        aria-label="Filter comparison rows"
      >
        {(
          [
            ['changed_unresolved', 'Changed & unresolved'],
            ['all_previous', `All previous (${previous.findings.length})`],
            ['all_rechecked', `All rechecked (${current.findings.length})`],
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
        <p className="small">
          No findings match the current comparison filter.
        </p>
      ) : (
        <div className="intake-table-scroll">
          <table className="intake-table">
            <thead>
              <tr>
                <th>Status</th>
                <th>Reference</th>
                <th>Previous</th>
                <th>Rechecked</th>
                <th>Inspect</th>
              </tr>
            </thead>
            <tbody>
              {visibleRows.map(({ id, prev, curr, status }) => {
                const target = curr ?? prev;
                return (
                  <tr key={id}>
                    <td>
                      <strong>{DELTA_LABELS[status]}</strong>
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
                          {prev.identity} · {prev.page_mapping} ·{' '}
                          {prev.fidelity} · {prev.support}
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
                          {curr.identity} · {curr.page_mapping} ·{' '}
                          {curr.fidelity} · {curr.support}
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
                            Open {id} in previous report
                          </Button>
                        )}
                        {curr && (
                          <Button
                            className="button-secondary button-compact"
                            onClick={() => onOpenFinding(openUrl(current, id))}
                          >
                            Open {id} in rechecked report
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
        <summary>Technical comparison details &amp; raw coverage JSON</summary>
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
