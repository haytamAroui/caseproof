import { useEffect, useRef, useState } from 'react';
import type { ApiClient, DossierView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import type { ModelAdvisoryScope } from './modelAdvisoryContract';

type Provenance = NonNullable<
  NonNullable<DossierView['legal_check']>['rows'][number]['reviewed_provenance']
>;
export function OriginalPublicationSource({
  api,
  scope,
  reference,
  provenance,
  articleSha256,
}: {
  api: ApiClient;
  scope: Omit<ModelAdvisoryScope, 'corpusHash'>;
  reference: string;
  provenance: Provenance;
  articleSha256: string | null;
}) {
  const { t } = useLocale();
  const pending = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [passage, setPassage] = useState<{
    text: string;
    truncated: boolean;
  } | null>(null);
  const base = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}/dossier/snapshots/${scope.snapshot}/legal/${encodeURIComponent(reference)}`;
  async function inspect() {
    if (pending.current) return;
    if (passage) {
      setPassage(null);
      return;
    }
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setMsg('');
    try {
      const row = (await api.get(
        base + '/consolidation',
        controller.signal,
      )) as Record<string, unknown> | null;
      if (
        !row ||
        row.schema !== 'caseproof-reviewed-consolidation-v1' ||
        row.reference_id !== reference ||
        row.snapshot_hash !== scope.snapshot ||
        row.edition_id !== provenance.edition_id ||
        row.article_sha256 !== articleSha256 ||
        row.basis !== 'consolidation_only' ||
        row.applicability !== 'human_review_required' ||
        typeof row.text !== 'string' ||
        row.text.length > 64_000 ||
        typeof row.truncated !== 'boolean'
      )
        throw Error();
      if (!controller.signal.aborted)
        setPassage({ text: row.text, truncated: row.truncated });
    } catch {
      if (!controller.signal.aborted) setMsg(t('lawOriginalUnavailable'));
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  useEffect(
    () => () => {
      pending.current?.abort();
    },
    [],
  );
  async function open(receipt: string) {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setMsg('');
    try {
      const file = base + '/publications/' + receipt;
      const meta = (await api.get(
        file + '/metadata',
        controller.signal,
      )) as Record<string, unknown> | null;
      if (
        !meta ||
        meta.schema !== 'caseproof-reviewed-original-v1' ||
        meta.reference_id !== reference ||
        meta.snapshot_hash !== scope.snapshot ||
        meta.receipt_sha256 !== receipt ||
        typeof meta.original_sha256 !== 'string' ||
        typeof meta.byte_length !== 'number' ||
        typeof meta.physical_page !== 'number' ||
        !Number.isInteger(meta.physical_page) ||
        meta.physical_page < 1 ||
        typeof meta.printed_page !== 'string'
      )
        throw Error();
      const bytes = await api.pdf(
        file + '/original',
        {
          sha256: meta.original_sha256,
          snapshot: scope.snapshot,
          length: meta.byte_length,
        },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      const url = URL.createObjectURL(
        new Blob([bytes.slice().buffer], { type: 'application/pdf' }),
      );
      try {
        const link = document.createElement('a');
        link.href = url;
        link.download = 'caseproof-publication.pdf';
        link.click();
      } finally {
        URL.revokeObjectURL(url);
      }
      setMsg(
        t('lawPdfPage') + ' ' + meta.physical_page + ' · ' + meta.printed_page,
      );
    } catch {
      if (!controller.signal.aborted) setMsg(t('lawOriginalUnavailable'));
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return (
    <section aria-label={t('lawPublication')}>
      <h4>{t('lawPublication')}</h4>
      <p>
        {provenance.subdivision} · {provenance.edition_id} ·{' '}
        {provenance.provision_id}
      </p>
      <button
        type="button"
        className="button"
        aria-expanded={passage !== null}
        disabled={busy}
        onClick={() => void inspect()}
      >
        {t('lawReadConsolidation')}
      </button>
      {passage && (
        <>
          <blockquote>{passage.text}</blockquote>
          {passage.truncated && <small>{t('dossierLegalExcerpt')}</small>}
        </>
      )}
      {provenance.publication_digests.length === 0 ? (
        <p>{t('lawOriginalUnavailable')}</p>
      ) : (
        provenance.publication_digests.map((d, i) => (
          <button
            type="button"
            className="button"
            key={d}
            disabled={busy}
            onClick={() => void open(d)}
          >
            {t('lawCheckOriginal')}{' '}
            {provenance.publication_digests.length > 1 ? i + 1 : ''}
          </button>
        ))
      )}
      <p role="status">{msg}</p>
    </section>
  );
}
