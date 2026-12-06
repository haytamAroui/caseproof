import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSession } from '../../shared/session';
import { Button, Notice } from '../../shared/ui';
import { ArgumentReview } from './ArgumentReview';
import { ClaimExhibitLeads } from './ClaimExhibitLeads';
import { ParagraphInspection } from './ParagraphInspection';
import { PleadingEvidence } from './PleadingEvidence';
import {
  parseClaimCoverage,
  passageRegionKey,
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
  const [paragraphPage, setParagraphPage] = useState(0);
  const [openParagraph, setOpenParagraph] = useState<string | null>(null);
  const paragraphKey = (ordinal: number) =>
    JSON.stringify([
      session.epoch,
      scope.caseId,
      scope.briefId,
      scope.snapshot,
      scope.draftHash,
      ordinal,
    ]);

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
  const hasReference = (p: {
    referenceDetected: boolean;
    evidence: unknown[];
    omittedLinks: number;
  }) => p.referenceDetected || p.evidence.length > 0 || p.omittedLinks > 0;
  const referenced = result?.passages.filter(hasReference) ?? [];
  const gaps = (result?.passages.filter((p) => !hasReference(p)) ?? []).sort(
    (a, b) =>
      Number(b.reviewCues.length > 0) - Number(a.reviewCues.length > 0) ||
      Number(a.nearby.length > 0) - Number(b.nearby.length > 0),
  );
  const priorityCount = gaps.filter(
    (passage) => passage.reviewCues.length > 0,
  ).length;
  const noNearby = gaps.filter((passage) => passage.nearby.length === 0).length;
  const visible = gaps.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const inventory = result?.paragraphInventory;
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
          {inventory && (
            <details
              key={scope.snapshot}
              onToggle={(event) => {
                if (!event.currentTarget.open) {
                  setParagraphPage(0);
                  setOpenParagraph(null);
                }
              }}
            >
              <summary>
                {t('paragraphInventoryTitle')} ({inventory.encountered})
              </summary>
              <p>{t('paragraphInventoryScope')}</p>

              {inventory.notListed > 0 && (
                <Notice>
                  {t('paragraphInventoryNotListed')}: {inventory.notListed}
                </Notice>
              )}
              <ol start={paragraphPage * PAGE_SIZE + 1}>
                {inventory.rows
                  .slice(
                    paragraphPage * PAGE_SIZE,
                    (paragraphPage + 1) * PAGE_SIZE,
                  )
                  .map((row) => (
                    <li key={`${row.part}:${row.ordinal}`}>
                      <small>
                        {row.part} · {row.ordinal} ·{' '}
                        {t('paragraphInventoryUnreviewed')}
                      </small>
                      <p>
                        {row.preview || t('paragraphInventoryNoText')}
                        {row.clipped ? '…' : ''}
                      </p>
                      {row.part === 'word/document.xml' &&
                        !!row.preview.trim() &&
                        (openParagraph === paragraphKey(row.ordinal) ? (
                          <ParagraphInspection
                            key={openParagraph}
                            api={api}
                            row={row}
                            scope={scope}
                            onClose={() => setOpenParagraph(null)}
                          />
                        ) : (
                          <Button
                            onClick={() =>
                              setOpenParagraph(paragraphKey(row.ordinal))
                            }
                          >
                            {t('paragraphInspectionOpen')}
                          </Button>
                        ))}
                    </li>
                  ))}
              </ol>
              {inventory.rows.length > PAGE_SIZE && (
                <div>
                  <Button
                    disabled={paragraphPage === 0}
                    onClick={() => {
                      setOpenParagraph(null);
                      setParagraphPage((p) => p - 1);
                    }}
                  >
                    {t('claimCoveragePrevious')}
                  </Button>
                  <Button
                    disabled={
                      (paragraphPage + 1) * PAGE_SIZE >= inventory.rows.length
                    }
                    onClick={() => {
                      setOpenParagraph(null);
                      setParagraphPage((p) => p + 1);
                    }}
                  >
                    {t('claimCoverageNext')}
                  </Button>
                  <p role="status">
                    {paragraphPage + 1} /{' '}
                    {Math.ceil(inventory.rows.length / PAGE_SIZE)}
                  </p>
                </div>
              )}
            </details>
          )}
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
              <dt>{t('claimCoverageReferenced')}</dt>
              <dd>{referenced.length}</dd>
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
                  {result.unscannedParts.length > 0 && (
                    <ul>
                      {result.unscannedParts.map((part) => (
                        <li key={part}>{part}</li>
                      ))}
                    </ul>
                  )}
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
                  <small>
                    {t(passageRegionKey(row.region))} ·{' '}
                    {t('claimCoverageSupportUnknown')}
                  </small>
                  {row.reviewCues.length > 0 && (
                    <small>
                      {row.reviewCues
                        .map((cue) =>
                          t(
                            cue === 'legal_effect'
                              ? 'claimCoverageLegalCue'
                              : cue === 'factual_dispute'
                                ? 'claimCoverageDisputeCue'
                                : 'pleadingEvidenceFactCue',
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
                    claimText={row.text}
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
          <PleadingEvidence
            key={JSON.stringify([
              session.epoch,
              scope.caseId,
              scope.briefId,
              scope.snapshot,
              scope.draftHash,
            ])}
            api={api}
            scope={scope}
            passages={referenced}
          />
        </>
      )}
    </section>
  );
}
