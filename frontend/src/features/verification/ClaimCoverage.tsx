import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSession } from '../../shared/session';
import { Button, Notice } from '../../shared/ui';
import { ArgumentReview } from './ArgumentReview';
import { ClaimExhibitLeads } from './ClaimExhibitLeads';
import {
  parseClaimCoverage,
  type ClaimCoverageScope,
} from './claimCoverageContract';

const PAGE_SIZE = 12;

export function ClaimCoverage({
  api,
  scope,
}: {
  api: ApiClient;
  scope: ClaimCoverageScope;
}) {
  const { t } = useLocale();
  const session = useSession();
  const [opened, setOpened] = useState(false);
  const [page, setPage] = useState(0);
  const review = useQuery({
    queryKey: [
      'claim-coverage',
      session.epoch,
      scope.caseId,
      scope.briefId,
      scope.snapshot,
      scope.draftHash,
    ],
    enabled: opened && session.connected,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    queryFn: async ({ signal }) => {
      const base = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}`;
      const path = `${base}/dossier/claim-candidates?snapshot_hash=${encodeURIComponent(scope.snapshot)}`;
      return parseClaimCoverage(await api.get(path, signal), scope);
    },
  });
  const result =
    session.connected && opened && review.isSuccess ? review.data : null;
  const gaps = (
    result?.passages.filter((p) => !p.referenceDetected) ?? []
  ).sort(
    (a, b) =>
      Number(b.reviewCues.length > 0) - Number(a.reviewCues.length > 0) ||
      Number(a.nearby.length > 0) - Number(b.nearby.length > 0),
  );
  const priorityCount = gaps.filter(
    (passage) => passage.reviewCues.length > 0,
  ).length;
  const noNearby = gaps.filter((passage) => passage.nearby.length === 0).length;
  const visible = gaps.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  return (
    <section aria-label={t('claimCoverageTitle')}>
      <h4>{t('claimCoverageTitle')}</h4>
      <p>{t('claimCoverageScope')}</p>
      {!opened && (
        <Button onClick={() => setOpened(true)}>{t('claimCoverageRun')}</Button>
      )}
      {opened && review.isPending && session.connected && (
        <p role="status">{t('claimCoverageLoading')}</p>
      )}
      {opened && review.isError && <Notice>{t('claimCoverageError')}</Notice>}
      {result && (
        <>
          <ArgumentReview
            key={JSON.stringify([
              session.epoch,
              scope.caseId,
              scope.briefId,
              scope.snapshot,
              scope.draftHash,
            ])}
            result={result}
          />
          <dl className="dimensions">
            <div className="dimension">
              <dt>{t('claimCoveragePassages')}</dt>
              <dd>{result.passages.length}</dd>
            </div>
            <div className="dimension">
              <dt>{t('claimCoverageMissing')}</dt>
              <dd>{gaps.length}</dd>
            </div>
            <div className="dimension">
              <dt>{t('claimCoverageNoNearby')}</dt>
              <dd>{noNearby}</dd>
            </div>
            <div className="dimension">
              <dt>{t('claimCoveragePriority')}</dt>
              <dd>{priorityCount}</dd>
            </div>
          </dl>
          {result.partial && (
            <Notice>
              {t('claimCoveragePartial')}
              <ul>
                <li>
                  {t('claimCoverageOmitted')}: {result.omitted}
                </li>
                <li>
                  {t('claimCoverageUnscanned')}: {result.unscanned}
                </li>
              </ul>
            </Notice>
          )}
          {gaps.length === 0 && <p>{t('claimCoverageNoGaps')}</p>}
          {priorityCount > 0 && <p>{t('claimCoveragePriorityCaution')}</p>}
          {visible.length > 0 && (
            <ol start={page * PAGE_SIZE + 1}>
              {visible.map((row) => (
                <li key={row.id}>
                  {row.reviewCues.length > 0 && (
                    <small>
                      {row.reviewCues
                        .map((cue) =>
                          t(
                            cue === 'legal_effect'
                              ? 'claimCoverageLegalCue'
                              : 'claimCoverageDisputeCue',
                          ),
                        )
                        .join(' / ')}
                    </small>
                  )}
                  <blockquote>{row.text}</blockquote>
                  <ClaimExhibitLeads
                    key={session.epoch + scope.snapshot + row.id}
                    api={api}
                    scope={scope}
                    claim={row.id}
                  />
                  {row.nearby.length > 0 && (
                    <details>
                      <summary>
                        {t('claimCoverageNearby')} ({row.nearby.length})
                      </summary>
                      <p>{t('claimCoverageNearbyCaution')}</p>
                      <ul>
                        {row.nearby.map((neighbor) => (
                          <li key={neighbor.id}>
                            <p>
                              {t(
                                neighbor.direction === 'before'
                                  ? 'claimCoverageBefore'
                                  : 'claimCoverageAfter',
                              )}
                            </p>
                            <blockquote>{neighbor.text}</blockquote>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              ))}
            </ol>
          )}
          {gaps.length > PAGE_SIZE && (
            <div>
              <Button
                disabled={page === 0}
                onClick={() => setPage((p) => p - 1)}
              >
                {t('claimCoveragePrevious')}
              </Button>
              <Button
                disabled={(page + 1) * PAGE_SIZE >= gaps.length}
                onClick={() => setPage((p) => p + 1)}
              >
                {t('claimCoverageNext')}
              </Button>
              <p role="status">
                {page + 1} / {Math.ceil(gaps.length / PAGE_SIZE)}
              </p>
            </div>
          )}
        </>
      )}
    </section>
  );
}
