import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ApiError,
  changeDeepReviewConsent,
  readDeepReviewConsentPolicy,
  readDeepReviewChoice,
  recordDeepReviewChoice,
  beginDeepReviewWithdrawal,
  finishDeepReviewWithdrawal,
  subscribeDeepReviewChoice,
  deepReviewChoiceVersion,
  type ApiClient,
  type DeepReviewConsentPolicy,
  type DossierView,
} from '../../shared/api';
import { useSession, useSessionController } from '../../shared/session';
import {
  parseExhibitDecision1Advisory,
  parseLunaMultipassQueue,
  parseSelectionEnvelope,
  type ExhibitDecision1Advisory,
  type LunaMultipassQueue,
  type LunaMultipassScope,
  type LunaQueueClaim,
} from './lunaMultipassContract';
import {
  parseModelAdvisory,
  type ModelAdvisory,
  type ModelLegalRow,
} from './modelAdvisoryContract';

export type LunaSourceLinkState =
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

export type LunaPhase =
  'idle' | 'unavailable' | 'running' | 'ready' | 'stale' | 'error';

export function canSelectForAdvice(claim: LunaQueueClaim): boolean {
  return (
    claim.decision1Eligibility === 'eligible_on_selection' &&
    Boolean(claim.tier1Context?.referenceId) &&
    !claim.quoteOmitsParagraphQualifier
  );
}

export interface LunaDeepReviewState {
  enabled: boolean;
  phase: LunaPhase;
  queue: LunaMultipassQueue | null;
  linkStates: Record<string, LunaSourceLinkState>;
  withdrawal: 'idle' | 'pending' | 'confirmed' | 'error';
  consentPolicy: DeepReviewConsentPolicy | null;
  consentState:
    | 'unknown'
    | 'granted'
    | 'expired'
    | 'revoked'
    | 'authorization_missing'
    | 'policy_changed'
    | 'unconfirmed'
    | 'withdrawal_unconfirmed'
    | 'withdrawal_pending';
  expiresAt: number | null;
  selectedAdviceEnabled: boolean;
  legacyAdviceEnabled: boolean;
  refreshQueue: () => void;
  withdrawAuthorization: () => Promise<void>;
  examineSourceLink: (claim: LunaQueueClaim) => Promise<void>;
  /** Hide the AI review tab completely when unavailable/disabled (T11). */
  showAiTab: boolean;
}

/**
 * Lifted Luna & Decision-1 state owned above workspace tab boundaries (M3.1).
 * Switching between Verification / Coverage / Legal / AI review never aborts
 * an in-flight Requesty call and never re-dispatches POST /luna-queue.
 */
export function useLunaDeepReview({
  api,
  scope,
  enabled,
  legalCheck,
}: {
  api: ApiClient;
  scope: LunaMultipassScope;
  enabled: boolean;
  legalCheck?: DossierView['legal_check'];
}): LunaDeepReviewState {
  const session = useSession();
  const controller = useSessionController();
  const { caseId, briefId, snapshot } = scope;
  const active = enabled && session.connected;
  const scopeIdentity = JSON.stringify([
    session.epoch,
    caseId,
    briefId,
    snapshot,
  ]);
  // The pending DELETE belongs to the session, not a component/tab.
  // Subscribe to its memory-only ordering state, including after a remount.
  useSyncExternalStore(
    useCallback(
      (listener) => subscribeDeepReviewChoice(controller, listener),
      [controller],
    ),
    useCallback(
      () => deepReviewChoiceVersion(controller, session.epoch),
      [controller, session.epoch],
    ),
  );
  const choice = readDeepReviewChoice(controller, session.epoch, scope);
  const choiceKind = choice?.kind;
  const expiresAt =
    choice?.kind === 'granted' ? choice.receipt.expiresAt : null;
  const choiceDestination =
    choice?.kind === 'granted' ? choice.receipt.destination : null;
  const [stateScope, setStateScope] = useState('');
  // A grant's deadline is displayed only when it is known from a validated
  // receipt. Re-render at the exact deadline even if the user is idle.
  const [, updateClock] = useState(0);
  useEffect(() => {
    if (!active || expiresAt === null) return;
    const timer = setTimeout(
      () => updateClock((n) => n + 1),
      Math.max(0, expiresAt - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [active, expiresAt]);

  const [refresh, setRefresh] = useState(0);
  const requestScope = useRef<AbortController | null>(null);
  const pendingSelections = useRef(new Set<string>());
  const withdrawLock = useRef(false);
  const [withdrawal, setWithdrawal] = useState<
    'idle' | 'pending' | 'confirmed' | 'error'
  >('idle');
  const [phase, setPhase] = useState<LunaPhase>('idle');
  const [queue, setQueue] = useState<LunaMultipassQueue | null>(null);
  const [linkStates, setLinkStates] = useState<
    Record<string, LunaSourceLinkState>
  >({});

  const consentQuery = useQuery({
    queryKey: ['deep-review-consent-policy', session.epoch, caseId, briefId],
    enabled: active,
    retry: false,
    queryFn: ({ signal }) =>
      readDeepReviewConsentPolicy(api, { caseId, briefId }, signal),
  });

  const consentStatus = consentQuery.status;
  const consentDestination = consentQuery.data?.destination ?? null;
  const policyChanged = Boolean(
    choiceDestination &&
    consentDestination &&
    choiceDestination !== consentDestination,
  );
  const stopped =
    choiceKind === 'revoked' ||
    choiceKind === 'expired' ||
    choiceKind === 'unconfirmed' ||
    choiceKind === 'withdrawal_unconfirmed' ||
    choiceKind === 'withdrawal_pending' ||
    choiceKind === 'engine_only' ||
    choiceKind === 'authorization_missing' ||
    policyChanged;
  const basePath = `/v2/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(briefId)}/dossier/snapshots/${encodeURIComponent(snapshot)}/deep-review`;

  useEffect(() => {
    if (!active) {
      pendingSelections.current.clear();
      return;
    }
    if (stopped) {
      requestScope.current?.abort();
      requestScope.current = null;
      pendingSelections.current.clear();
      // Keep old queue/AI opinions inaccessible when the exact authority
      // expires or becomes uncertain. A renewed grant is a fresh action.
      void Promise.resolve().then(() => {
        setStateScope(scopeIdentity);
        setQueue(null);
        setLinkStates({});
        setPhase('ready');
      });
      return;
    }
    if (consentStatus === 'pending') {
      return;
    }
    if (consentStatus === 'error' || !consentDestination) {
      requestScope.current?.abort();
      requestScope.current = null;
      pendingSelections.current.clear();
      void Promise.resolve().then(() => {
        setStateScope(scopeIdentity);
        setQueue(null);
        setLinkStates({});
        setWithdrawal('idle');
        setPhase('unavailable');
      });
      return;
    }
    const abort = new AbortController();
    requestScope.current = abort;
    const epoch = controller.getSnapshot().epoch;
    const activeScope = { caseId, briefId, snapshot };
    void Promise.resolve().then(async () => {
      if (abort.signal.aborted) return;
      setStateScope(scopeIdentity);
      setPhase('running');
      setQueue(null);
      setLinkStates({});
      setWithdrawal('idle');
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
        if (abort.signal.aborted) return;
        // A queue response racing a withdrawal cannot replace that newer choice.
        const currentChoice = readDeepReviewChoice(
          controller,
          epoch,
          activeScope,
        );
        if (
          currentChoice?.kind === 'withdrawal_pending' ||
          currentChoice?.kind === 'withdrawal_unconfirmed' ||
          currentChoice?.kind === 'revoked'
        )
          return;
        if (parsed.unavailableReason === 'authorization_missing') {
          // A valid policy is not proof of an active grant. Remember this
          // response for this session; navigating back cannot start a call.
          recordDeepReviewChoice(controller, epoch, activeScope, {
            kind: 'authorization_missing',
          });
        }
        setQueue(parsed);
        setPhase('ready');
      } catch (err) {
        if (abort.signal.aborted) return;
        if (
          err instanceof ApiError &&
          (err.status === 412 || err.status === 409)
        ) {
          setPhase('stale');
        } else if (
          err instanceof ApiError &&
          [403, 404, 405].includes(err.status)
        ) {
          setPhase('unavailable');
        } else {
          setPhase('error');
        }
      }
    });
    return () => {
      abort.abort();
      requestScope.current = null;
    };
  }, [
    active,
    api,
    basePath,
    caseId,
    briefId,
    snapshot,
    consentStatus,
    consentDestination,
    controller,
    session.epoch,
    refresh,
    scopeIdentity,
    stopped,
  ]);

  const legalRows: ModelLegalRow[] = legalCheck?.rows ?? [];
  const corpusHash = legalCheck?.corpus_pack_sha256 ?? '';
  const consentPolicy =
    active &&
    !stopped &&
    !consentQuery.isError &&
    consentQuery.data &&
    (stateScope !== scopeIdentity ||
      !queue ||
      queue.destination === consentQuery.data.destination)
      ? consentQuery.data
      : null;

  async function withdrawAuthorization() {
    const current = requestScope.current;
    if (
      stopped ||
      !current ||
      current.signal.aborted ||
      !consentPolicy ||
      withdrawLock.current
    )
      return;
    const epoch = controller.getSnapshot().epoch;
    let pending: ReturnType<typeof beginDeepReviewWithdrawal>;
    try {
      pending = beginDeepReviewWithdrawal(controller, epoch, scope);
    } catch {
      return; // A competing withdrawal or a disconnected session owns the result.
    }
    withdrawLock.current = true;
    setWithdrawal('pending');
    // Immediately hide/stop queue and selected advice. Its own AbortController
    // must not cancel the independently authorized DELETE on navigation.
    current.abort();
    setQueue(null);
    setLinkStates({});
    const revokeRequest = controller.requestController();
    const timeout = setTimeout(() => revokeRequest.controller.abort(), 15_000);
    let confirmed = false;
    try {
      await changeDeepReviewConsent(
        api,
        scope,
        consentPolicy,
        null,
        'revoke',
        revokeRequest.controller.signal,
      );
      controller.assert(epoch);
      confirmed = !revokeRequest.controller.signal.aborted;
    } catch {
      // The server might have processed the DELETE already. No automatic
      // restart or retry is permitted on a missing/malformed acknowledgment.
    } finally {
      clearTimeout(timeout);
      revokeRequest.release();
      finishDeepReviewWithdrawal(controller, epoch, scope, pending, confirmed);
      withdrawLock.current = false;
    }
  }

  async function examineSourceLink(claim: LunaQueueClaim) {
    const { queueItemId, tier1Context } = claim;
    const refId = tier1Context?.referenceId;
    const pending = requestScope.current;
    if (
      stopped ||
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
      let next: LunaSourceLinkState;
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

  const sameScope = stateScope === scopeIdentity;
  const effectivePhase: LunaPhase = active && sameScope ? phase : 'idle';
  const effectiveQueue = active && sameScope && !stopped ? queue : null;
  const effectiveLinkStates = active && sameScope && !stopped ? linkStates : {};
  const effectiveWithdrawal: LunaDeepReviewState['withdrawal'] =
    choiceKind === 'withdrawal_pending'
      ? 'pending'
      : choiceKind === 'withdrawal_unconfirmed'
        ? 'error'
        : choiceKind === 'revoked'
          ? 'confirmed'
          : active && sameScope
            ? withdrawal
            : 'idle';
  const consentState: LunaDeepReviewState['consentState'] = policyChanged
    ? 'policy_changed'
    : choiceKind === 'revoked'
      ? 'revoked'
      : choiceKind === 'expired'
        ? 'expired'
        : choiceKind === 'unconfirmed'
          ? 'unconfirmed'
          : choiceKind === 'withdrawal_pending'
            ? 'withdrawal_pending'
            : choiceKind === 'withdrawal_unconfirmed'
              ? 'withdrawal_unconfirmed'
              : choiceKind === 'authorization_missing' ||
                  effectiveQueue?.unavailableReason === 'authorization_missing'
                ? 'authorization_missing'
                : choiceKind === 'granted' && consentPolicy
                  ? 'granted'
                  : 'unknown';
  const showAiTab =
    active &&
    !consentQuery.isError &&
    Boolean(consentDestination) &&
    effectivePhase !== 'idle' &&
    effectivePhase !== 'unavailable';
  const mayOfferAdvice =
    active &&
    !stopped &&
    effectiveWithdrawal === 'idle' &&
    consentState !== 'authorization_missing' &&
    effectivePhase !== 'stale';
  return {
    enabled: active,
    phase: effectivePhase,
    queue: effectiveQueue,
    linkStates: effectiveLinkStates,
    withdrawal: effectiveWithdrawal,
    consentPolicy,
    consentState,
    expiresAt: consentState === 'granted' ? expiresAt : null,
    selectedAdviceEnabled: mayOfferAdvice && Boolean(consentPolicy),
    // The independently signed legacy model-capability lookup remains its
    // own authority. Never mount it for an explicit engine-only choice.
    legacyAdviceEnabled: mayOfferAdvice,
    refreshQueue: () => {
      if (!stopped) setRefresh((n) => n + 1);
    },
    withdrawAuthorization,
    examineSourceLink,
    showAiTab,
  };
}
