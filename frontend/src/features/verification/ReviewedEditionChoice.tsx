import { useLayoutEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { useSearchParams } from 'react-router';
import type { ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSessionController } from '../../shared/session';
import { Button, Notice, useDirtyGuard } from '../../shared/ui';
import type { ModelAdvisoryScope } from './modelAdvisoryContract';

export function ReviewedEditionChoice({
  api,
  scope,
  referenceId,
  edition,
  catalog,
  requestedDate,
  resetParentReview,
}: {
  api: ApiClient;
  scope: Omit<ModelAdvisoryScope, 'corpusHash'>;
  referenceId: string;
  edition: string;
  catalog: string;
  requestedDate: string | null;
  resetParentReview: () => void;
}) {
  const { t } = useLocale();
  const controller = useSessionController();
  const dirtyGuard = useDirtyGuard();
  const [, setParams] = useSearchParams();
  const request = useRef<string | null>(null);
  const busy = useRef(false);
  const mounted = useRef(false);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);

  async function select() {
    if (busy.current) return;
    busy.current = true;
    setPending(true);
    setFailed(false);
    const epoch = controller.getSnapshot().epoch;
    try {
      const id = (request.current ??= crypto.randomUUID());
      const base = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}/dossier`;
      const response = await api.post(
        `${base}/snapshots/${scope.snapshot}/legal-edition-choices`,
        {
          request_id: id,
          reference_id: referenceId,
          edition_id: edition,
          catalog_sha256: catalog,
        },
        undefined,
        { snapshot: scope.snapshot, idempotencyKey: id },
      );
      controller.assert(epoch);
      if (!mounted.current) return;
      const r = response as Record<string, unknown> | null;
      if (
        !r ||
        r.request_id !== id ||
        r.reference_id !== referenceId ||
        r.edition_id !== edition ||
        r.catalog_sha256 !== catalog ||
        r.parent_snapshot_hash !== scope.snapshot ||
        typeof r.snapshot_hash !== 'string' ||
        !/^[0-9a-f]{64}$/.test(r.snapshot_hash) ||
        r.snapshot_hash === scope.snapshot
      )
        throw new Error('receipt');
      // Opening the child resets old passage/advice/review state. Keep the parent in Back history.
      const selectedHash = r.snapshot_hash;
      setParams((previous) => {
        const next = new URLSearchParams({
          snapshot: selectedHash,
          finding: referenceId,
        });
        const locale = previous.get('lang');
        if (locale) next.set('lang', locale);
        return next;
      });
    } catch {
      if (mounted.current && controller.getSnapshot().epoch === epoch)
        setFailed(true);
    } finally {
      busy.current = false;
      if (mounted.current && controller.getSnapshot().epoch === epoch)
        setPending(false);
    }
  }

  return (
    <div>
      <p>
        {t('dossierChooseEditionScope')} {requestedDate} ·{' '}
        <code>{edition}</code>
      </p>
      <Button
        disabled={pending}
        onClick={(event) => {
          // The edition endpoint creates a new revision. Ask before the write,
          // not only when the child report is opened. Discard precisely the
          // old selected review once the user approves; any newly composed
          // draft during readback is still independently protected.
          dirtyGuard.requestTransition(
            () => {
              flushSync(resetParentReview);
              void select();
            },
            { scope: 'all', restoreFocus: event.currentTarget },
          );
        }}
      >
        {t('dossierChooseEdition')}
      </Button>
      {failed && <Notice>{t('dossierChooseEditionRefused')}</Notice>}
    </div>
  );
}
