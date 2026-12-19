import { useEffect, useRef, useState } from 'react';
import { ApiError, type ApiClient, type DossierView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSession, useSessionController } from '../../shared/session';
import { Button, Notice } from '../../shared/ui';
import { ModelAdviceResult } from './LegalModelAdvisory';
import {
  parseExhibitDecision1Advisory,
  parseLunaMultipassQueue,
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

type SourceLinkState =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'insufficient_source' }
  | { kind: 'skipped_tier1_caught' }
  | { kind: 'error' }
  | {
      kind: 'legal_advisory';
      advisory: ModelAdvisory;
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
  const dispatchedForKey = useRef<string | null>(null);
  const [phase, setPhase] = useState<
    'idle' | 'disabled' | 'running' | 'ready' | 'error'
  >('idle');
  const [queue, setQueue] = useState<LunaMultipassQueue | null>(null);
  const [filter, setFilter] = useState<QueueFilter>('all');
  const [linkStates, setLinkStates] = useState<Record<string, SourceLinkState>>(
    {},
  );

  const basePath = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}/dossier/snapshots/${encodeURIComponent(scope.snapshot)}/deep-review`;
  const runKey = `${session.epoch}:${scope.caseId}:${scope.briefId}:${scope.snapshot}`;

  // Automatic background chaining on the exact same snapshot (1 click from Verify):
  // no "Activate Luna" button, no model selector, no deployment flag exposed in UI.
  useEffect(() => {
    if (!session.connected) return;
    if (dispatchedForKey.current === runKey) return;
    dispatchedForKey.current = runKey;

    const abort = new AbortController();
    const epoch = controller.getSnapshot().epoch;
    setPhase('running');
    setQueue(null);
    setLinkStates({});

    void (async () => {
      try {
        const response = await api.post(
          `${basePath}/luna-queue`,
          { enable_pass2: true },
          abort.signal,
          { snapshot: scope.snapshot },
        );
        if (abort.signal.aborted) return;
        controller.assert(epoch);
        const parsed = parseLunaMultipassQueue(response, scope);
        if (parsed) {
          setQueue(parsed);
          setPhase('ready');
        } else {
          setPhase('error');
        }
      } catch (err) {
        if (abort.signal.aborted) return;
        // Deployment flag disabled server-side (404/405) -> stay completely hidden.
        if (
          err instanceof ApiError &&
          (err.status === 404 || err.status === 405)
        ) {
          setPhase('disabled');
          return;
        }
        setPhase('error');
      }
    })();

    return () => {
      abort.abort();
    };
  }, [api, basePath, controller, runKey, scope, session.connected]);

  if (phase === 'idle' || phase === 'disabled') return null;

  const legalRows: ModelLegalRow[] = legalCheck?.rows ?? [];
  const corpusHash = legalCheck?.corpus_pack_sha256 ?? '';

  function stateLabel(state: LunaParagraphState): string {
    if (state === 'analyzed_by_luna') return t('lunaCoverageAnalyzed');
    if (state === 'analysis_interrupted') return t('lunaCoverageInterrupted');
    return t('lunaCoverageNotExamined');
  }

  async function examineSourceLink(claim: LunaQueueClaim) {
    const current = linkStates[claim.queueItemId];
    if (current && current.kind !== 'idle' && current.kind !== 'error') return;

    if (claim.decision1Eligibility === 'skipped_tier1_already_caught') {
      setLinkStates((prev) => ({
        ...prev,
        [claim.queueItemId]: { kind: 'skipped_tier1_caught' },
      }));
      return;
    }

    const refId = claim.tier1Context?.referenceId ?? '';
    const matchedLegalRow =
      claim.decision1Eligibility === 'eligible_on_selection' && refId
        ? (legalRows.find((r) => r.reference_id === refId) ?? null)
        : null;

    if (matchedLegalRow && corpusHash) {
      setLinkStates((prev) => ({
        ...prev,
        [claim.queueItemId]: { kind: 'loading' },
      }));
      const epoch = controller.getSnapshot().epoch;
      try {
        const modelPath = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}/dossier/snapshots/${encodeURIComponent(scope.snapshot)}/references/${encodeURIComponent(matchedLegalRow.reference_id)}/model-advisory`;
        const res = await api.post(modelPath, {}, undefined, {
          snapshot: scope.snapshot,
        });
        controller.assert(epoch);
        const parsed = parseModelAdvisory(
          res,
          {
            caseId: scope.caseId,
            briefId: scope.briefId,
            snapshot: scope.snapshot,
            corpusHash,
          },
          matchedLegalRow,
        );
        if (!parsed) {
          setLinkStates((prev) => ({
            ...prev,
            [claim.queueItemId]: { kind: 'error' },
          }));
          return;
        }
        const conflictWithTier1Rejection =
          (claim.tier1Context?.tier1RejectedMustRemainVisible === true ||
            matchedLegalRow.status === 'FAIL') &&
          parsed.state === 'advisory_only' &&
          parsed.disposition === 'no_issue_suggested';
        setLinkStates((prev) => ({
          ...prev,
          [claim.queueItemId]: {
            kind: 'legal_advisory',
            advisory: parsed,
            conflictWithTier1Rejection,
          },
        }));
      } catch {
        setLinkStates((prev) => ({
          ...prev,
          [claim.queueItemId]: { kind: 'error' },
        }));
      }
      return;
    }

    if (
      claim.decision1Eligibility === 'eligible_on_selection' &&
      claim.tier1Context?.findingKind === 'exhibit' &&
      refId
    ) {
      setLinkStates((prev) => ({
        ...prev,
        [claim.queueItemId]: { kind: 'loading' },
      }));
      const epoch = controller.getSnapshot().epoch;
      try {
        const res = await api.post(
          `${basePath}/exhibit-advisory`,
          {
            queue_item_id: claim.queueItemId,
            exhibit_reference_id: refId,
            paragraph_ordinal: claim.paragraphOrdinal,
          },
          undefined,
          { snapshot: scope.snapshot },
        );
        controller.assert(epoch);
        const parsed = parseExhibitDecision1Advisory(
          res,
          scope,
          claim.queueItemId,
        );
        if (!parsed) {
          setLinkStates((prev) => ({
            ...prev,
            [claim.queueItemId]: { kind: 'error' },
          }));
          return;
        }
        setLinkStates((prev) => ({
          ...prev,
          [claim.queueItemId]: { kind: 'exhibit_advisory', advisory: parsed },
        }));
      } catch {
        setLinkStates((prev) => ({
          ...prev,
          [claim.queueItemId]: { kind: 'error' },
        }));
      }
      return;
    }

    setLinkStates((prev) => ({
      ...prev,
      [claim.queueItemId]: { kind: 'insufficient_source' },
    }));
  }

  const visibleClaims: LunaQueueClaim[] = (queue?.claims ?? []).filter((c) => {
    if (filter === 'pass1') return c.discoveredBy === 'pass1';
    if (filter === 'pass2') return c.discoveredBy === 'pass2_omission_recovery';
    if (filter === 'uncited')
      return c.decision1Eligibility === 'uncited_claim_human_review';
    if (filter === 'eligible')
      return c.decision1Eligibility === 'eligible_on_selection';
    return true;
  });

  const unavailableKey = queue?.unavailableReason
    ? (`lunaDeepReviewUnavailable_${queue.unavailableReason}` as const)
    : null;

  return (
    <section aria-label={t('lunaDeepReviewTitle')}>
      <h2>{t('lunaDeepReviewTitle')}</h2>
      {phase === 'running' && <p role="status">{t('lunaDeepReviewRunning')}</p>}
      {phase === 'error' && <Notice>{t('lunaDeepReviewError')}</Notice>}
      {queue && (
        <div>
          <p>{t('lunaClientSummary')}</p>
          <Notice>{t('lunaDeepReviewNotVerifiedNotice')}</Notice>
          {unavailableKey && <Notice>{t(unavailableKey)}</Notice>}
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
          {queue.coverage.unscannedDocxParts.length > 0 && (
            <Notice>
              {t('lunaUnscannedParts')}:{' '}
              {queue.coverage.unscannedDocxParts.join(', ')}
            </Notice>
          )}
          <details>
            <summary>{t('lunaParagraphLedgerTitle')}</summary>
            <ul>
              {queue.coverage.paragraphs.map((p) => (
                <li key={p.ordinal}>
                  <strong>§{p.ordinal}</strong> — {stateLabel(p.state)} (P1:{' '}
                  {p.pass1Status}, P2: {p.pass2Status})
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
            <p>{t('lunaQueueEmpty')}</p>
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
                    <Button
                      disabled={st.kind !== 'idle' && st.kind !== 'error'}
                      onClick={() => void examineSourceLink(claim)}
                    >
                      {t('lunaSelectForDecision1')}
                    </Button>
                    {st.kind === 'loading' && (
                      <p role="status">{t('modelAdvicePending')}</p>
                    )}
                    {st.kind === 'error' && (
                      <Notice>{t('modelAdviceUnavailable')}</Notice>
                    )}
                    {st.kind === 'insufficient_source' && (
                      <Notice>
                        {t('lunaAdviceUnavailableInsufficientSource')}
                      </Notice>
                    )}
                    {st.kind === 'skipped_tier1_caught' && (
                      <Notice>{t('lunaAdviceSkippedTier1Caught')}</Notice>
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
                            {st.advisory.pdfPage}) — {st.advisory.disposition}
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
