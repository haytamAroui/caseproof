import { useId, useState } from 'react';
import { passReason } from './workbenchCopy';
import { useLocale } from '../../shared/i18n';
import { Button, Notice } from '../../shared/ui';
import { compareExhibits, type ExhibitReading } from './exhibitComparison';
import { ModelAdviceResult } from './LegalModelAdvisory';
import type {
  LunaParagraphState,
  LunaQueueClaim,
} from './lunaMultipassContract';
import {
  canSelectForAdvice,
  type LunaDeepReviewState,
  type LunaSourceLinkState,
} from './useLunaDeepReview';

type QueueFilter = 'all' | 'pass1' | 'pass2' | 'uncited' | 'eligible';

/**
 * Presentation view for lifted `useLunaDeepReview` state (M3.1).
 * Switching tabs never unmounts or aborts the parent hook's in-flight request.
 */
export function LunaDeepReview({ state }: { state: LunaDeepReviewState }) {
  const { t, locale, legalStatusLabel } = useLocale();
  const consentDescriptionId = useId();
  const [filter, setFilter] = useState<QueueFilter>('all');

  const {
    enabled,
    phase,
    queue,
    linkStates,
    withdrawal,
    consentPolicy,
    consentState,
    expiresAt,
    refreshQueue,
    withdrawAuthorization,
    examineSourceLink,
  } = state;

  if (!enabled || phase === 'idle' || phase === 'unavailable') return null;

  function stateLabel(pState: LunaParagraphState): string {
    if (pState === 'analyzed_by_luna') return t('lunaCoverageAnalyzed');
    if (pState === 'analysis_interrupted') return t('lunaCoverageInterrupted');
    return t('lunaCoverageNotExamined');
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
    <section
      aria-label={t('lunaDeepReviewTitle')}
      className="ai-review-panel"
      data-origin="ai"
    >
      <h2>{t('lunaDeepReviewTitle')}</h2>
      {(withdrawal === 'confirmed' || consentState === 'revoked') && (
        <Notice>{t('lunaConsentWithdrawn')}</Notice>
      )}
      {(withdrawal === 'error' ||
        consentState === 'withdrawal_unconfirmed') && (
        <Notice error>{t('lunaConsentWithdrawalUnconfirmed')}</Notice>
      )}
      {consentState === 'withdrawal_pending' && (
        <p role="status">
          {
            {
              fr: 'Retrait de l’autorisation en cours. Aucun nouvel envoi ne sera lancé ici pendant l’attente.',
              nl: 'Toestemming wordt ingetrokken. Hier worden in afwachting geen nieuwe verzoeken gestart.',
              en: 'Withdrawing consent. No new requests will start here while this is pending.',
            }[locale]
          }
        </p>
      )}
      {consentState === 'expired' && (
        <Notice>
          {
            {
              fr: 'Autorisation expirée. Aucun nouvel extrait ne sera envoyé. Revenez à la vérification pour autoriser cette version à nouveau.',
              nl: 'Toestemming verlopen. Er worden geen nieuwe fragmenten verzonden. Ga terug naar de verificatie om deze versie opnieuw toe te staan.',
              en: 'Consent expired. No new excerpts will be sent. Return to verification to authorize this revision again.',
            }[locale]
          }
        </Notice>
      )}
      {consentState === 'policy_changed' && (
        <Notice>
          {
            {
              fr: 'La destination du traitement a changé. Vérifiez les nouvelles conditions avant de relancer.',
              nl: 'De bestemming van de verwerking is gewijzigd. Controleer de nieuwe voorwaarden vóór een nieuwe analyse.',
              en: 'The processing destination changed. Review the new terms before restarting.',
            }[locale]
          }
        </Notice>
      )}
      {consentState === 'authorization_missing' && !queue && (
        <Notice>{t('lunaDeepReviewUnavailable_authorization_missing')}</Notice>
      )}
      {expiresAt !== null && (
        <p className="small">
          {
            {
              fr: 'Dernière autorisation confirmée : expiration prévue à',
              nl: 'Laatst bevestigde toestemming: vervalt om',
              en: 'Last confirmed consent: scheduled to expire at',
            }[locale]
          }{' '}
          <time dateTime={new Date(expiresAt).toISOString()}>
            {new Intl.DateTimeFormat(locale, {
              hour: '2-digit',
              minute: '2-digit',
              second: '2-digit',
            }).format(new Date(expiresAt))}
          </time>
        </p>
      )}
      {withdrawal === 'idle' && phase === 'running' && (
        <p role="status">{t('lunaDeepReviewRunning')}</p>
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
        queue?.unavailableReason !== 'authorization_missing' && (
          <div className="catalog-actions">
            <Button
              className="button-secondary"
              disabled={withdrawal === 'pending'}
              onClick={() => void withdrawAuthorization()}
            >
              {t('lunaWithdrawConsent')}
            </Button>
            <span className="small">{t('lunaConsentNotRecalledHint')}</span>
          </div>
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
            <Button onClick={refreshQueue}>{t('lunaRefresh')}</Button>
          )}
          <dl>
            <dt>{t('lunaCoverageAnalyzed')}</dt>
            <dd className="tabular-nums">
              {queue.coverage.analyzedByLunaCount} /{' '}
              {queue.coverage.totalParagraphs}
            </dd>
            <dt>{t('lunaCoverageNotExamined')}</dt>
            <dd className="tabular-nums">{queue.coverage.notExaminedCount}</dd>
            <dt>{t('lunaCoverageInterrupted')}</dt>
            <dd className="tabular-nums">
              {queue.coverage.analysisInterruptedCount}
            </dd>
            <dt>{t('lunaMetricsPass1')}</dt>
            <dd className="tabular-nums">{queue.metrics.pass1ClaimsCount}</dd>
            <dt>{t('lunaMetricsPass2')}</dt>
            <dd className="tabular-nums">
              {queue.metrics.pass2NewClaimsCount}
            </dd>
          </dl>
          <p>{t('lunaBodyOnly')}</p>
          {consentPolicy && queue.claims.some(canSelectForAdvice) && (
            <p id={consentDescriptionId}>
              {t('lunaSelectedConsentDisclosure')}{' '}
              <strong>{consentPolicy.destination}</strong>.{' '}
              {t('lunaSelectedConsentScope')} {t('lunaConsentExpiryNote')}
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
                  <strong>§{p.ordinal}</strong> · {stateLabel(p.state)}
                  <small>
                    {' '}
                    · {passReason(locale, p.pass1Status)}
                    {p.pass2Status !== 'not_run' &&
                    p.pass2Status !== p.pass1Status
                      ? ' · ' + passReason(locale, p.pass2Status)
                      : ''}
                  </small>
                </li>
              ))}
            </ul>
          </details>
          {queue.claims.length > 0 && (
            <div
              className="catalog-actions"
              role="group"
              aria-label={t('lunaDeepReviewTitle')}
            >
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
                  className="button-secondary button-compact"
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
                const st: LunaSourceLinkState = linkStates[
                  claim.queueItemId
                ] ?? {
                  kind: 'idle',
                };
                return (
                  <li key={claim.queueItemId} data-origin="ai">
                    <p>
                      <strong>§{claim.paragraphOrdinal}</strong> ·{' '}
                      {claim.discoveredBy === 'pass2_omission_recovery'
                        ? t('lunaBadgePass2')
                        : t('lunaBadgePass1')}{' '}
                      {claim.tier1Context && (
                        <span>
                          — {t('lunaTier1Immutable')}:{' '}
                          <strong>
                            {legalStatusLabel(
                              claim.tier1Context.tier1Status as
                                'PASS' | 'FAIL' | 'UNVERIFIED' | 'UNDETERMINED',
                            )}{' '}
                            ({claim.tier1Context.tier1Status})
                          </strong>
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
