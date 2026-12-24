import { useRef, useState } from 'react';
import { type ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSessionController } from '../../shared/session';
import { Button, Notice } from '../../shared/ui';
import { ModelAdviceResult } from './LegalModelAdvisory';
import {
  parseModelAdvisory,
  parseModelClaimPreview,
  type ModelAdvisory,
  type ModelAdvisoryScope,
  type ModelClaimPreview,
  type ModelLegalRow,
} from './modelAdvisoryContract';

export function SelectedClaimAdvisory({
  api,
  scope,
  row,
  aiEnabled = true,
}: {
  api: ApiClient;
  scope: ModelAdvisoryScope;
  row: ModelLegalRow;
  aiEnabled?: boolean;
}) {
  const { t } = useLocale();
  const controller = useSessionController();
  const [preview, setPreview] = useState<
    ModelClaimPreview | null | undefined
  >();
  const [loading, setLoading] = useState(false);
  const started = useRef(false);
  const [submitted, setSubmitted] = useState(false);
  const [result, setResult] = useState<ModelAdvisory | null>(null);
  const [failed, setFailed] = useState(false);
  const path = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}/dossier/snapshots/${encodeURIComponent(scope.snapshot)}/references/${encodeURIComponent(row.reference_id)}/model-advisory/selected-claim`;

  async function showPreview() {
    setLoading(true);
    const epoch = controller.getSnapshot().epoch;
    try {
      const current = await api.get(path);
      controller.assert(epoch);
      setPreview(parseModelClaimPreview(current, scope, row));
    } catch {
      setPreview(null);
    } finally {
      setLoading(false);
    }
  }

  async function run() {
    if (!preview?.destination || started.current) return;
    started.current = true;
    setSubmitted(true);
    const epoch = controller.getSnapshot().epoch;
    try {
      const current = await api.post(
        path,
        { selection_id: preview.selectionId },
        undefined,
        {
          snapshot: scope.snapshot,
        },
      );
      controller.assert(epoch);
      const validated = parseModelAdvisory(current, scope, {
        ...row,
        reference_id: preview.selectionId,
        draft_context: preview.text,
        draft_context_truncated: false,
      });
      if (validated) setResult(validated);
      else setFailed(true);
    } catch {
      setFailed(true);
    }
  }

  if (!aiEnabled) return null;

  return (
    <section
      aria-label={t('modelClaimPreview')}
      className="ai-advisory-card"
      data-origin="ai"
    >
      {preview === undefined && (
        <Button disabled={loading} onClick={() => void showPreview()}>
          {t('modelClaimPreview')}
        </Button>
      )}
      {preview === null && <Notice>{t('modelClaimUnavailable')}</Notice>}
      {preview && (
        <>
          <p>{t('modelClaimCaution')}</p>
          <blockquote>{preview.text}</blockquote>
          <details>
            <summary>{t('legalStored')}</summary>
            <blockquote>{row.article_excerpt}</blockquote>
          </details>
          {preview.destination ? (
            <>
              <p>
                {t('modelAdviceDisclosure')}{' '}
                <strong>{preview.destination}</strong>.
              </p>
              <p>{t('modelAdviceNonAuthoritative')}</p>
              <Button disabled={submitted} onClick={() => void run()}>
                {t('modelClaimRun')}
              </Button>
            </>
          ) : (
            <Notice>{t('modelClaimNoConsent')}</Notice>
          )}
          <ModelAdviceResult
            {...{ submitted, failed, result }}
            unresolved={row.status === 'UNDETERMINED'}
          />
        </>
      )}
    </section>
  );
}
