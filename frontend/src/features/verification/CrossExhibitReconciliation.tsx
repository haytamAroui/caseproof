import { useLocale } from '../../shared/i18n';
import { Notice } from '../../shared/ui';
import { parseCrossExhibitReconciliation } from './crossExhibitContract';

export function CrossExhibitReconciliation({
  value,
  onSelectReference,
}: {
  value: unknown;
  onSelectReference: (referenceId: string) => void;
}) {
  const { t } = useLocale();
  if (value === undefined) return null; // Legacy frozen snapshots predate PR #290.
  const data = parseCrossExhibitReconciliation(value);
  if (!data) return <Notice>{t('crossExhibitUnavailable')}</Notice>;

  const resolutionLabel = (resolution: string) => {
    if (resolution === 'contradictory_evidence')
      return t('crossExhibitContradictory');
    if (resolution === 'unresolved_warning') return t('crossExhibitWarning');
    return t('crossExhibitCorroborated');
  };

  return (
    <section
      className="cross-exhibit-reconciliation"
      aria-labelledby="cross-exhibit-heading"
    >
      <h3 id="cross-exhibit-heading">{t('crossExhibitTitle')}</h3>
      <p className="small">{t('crossExhibitScope')}</p>
      <dl className="dimensions">
        <div className="dimension">
          <dt>{t('crossExhibitSourcesScanned')}</dt>
          <dd>{data.sourcesScanned}</dd>
        </div>
        <div className="dimension">
          <dt>{t('crossExhibitPagesScanned')}</dt>
          <dd>{data.pagesScanned}</dd>
        </div>
        <div className="dimension">
          <dt>{t('crossExhibitContradictionsCount')}</dt>
          <dd>{data.contradictoryClusters}</dd>
        </div>
        <div className="dimension">
          <dt>{t('crossExhibitWarningsCount')}</dt>
          <dd>{data.warningClusters}</dd>
        </div>
        <div className="dimension">
          <dt>{t('crossExhibitCorroboratedCount')}</dt>
          <dd>{data.corroboratedClusters}</dd>
        </div>
      </dl>
      {data.truncated && <Notice>{t('crossExhibitTruncated')}</Notice>}
      {data.omittedClusters > 0 && (
        <Notice>
          {t('crossExhibitOmitted')}: {data.omittedClusters}
        </Notice>
      )}
      {data.excludedSources.length > 0 && (
        <details>
          <summary>
            {t('crossExhibitExcludedTitle')} ({data.excludedSources.length})
          </summary>
          <ul>
            {data.excludedSources.map((src, index) => (
              <li key={`${src.versionId}:${src.pdfPage ?? 'all'}:${index}`}>
                {src.exhibitLabel}
                {src.pdfPage !== null ? ` · PDF p. ${src.pdfPage}` : ''} —{' '}
                <code>{src.reason}</code>
              </li>
            ))}
          </ul>
        </details>
      )}
      {data.clusters.length === 0 ? (
        <p className="small">{t('crossExhibitNoClusters')}</p>
      ) : (
        <ul aria-label={t('crossExhibitClustersAria')}>
          {data.clusters.map((cluster) => (
            <li key={cluster.clusterId}>
              <div
                className="report-failure-banner"
                data-tone={
                  cluster.resolution === 'corroborated_across_exhibits'
                    ? 'info'
                    : 'warning'
                }
                role="note"
              >
                <div>
                  <strong>{resolutionLabel(cluster.resolution)}</strong>
                  <p className="small">
                    {t('crossExhibitHumanRequired')} ·{' '}
                    <code>{cluster.family}</code> ·{' '}
                    <code>{cluster.chronologyStatus}</code>
                  </p>
                  {cluster.matchedTransactionIds.length > 0 && (
                    <p className="small">
                      {t('crossExhibitMatchedIds')}:{' '}
                      <code>{cluster.matchedTransactionIds.join(', ')}</code>
                    </p>
                  )}
                  {cluster.matchedAmounts.length > 0 && (
                    <p className="small">
                      {t('crossExhibitMatchedAmounts')}:{' '}
                      <code>
                        {cluster.matchedAmounts
                          .map((amt) => `${amt.value} ${amt.currency}`)
                          .join(', ')}
                      </code>
                    </p>
                  )}
                  {cluster.matchedParties.length > 0 && (
                    <p className="small">
                      {t('crossExhibitMatchedParties')}:{' '}
                      {cluster.matchedParties.join(', ')}
                    </p>
                  )}
                  <ol aria-label={t('crossExhibitTimelineAria')}>
                    {cluster.events.map((ev, idx) => (
                      <li
                        key={`${ev.versionId}:${ev.pdfPage}:${ev.start}:${idx}`}
                      >
                        <strong>
                          {ev.exhibitLabel} · PDF p. {ev.pdfPage}
                        </strong>{' '}
                        {ev.eventDate ? `(${ev.eventDate}) ` : ''}—{' '}
                        <code>{ev.role}</code> ·{' '}
                        <code>{ev.sourceSha256.slice(0, 12)}</code>
                        {ev.textOrigin === 'reliable_ocr_scan' && (
                          <> · {t('crossExhibitOcrOrigin')}</>
                        )}
                        <p className="small">{ev.excerpt}</p>
                      </li>
                    ))}
                  </ol>
                  {cluster.linkedFindingIds.length > 0 && (
                    <div>
                      {cluster.linkedFindingIds.map((refId) => (
                        <button
                          key={refId}
                          type="button"
                          className="button button-secondary button-compact"
                          onClick={() => onSelectReference(refId)}
                        >
                          {t('crossExhibitOpenFinding')} ({refId})
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
