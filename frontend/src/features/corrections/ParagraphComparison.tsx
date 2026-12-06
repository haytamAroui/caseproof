import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { ApiClient, DossierView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSession } from '../../shared/session';
import { Button, Notice } from '../../shared/ui';

function obj(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new Error('Invalid comparison response');
  return value as Record<string, unknown>;
}

function group(value: unknown) {
  const g = obj(value);
  if (
    typeof g.count !== 'number' ||
    !Number.isInteger(g.count) ||
    g.count < 0 ||
    g.count > 256 ||
    !Array.isArray(g.items) ||
    g.items.length !== Math.min(g.count, 12)
  ) {
    throw new Error('Invalid comparison count');
  }
  return {
    count: g.count,
    items: g.items.map((item: unknown) => {
      const row = obj(item);
      if (
        typeof row.ordinal !== 'number' ||
        !Number.isInteger(row.ordinal) ||
        row.ordinal < 1 ||
        row.ordinal > 256 ||
        typeof row.preview !== 'string' ||
        typeof row.clipped !== 'boolean'
      ) {
        throw new Error('Invalid comparison excerpt');
      }
      const chars = Array.from(row.preview);
      if (
        !row.preview.trim() ||
        chars.length > 240 ||
        (row.clipped && chars.length !== 240)
      )
        throw new Error('Invalid comparison excerpt');
      return {
        ordinal: row.ordinal,
        preview: row.preview,
        clipped: row.clipped,
      };
    }),
  };
}

export function ParagraphComparison({
  api,
  previous,
  current,
}: {
  api: ApiClient;
  previous: DossierView;
  current: DossierView;
}) {
  const { t } = useLocale();
  const session = useSession();
  const [epoch, setEpoch] = useState<number | null>(null);
  const sameMatter = previous.case_id === current.case_id;
  const opened = session.connected && sameMatter && epoch === session.epoch;
  const comparison = useQuery({
    queryKey: [
      'recheck-paragraph-comparison',
      session.epoch,
      previous.case_id,
      previous.brief_id,
      previous.snapshot_hash,
      current.brief_id,
      current.snapshot_hash,
    ],
    enabled: opened,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    queryFn: async ({ signal }) => {
      const base = `/v2/matters/${encodeURIComponent(previous.case_id)}/briefs/${encodeURIComponent(previous.brief_id)}/dossier/history/${encodeURIComponent(previous.snapshot_hash)}`;
      const params = new URLSearchParams({
        current_brief_id: current.brief_id,
        current_snapshot_hash: current.snapshot_hash,
      });
      const value = obj(
        await api.get(`${base}/paragraph-comparison?${params}`, signal),
      );
      if (
        value.schema !== 'caseproof-paragraph-drift-v1' ||
        value.case_id !== previous.case_id ||
        value.previous_brief_id !== previous.brief_id ||
        value.previous_snapshot_hash !== previous.snapshot_hash ||
        value.current_brief_id !== current.brief_id ||
        value.current_snapshot_hash !== current.snapshot_hash ||
        value.scope !== 'exact_main_body_text_only' ||
        value.review_transfer !== 'never'
      ) {
        throw new Error('Comparison scope mismatch');
      }
      const previousSide = group(value.previous_unmatched);
      const requests =
        value.previous_request_wording_to_review === undefined
          ? null
          : group(value.previous_request_wording_to_review);
      if (requests && requests.count > previousSide.count)
        throw new Error('Invalid request comparison count');
      return {
        previous: previousSide,
        current: group(value.current_unmatched),
        requests,
      };
    },
  });
  return (
    <section aria-label={t('recheckParagraphCompare')}>
      <h4>{t('recheckParagraphCompare')}</h4>
      <p>{t('recheckParagraphLimits')}</p>
      {!opened && sameMatter && (
        <Button onClick={() => setEpoch(session.epoch)}>
          {t('recheckParagraphRun')}
        </Button>
      )}
      {opened && (
        <Button onClick={() => setEpoch(null)}>
          {t('paragraphInspectionClose')}
        </Button>
      )}
      {opened && comparison.isPending && (
        <p role="status">{t('claimCoverageLoading')}</p>
      )}
      {opened && comparison.isError && (
        <Notice>{t('recheckParagraphUnavailable')}</Notice>
      )}
      {opened && comparison.isSuccess && !!comparison.data.requests?.count && (
        <section>
          <h5>
            {t('recheckRequestWording')} ({comparison.data.requests.count})
          </h5>
          <p>{t('recheckRequestWordingLimits')}</p>
          <ul>
            {comparison.data.requests.items.map((item) => (
              <li key={item.ordinal}>
                {item.ordinal}. {item.preview}
                {item.clipped ? '…' : ''}
              </li>
            ))}
          </ul>
          {comparison.data.requests.count >
            comparison.data.requests.items.length && (
            <p>
              {t('recheckParagraphNotShown')}:{' '}
              {comparison.data.requests.count -
                comparison.data.requests.items.length}
            </p>
          )}
        </section>
      )}
      {opened &&
        comparison.isSuccess &&
        (
          [
            ['recheckParagraphPrevious', comparison.data.previous],
            ['recheckParagraphCurrent', comparison.data.current],
          ] as const
        ).map(([label, side]) => (
          <section key={label}>
            <h5>
              {t(label)} ({side.count})
            </h5>
            <ul>
              {side.items.map((item) => (
                <li key={item.ordinal}>
                  {item.ordinal}. {item.preview}
                  {item.clipped ? '…' : ''}
                </li>
              ))}
            </ul>
            {side.count > side.items.length && (
              <p>
                {t('recheckParagraphNotShown')}:{' '}
                {side.count - side.items.length}
              </p>
            )}
          </section>
        ))}
    </section>
  );
}
