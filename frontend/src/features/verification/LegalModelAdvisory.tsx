import { useState, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ApiError, type ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSession, useSessionController } from '../../shared/session';
import { Button, Notice } from '../../shared/ui';
import {
  parseModelAdvisory,
  parseModelCapability,
  type ModelAdvisory,
  type ModelAdvisoryScope,
  type ModelLegalRow,
} from './modelAdvisoryContract';

export function LegalModelAdvisory({
  api,
  scope,
  row,
}: {
  api: ApiClient;
  scope: ModelAdvisoryScope;
  row: ModelLegalRow;
}) {
  const { t } = useLocale();
  const session = useSession();
  const controller = useSessionController();
  const [submitted, setSubmitted] = useState(false);
  const started = useRef(false);
  const [result, setResult] = useState<ModelAdvisory | null>(null);
  const [failed, setFailed] = useState(false);
  const path = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}/dossier/snapshots/${encodeURIComponent(scope.snapshot)}/references/${encodeURIComponent(row.reference_id)}/model-advisory`;
  const capability = useQuery({
    queryKey: [
      'legal-model-capability',
      session.epoch,
      scope.caseId,
      scope.briefId,
      scope.snapshot,
      row.reference_id,
    ],
    enabled: session.connected,
    retry: false,
    staleTime: 0,
    gcTime: 0,
    queryFn: async ({ signal }) => {
      try {
        return parseModelCapability(await api.get(path, signal), scope, row);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });
  const destination = capability.data;
  if (!destination || capability.isError) return null;

  async function request() {
    if (started.current) return;
    started.current = true;
    setSubmitted(true);
    const epoch = controller.getSnapshot().epoch;
    try {
      const current = await api.post(path, {}, undefined, {
        snapshot: scope.snapshot,
      });
      controller.assert(epoch);
      const validated = parseModelAdvisory(current, scope, row);
      if (validated) setResult(validated);
      else setFailed(true);
    } catch {
      setFailed(true);
    }
  }

  return (
    <section
      aria-label={t('modelAdviceTitle')}
      className="ai-advisory-card"
      data-origin="ai"
    >
      <h3>{t('modelAdviceTitle')}</h3>
      <p>
        {t('modelAdviceDisclosure')} <strong>{destination}</strong>.
      </p>
      <p>{t('modelAdviceNonAuthoritative')}</p>
      <Button
        disabled={submitted || capability.isFetching}
        onClick={() => void request()}
      >
        {t('modelAdviceRun')}
      </Button>
      <ModelAdviceResult
        {...{ submitted, failed, result }}
        unresolved={row.status === 'UNDETERMINED'}
      />
    </section>
  );
}

export function ModelAdviceResult({
  submitted,
  failed,
  result,
  unresolved,
}: {
  unresolved: boolean;
  submitted: boolean;
  failed: boolean;
  result: ModelAdvisory | null;
}) {
  const { t } = useLocale();
  return (
    <>
      {submitted && !result && !failed && (
        <p role="status">{t('modelAdvicePending')}</p>
      )}
      {(failed || result?.state === 'not_evaluated') && (
        <Notice>{t('modelAdviceUnavailable')}</Notice>
      )}
      {result?.state === 'uncertain_relevance' && (
        <Notice>{t('modelAdviceUncertainRelevance')}</Notice>
      )}
      {result?.state === 'insufficient_source' && (
        <Notice>{t('modelAdviceInsufficientSource')}</Notice>
      )}
      {result?.state === 'missing_context' && (
        <div>
          <Notice>{t(`modelAdviceMissing_${result.kind}`)}</Notice>
          <p>{t('legalStored')}</p>
          <blockquote>{result.sourceQuote}</blockquote>
        </div>
      )}
      {result?.state === 'advisory_only' && (
        <div>
          {unresolved && result.disposition === 'no_issue_suggested' ? (
            <Notice error>{t('modelAdviceUnresolvedConditions')}</Notice>
          ) : (
            <p>
              <strong>{t(`modelAdvice_${result.disposition}`)}</strong>
            </p>
          )}
          <p>{t('legalDraft')}</p>
          <blockquote>{result.draftQuote}</blockquote>
          <p>{t('legalStored')}</p>
          <blockquote>{result.sourceQuote}</blockquote>
        </div>
      )}
    </>
  );
}
