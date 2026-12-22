import { useEffect, useId, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ApiError,
  changeDeepReviewConsent,
  readDeepReviewConsentPolicy,
  type ApiClient,
  type DossierView,
} from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSession, useSessionController } from '../../shared/session';
import { Button, Notice } from '../../shared/ui';
import { compareExhibits, type ExhibitReading } from './exhibitComparison';
import { ModelAdviceResult } from './LegalModelAdvisory';
import {
  parseExhibitDecision1Advisory,
  parseLunaMultipassQueue,
  parseSelectionEnvelope,
  type ExhibitDecision1Advisory,
  type LunaMultipassQueue,
  type LunaMultipassScope,
  type LunaParagraphState,
  type LunaQueueClaim,
} from './lunaMultipassContract';
import {
  parseModelAdvisory,
  type ModelAdvisory,
  type ModelLegalRow,
} from './modelAdvisoryContract';

type QueueFilter = 'all' | 'pass1' | 'pass2' | 'uncited' | 'eligible';

function canSelectForAdvice(claim: LunaQueueClaim): boolean {
  return (
    claim.decision1Eligibility === 'eligible_on_selection' &&
    Boolean(claim.tier1Context?.referenceId) &&
    !claim.quoteOmitsParagraphQualifier
  );
}

type SourceLinkState =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'error' }
  | {
      kind: 'legal_advisory';
      advisory: ModelAdvisory;
      unresolved: boolean;
      conflictWithTier1Rejection: boolean;
    }
  | {
      kind: 'exhibit_advisory';
      advisory: ExhibitDecision1Advisory;
    };

export function LunaDeepReview({
  api,
  scope,
  legalCheck,
}: {
  api: ApiClient;
  scope: LunaMultipassScope;
  legalCheck?: DossierView['legal_check'];
}) {
  const { t } = useLocale();
  const session = useSession();
  const controller = useSessionController();
  const { caseId, briefId, snapshot } = scope;
  const [refresh, setRefresh] = useState(0);
  const requestScope = useRef<AbortController | null>(null);
  const pendingSelections = useRef(new Set<string>());
  const consentDescriptionId = useId();
  const withdrawLock = useRef(false);
  const [withdrawal, setWithdrawal] = useState<
    'idle' | 'pending' | 'confirmed' | 'error'
  >('idle');
  const consentQuery = useQuery({
    queryKey: ['deep-review-consent-policy', session.epoch, caseId, briefId],
    enabled: session.connected,
    retry: false,
    queryFn: ({ signal }) =>
      readDeepReviewConsentPolicy(api, { caseId, briefId }, signal),
  });

  const [phase, setPhase] = useState<
    'idle' | 'unavailable' | 'running' | 'ready' | 'stale' | 'error'
  >('idle');
  const [queue, setQueue] = useState<LunaMultipassQueue | null>(null);
  const [filter, setFilter] = useState<QueueFilter>('all');
  const [linkStates, setLinkStates] = useState<Record<string, SourceLinkState>>(
    {},
  );

  const basePath = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}/dossier/snapshots/${encodeURIComponent(scope.snapshot)}/deep-review`;

  // Automatic background chaining on the exact same snapshot (1 click from Verify):
  // no "Activate Luna" button, no model selector, no deployment flag exposed in UI.
  useEffect(() => {
    if (!session.connected) return;
    const abort = new AbortController();
    requestScope.current = abort;
    const epoch = controller.getSnapshot().epoch;
    const activeScope = { caseId, briefId, snapshot };
    // StrictMode's setup/cleanup cycle must not start a second paid request.
    // The host deduplicates the same snapshot across real reloads/tabs.
    void Promise.resolve().then(async () => {
      if (abort.signal.aborted) return;
      setPhase('running');
      setQueue(null);
      setLinkStates({});
      pendingSelections.current.clear();
      try {
        const response = await api.post(
          `${basePath}/luna-queue`,
          { enable_pass2: true },
          abort.signal,
          { snapshot },
        );
        if (abort.signal.aborted) return;
        controller.assert(epoch);
        const parsed = parseLunaMultipassQueue(response, activeScope);
        if (!parsed) {
          setPhase('error');
          return;
        }
        setQueue(parsed);
        setPhase('ready');
      } catch (err) {
        if (abort.signal.aborted) return;
        if (
          err instanceof ApiError &&
          (err.status === 412 || err.status === 409)
        )
          setPhase('stale');
        else if (
          err instanceof ApiError &&
          [403, 404, 405].includes(err.status)
        )
          setPhase('unavailable');
        else setPhase('error');
      }
    });
    return () => {
      abort.abort();
      requestScope.current = null;
    };
  }, [
    api,
    basePath,
    caseId,
    briefId,
    snapshot,
    controller,
    session.epoch,
    session.connected,
    refresh,
  ]);

  if (!session.connected || phase === 'idle') return null;

  const legalRows: ModelLegalRow[] = legalCheck?.rows ?? [];
  const corpusHash = legalCheck?.corpus_pack_sha256 ?? '';
  const consentPolicy =
    !consentQuery.isError &&
    consentQuery.data &&
    (!queue || queue.destination === consentQuery.data.destination)
      ? consentQuery.data
      : null;

  async function withdrawAuthorization() {
    const current = requestScope.current;
    if (
      !current ||
      current.signal.aborted ||
      !consentPolicy ||
      withdrawLock.current
    )
      return;
    withdrawLock.current = true;
    setWithdrawal('pending');
    const epoch = controller.getSnapshot().epoch;
    try {
      await changeDeepReviewConsent(
        api,
        scope,
        consentPolicy,
        null,
        'revoke',
        current.signal,
      );
      controller.assert(epoch);
      if (current.signal.aborted) return;
      current.abort();
      setQueue(null);
      setLinkStates({});
      setWithdrawal('confirmed');
    } catch {
      if (!current.signal.aborted && controller.getSnapshot().epoch === epoch)
        setWithdrawal('error');
    } finally {
      withdrawLock.current = false;
    }
  }

  function stateLabel(state: LunaParagraphState): string {
    if (state === 'analyzed_by_luna') return t('lunaCoverageAnalyzed');
    if (state === 'analysis_interrupted') return t('lunaCoverageInterrupted');
    return t('lunaCoverageNotExamined');
  }

  async function examineSourceLink(claim: LunaQueueClaim) {
    const { queueItemId, tier1Context } = claim;
    const refId = tier1Context?.referenceId;
    const pending = requestScope.current;
    if (
      !pending ||
      pending.signal.aborted ||
      withdrawal !== 'idle' ||
      pendingSelections.current.has(queueItemId) ||
      !canSelectForAdvice(claim) ||
      !refId ||
      !consentPolicy ||
      withdrawLock.current
    )
      return;
    pendingSelections.current.add(queueItemId);
    setLinkStates((prev) => ({ ...prev, [queueItemId]: { kind: 'loading' } }));
    const epoch = controller.getSnapshot().epoch;
    try {
      await changeDeepReviewConsent(
        api,
        scope,
        consentPolicy,
        queueItemId,
        'grant',
        pending.signal,
      );
      controller.assert(epoch);
      if (pending.signal.aborted || withdrawLock.current) return;
      const response = await api.post(
        `${basePath}/claims/${encodeURIComponent(queueItemId)}/model-advisory`,
        {},
        pending.signal,
        { snapshot },
      );
      if (pending.signal.aborted) return;
      controller.assert(epoch);
      const envelope = parseSelectionEnvelope(response, scope, claim);
      if (!envelope) throw Error('unbound response');
      let next: SourceLinkState;
      if (envelope.sourceKind === 'law') {
        const rows = legalRows.filter((r) => r.reference_id === refId);
        if (rows.length !== 1 || !rows[0] || !corpusHash)
          throw Error('source unavailable');
        const row = rows[0];
        const advice = parseModelAdvisory(
          envelope.advisory,
          { ...scope, corpusHash },
          {
            ...row,
            reference_id: queueItemId,
            draft_context: claim.exactQuote,
            draft_context_truncated: false,
          },
        );
        if (!advice) throw Error('invalid advisory');
        next = {
          kind: 'legal_advisory',
          advisory: advice,
          unresolved:
            row.status === 'UNDETERMINED' ||
            tier1Context?.tier1Status === 'UNDETERMINED',
          conflictWithTier1Rejection:
            (tier1Context?.tier1RejectedMustRemainVisible === true ||
              row.status === 'FAIL') &&
            advice.state === 'advisory_only' &&
            advice.disposition === 'no_issue_suggested',
        };
      } else {
        const advice = parseExhibitDecision1Advisory(
          envelope.advisory,
          scope,
          queueItemId,
        );
        if (
          !advice ||
          (advice.state === 'advisory_only' &&
            advice.draftQuote !== claim.exactQuote)
        )
          throw Error('invalid advisory');
        next = { kind: 'exhibit_advisory', advisory: advice };
      }
      setLinkStates((prev) => ({ ...prev, [queueItemId]: next }));
    } catch (err) {
      if (pending.signal.aborted) return;
      if (
        err instanceof ApiError &&
        (err.status === 409 || err.status === 412)
      ) {
        pending.abort();
        setQueue(null);
        setLinkStates({});
        setPhase('stale');
        return;
      }
      setLinkStates((prev) => ({ ...prev, [queueItemId]: { kind: 'error' } }));
    }
  }

  const readings: ExhibitReading[] = [];
  for (const claim of queue?.claims ?? []) {
    const st = linkStates[claim.queueItemId];
    const digest = claim.tier1Context?.sourceSha256;
    const reference = claim.invokedReferenceRaw;
    if (
      digest &&
      reference &&
      st?.kind === 'exhibit_advisory' &&
      st.advisory.state === 'advisory_only' &&
      st.advisory.pdfPage === claim.tier1Context?.pdfPage
    ) {
      readings.push({
        id: claim.queueItemId,
        digest,
        reference,
        advice: st.advisory,
      });
    }
  }

  const visibleClaims: LunaQueueClaim[] = (queue?.claims ?? []).filter((c) => {
    if (filter === 'pass1') return c.discoveredBy === 'pass1';
    if (filter === 'pass2') return c.discoveredBy === 'pass2_omission_recovery';
    if (filter === 'uncited')
      return c.decision1Eligibility === 'uncited_claim_human_review';
    if (filter === 'eligible') return canSelectForAdvice(c);
    return true;
  });

  const unavailableKey = queue?.unavailableReason
    ? (`lunaDeepReviewUnavailable_${queue.unavailableReason}` as const)
    : null;

  return (
    <section aria-label={t('lunaDeepReviewTitle')}>
      <h2>{t('lunaDeepReviewTitle')}</h2>
      {withdrawal === 'confirmed' && (
        <Notice>{t('lunaConsentWithdrawn')}</Notice>
      )}
      {withdrawal === 'error' && (
        <Notice error>{t('lunaConsentWithdrawalUnconfirmed')}</Notice>
      )}
      {withdrawal !== 'confirmed' && phase === 'running' && (
        <p role="status">{t('lunaDeepReviewRunning')}</p>
      )}
      {withdrawal !== 'confirmed' && phase === 'unavailable' && (
        <Notice>{t('lunaNotAvailable')}</Notice>
      )}
      {withdrawal !== 'confirmed' && phase === 'stale' && (
        <Notice>{t('lunaStale')}</Notice>
      )}
      {withdrawal !== 'confirmed' && phase === 'error' && (
        <Notice>{t('lunaDeepReviewError')}</Notice>
      )}
      {withdrawal !== 'confirmed' &&
        consentPolicy &&
        phase !== 'stale' &&
        phase !== 'unavailable' &&
        queue?.unavailableReason !== 'authorization_missing' && (
          <Button
            disabled={withdrawal === 'pending'}
            onClick={() => void withdrawAuthorization()}
          >
            {t('lunaWithdrawConsent')}
          </Button>
        )}
      {queue && withdrawal === 'idle' && (
        <div>
          <p>{t('lunaClientSummary')}</p>
          {compareExhibits(readings).map(([text, group]) => (
            <section key={text}>
              <h3>{t('lunaCompare')}</h3>
              <p>{text}</p>
              {group.map(({ id, advice }) => (
                <div key={id}>
                  <strong>{advice.exhibitFilename}</strong>
                  {` (p. ${advice.pdfPage}) — `}
                  {t(`modelAdvice_${advice.disposition}`)}
                  <blockquote>{advice.sourceQuote}</blockquote>
                </div>
              ))}
            </section>
          ))}
          <Notice>{t('lunaDeepReviewNotVerifiedNotice')}</Notice>
          {queue.status === 'partial' && <Notice>{t('lunaPartial')}</Notice>}
          {unavailableKey && <Notice>{t(unavailableKey)}</Notice>}
          {queue.unavailableReason === 'run_in_progress' && (
            <Button onClick={() => setRefresh((n) => n + 1)}>
              {t('lunaRefresh')}
            </Button>
          )}
          <dl>
            <dt>{t('lunaCoverageAnalyzed')}</dt>
            <dd>
              {queue.coverage.analyzedByLunaCount} /{' '}
              {queue.coverage.totalParagraphs}
            </dd>
            <dt>{t('lunaCoverageNotExamined')}</dt>
            <dd>{queue.coverage.notExaminedCount}</dd>
            <dt>{t('lunaCoverageInterrupted')}</dt>
            <dd>{queue.coverage.analysisInterruptedCount}</dd>
            <dt>{t('lunaMetricsPass1')}</dt>
            <dd>{queue.metrics.pass1ClaimsCount}</dd>
            <dt>{t('lunaMetricsPass2')}</dt>
            <dd>{queue.metrics.pass2NewClaimsCount}</dd>
          </dl>
          <p>{t('lunaBodyOnly')}</p>
          {consentPolicy && queue.claims.some(canSelectForAdvice) && (
            <p id={consentDescriptionId}>
              {t('lunaSelectedConsentDisclosure')}{' '}
              <strong>{consentPolicy.destination}</strong>.{' '}
              {t('lunaSelectedConsentScope')}
            </p>
          )}

          {queue.coverage.unscannedDocxParts.length > 0 && (
            <div>
              <p>{t('lunaUnscannedParts')}</p>
              <ul>
                {queue.coverage.unscannedDocxParts.map((part) => (
                  <li key={part}>{part}</li>
                ))}
              </ul>
            </div>
          )}
          <details>
            <summary>{t('lunaParagraphLedgerTitle')}</summary>
            <ul>
              {queue.coverage.paragraphs.map((p) => (
                <li key={p.ordinal}>
                  <strong>§{p.ordinal}</strong> — {stateLabel(p.state)}
                </li>
              ))}
            </ul>
          </details>
          {queue.claims.length > 0 && (
            <div role="group" aria-label={t('lunaDeepReviewTitle')}>
              {(
                [
                  ['all', t('lunaFilterAll')],
                  ['pass1', t('lunaFilterPass1')],
                  ['pass2', t('lunaFilterPass2')],
                  ['uncited', t('lunaFilterUncited')],
                  ['eligible', t('lunaFilterEligible')],
                ] as const
              ).map(([key, label]) => (
                <Button
                  key={key}
                  disabled={filter === key}
                  onClick={() => setFilter(key)}
                >
                  {label}
                </Button>
              ))}
            </div>
          )}
          {visibleClaims.length === 0 ? (
            queue.status === 'ok' && <p>{t('lunaQueueEmpty')}</p>
          ) : (
            <ul>
              {visibleClaims.map((claim) => {
                const st: SourceLinkState = linkStates[claim.queueItemId] ?? {
                  kind: 'idle',
                };
                return (
                  <li key={claim.queueItemId}>
                    <p>
                      <strong>§{claim.paragraphOrdinal}</strong> ·{' '}
                      {claim.discoveredBy === 'pass2_omission_recovery'
                        ? t('lunaBadgePass2')
                        : t('lunaBadgePass1')}{' '}
                      {claim.tier1Context && (
                        <span>
                          — {t('lunaTier1Immutable')}:{' '}
                          <strong>{claim.tier1Context.tier1Status}</strong>
                        </span>
                      )}
                      {st.kind === 'idle' && (
                        <span> · {t('lunaNoAiAdviceYet')}</span>
                      )}
                    </p>
                    {claim.tier1Context?.tier1RejectedMustRemainVisible && (
                      <Notice error>{t('lunaTier1RejectionBanner')}</Notice>
                    )}
                    {claim.quoteOmitsParagraphQualifier && (
                      <Notice>{t('lunaQualifierWarning')}</Notice>
                    )}
                    <blockquote>{claim.exactQuote}</blockquote>
                    {claim.tier1Context?.sourceExcerpt && (
                      <details>
                        <summary>{t('legalStored')}</summary>
                        <blockquote>
                          {claim.tier1Context.sourceExcerpt}
                        </blockquote>
                      </details>
                    )}
                    {canSelectForAdvice(claim) ? (
                      <Button
                        disabled={st.kind !== 'idle' || !consentPolicy}
                        aria-describedby={
                          consentPolicy ? consentDescriptionId : undefined
                        }
                        onClick={() => void examineSourceLink(claim)}
                      >
                        {t('lunaSelectForDecision1')}
                      </Button>
                    ) : !claim.quoteOmitsParagraphQualifier ? (
                      <p>
                        {t(
                          claim.decision1Eligibility ===
                            'skipped_tier1_already_caught'
                            ? 'lunaAdviceSkippedTier1Caught'
                            : 'lunaAdviceUnavailableInsufficientSource',
                        )}
                      </p>
                    ) : null}
                    {st.kind === 'loading' && (
                      <p role="status">{t('modelAdvicePending')}</p>
                    )}
                    {st.kind === 'error' && (
                      <Notice>{t('modelAdviceUnavailable')}</Notice>
                    )}
                    {st.kind === 'legal_advisory' && (
                      <div>
                        {st.conflictWithTier1Rejection && (
                          <Notice error>
                            {t('lunaAiTier1ConflictBanner')}
                          </Notice>
                        )}
                        <ModelAdviceResult
                          submitted={true}
                          failed={false}
                          unresolved={st.unresolved}
                          result={st.advisory}
                        />
                      </div>
                    )}
                    {st.kind === 'exhibit_advisory' &&
                      (st.advisory.state === 'not_evaluated' ? (
                        <Notice>
                          {st.advisory.uiStatus === 'insufficient_source'
                            ? t('lunaAdviceUnavailableInsufficientSource')
                            : t('modelAdviceUnavailable')}
                        </Notice>
                      ) : (
                        <div>
                          {st.advisory.aiConflictWithTier1Rejection && (
                            <Notice error>
                              {t('lunaAiTier1ConflictBanner')}
                            </Notice>
                          )}
                          <p>
                            <strong>{st.advisory.exhibitFilename}</strong> (p.{' '}
                            {st.advisory.pdfPage}) —{' '}
                            {t(`modelAdvice_${st.advisory.disposition}`)}
                          </p>
                          <blockquote>{st.advisory.sourceQuote}</blockquote>
                        </div>
                      ))}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
