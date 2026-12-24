import { useQuery } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router';
import { ApiClient, parseReports } from '../../shared/api';
import { REPORT_CURSOR_RE } from '../../shared/api/reports';
import { useLocale } from '../../shared/i18n';
import { useSession } from '../../shared/session';
import { Button, IconFileCheck, IconInbox, Notice } from '../../shared/ui';
export function ReportsScreen({ api }: { api: ApiClient }) {
  const { t, locale } = useLocale();
  const { caseId = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const rawAfter = params.get('after');
  const legacyBookmark = rawAfter !== null && /^[0-9a-f]{64}$/.test(rawAfter);
  const after = legacyBookmark ? null : rawAfter;
  const session = useSession();
  const valid =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(
      caseId,
    ) &&
    (after === null || REPORT_CURSOR_RE.test(after));
  const query = useQuery({
    queryKey: ['reports', session.epoch, caseId, after],
    enabled: valid && session.connected,
    queryFn: async ({ signal }) =>
      parseReports(
        await api.get(
          `/v2/workspace/matters/${encodeURIComponent(caseId)}/reports${after ? `?after=${encodeURIComponent(after)}` : ''}`,
          signal,
        ),
        caseId,
        after,
      ),
  });
  return (
    <section className="matter-catalog">
      <Link className="legal-back-link" to="/">
        {t('reportsBackLink')}
      </Link>
      <header className="page-heading page-heading-review">
        <div className="page-heading-title-group">
          <h1>{t('reportsHeading')}</h1>
        </div>
        <div className="cockpit-review-links">
          <Link
            className="cockpit-action-link"
            to={`/matters/${caseId}/sources`}
          >
            {t('reportsSourcesLink')}
          </Link>
        </div>
      </header>
      <Notice>{t('reportsChronologicalNotice')}</Notice>
      {legacyBookmark ? <Notice>{t('reportsLegacyBookmark')}</Notice> : null}
      {!valid ? (
        <Notice error>{t('reportsInvalidLinkNotice')}</Notice>
      ) : query.isPending ? (
        <Notice>{t('reportsLoadingNotice')}</Notice>
      ) : query.isError ? (
        <>
          <Notice error>{t('reportsUnavailableNotice')}</Notice>
          <Button
            className="button-secondary button-compact"
            onClick={() => {
              void query.refetch();
            }}
            disabled={query.isFetching}
          >
            {t('reportsRefreshBtn')}
          </Button>
        </>
      ) : query.data.reports.length === 0 ? (
        <div className="empty-state-card" role="status">
          <IconInbox size={22} />
          <p>{t('reportsEmptyBody')}</p>
          <Link className="button" to={`/matters/${caseId}/sources`}>
            {t('reportsEmptyCta')}
          </Link>
        </div>
      ) : (
        <>
          <div
            className="matter-table-head reports-table-head"
            aria-hidden="true"
          >
            <span>{t('reportsColReport')}</span>
            <span>{t('reportsColDate')}</span>
            <span>{t('reportsColActions')}</span>
          </div>
          <ul className="matter-list matter-table-list">
            {query.data.reports.map((report) => (
              <li key={report.snapshot_hash} className="report-table-item">
                <Link
                  className="matter-table-row report-table-row"
                  to={`/matters/${caseId}/briefs/${report.brief_id}?snapshot=${report.snapshot_hash}`}
                >
                  <span className="matter-cell-primary">
                    <IconFileCheck size={15} />
                    <span>
                      <strong>{t('reportsOpenLabel')}</strong>{' '}
                      <code className="hash-chip" title={report.snapshot_hash}>
                        {report.snapshot_hash}
                      </code>
                    </span>
                  </span>
                  <span className="small tabular-nums">
                    {t('reportsCreatedPrefix')}{' '}
                    {(() => {
                      const parsed = new Date(report.created_at);
                      if (Number.isNaN(parsed.getTime()))
                        return report.created_at;
                      return `${new Intl.DateTimeFormat(
                        locale === 'fr'
                          ? 'fr-BE'
                          : locale === 'nl'
                            ? 'nl-BE'
                            : 'en-GB',
                        {
                          dateStyle: 'medium',
                          timeStyle: 'short',
                          timeZone: 'Europe/Brussels',
                        },
                      ).format(parsed)} ${t('reportsTzLabel')}`;
                    })()}
                  </span>
                </Link>
                <Link
                  className="cockpit-action-link report-row-export"
                  to={`/matters/${caseId}/exports?brief=${report.brief_id}&snapshot=${report.snapshot_hash}`}
                >
                  {t('reportsReviewedExportsLink')}
                </Link>
              </li>
            ))}
          </ul>
          <nav className="catalog-actions" aria-label={t('reportsPagesNav')}>
            <Button
              className="button-secondary button-compact"
              disabled={after === null}
              onClick={() => setParams({})}
            >
              {t('reportsFirstBtn')}
            </Button>
            <Button
              className="button-secondary button-compact"
              disabled={!query.data.next_cursor}
              onClick={() => {
                if (query.data.next_cursor)
                  setParams({ after: query.data.next_cursor });
              }}
            >
              {t('reportsNextBtn')}
            </Button>
          </nav>
        </>
      )}
    </section>
  );
}
