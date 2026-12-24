import type { SessionController } from '../session';
import type {
  ConsentScope,
  DeepReviewConsentReceipt,
} from './deepReviewConsent';

export type PendingDeepReviewWithdrawal = { kind: 'withdrawal_pending' };

export type DeepReviewChoice =
  | PendingDeepReviewWithdrawal
  | { kind: 'granted'; receipt: DeepReviewConsentReceipt }
  | {
      kind:
        | 'engine_only'
        | 'unconfirmed'
        | 'withdrawal_unconfirmed'
        | 'revoked'
        | 'expired'
        | 'authorization_missing';
    };

type SessionChoices = {
  epoch: number;
  revisions: Map<string, DeepReviewChoice>;
  version: number;
};
const choices = new WeakMap<SessionController, SessionChoices>();
const listeners = new WeakMap<SessionController, Set<() => void>>();

export function subscribeDeepReviewChoice(
  controller: SessionController,
  listener: () => void,
) {
  let subscribed = listeners.get(controller);
  if (!subscribed) {
    subscribed = new Set();
    listeners.set(controller, subscribed);
  }
  subscribed.add(listener);
  return () => {
    subscribed.delete(listener);
  };
}

export function deepReviewChoiceVersion(
  controller: SessionController,
  epoch: number,
) {
  const session = choices.get(controller);
  return session?.epoch === epoch ? session.version : 0;
}

function key(scope: ConsentScope): string {
  return JSON.stringify([scope.caseId, scope.briefId, scope.snapshot]);
}

/** A local workflow choice, not a permission or a cache of server authority. */
export function recordDeepReviewChoice(
  controller: SessionController,
  epoch: number,
  scope: ConsentScope,
  choice: DeepReviewChoice,
  expectedPending?: PendingDeepReviewWithdrawal,
) {
  controller.assert(epoch);
  if (choice.kind === 'granted') {
    const { receipt } = choice;
    if (
      receipt.status !== 'granted' ||
      receipt.queueItemId !== null ||
      key(receipt.scope) !== key(scope) ||
      receipt.expiresAt === null ||
      receipt.expiresAt <= Date.now()
    ) {
      throw Error('Invalid revision consent receipt');
    }
  }
  let session = choices.get(controller);
  if (!session || session.epoch !== epoch) {
    session = { epoch, revisions: new Map(), version: 0 };
    choices.set(controller, session);
  }
  // The latest explicit consent choice takes precedence over stale browser
  // history entries. It never crosses session, draft or snapshot boundaries.
  const previous = session.revisions.get(key(scope));
  if (previous?.kind === 'withdrawal_pending' && previous !== expectedPending)
    throw Error('A withdrawal is already being reconciled');
  if (expectedPending && previous !== expectedPending)
    throw Error('Withdrawal no longer belongs to the current choice');
  session.revisions.set(key(scope), choice);
  session.version++;
  for (const listener of listeners.get(controller) ?? []) listener();
}

export function beginDeepReviewWithdrawal(
  controller: SessionController,
  epoch: number,
  scope: ConsentScope,
): PendingDeepReviewWithdrawal {
  const pending: PendingDeepReviewWithdrawal = { kind: 'withdrawal_pending' };
  recordDeepReviewChoice(controller, epoch, scope, pending);
  return pending;
}

/** Never let a late receipt or lost response overwrite a newer explicit choice. */
export function finishDeepReviewWithdrawal(
  controller: SessionController,
  epoch: number,
  scope: ConsentScope,
  pending: PendingDeepReviewWithdrawal,
  confirmed: boolean,
): boolean {
  if (
    !controller.getSnapshot().connected ||
    controller.getSnapshot().epoch !== epoch ||
    readDeepReviewChoice(controller, epoch, scope) !== pending
  )
    return false;
  recordDeepReviewChoice(
    controller,
    epoch,
    scope,
    { kind: confirmed ? 'revoked' : 'withdrawal_unconfirmed' },
    pending,
  );
  return true;
}

export function readDeepReviewChoice(
  controller: SessionController,
  epoch: number,
  scope: ConsentScope,
): DeepReviewChoice | undefined {
  const session = choices.get(controller);
  if (!session || session.epoch !== epoch) return undefined;
  const choice = session.revisions.get(key(scope));
  if (
    choice?.kind === 'granted' &&
    choice.receipt.expiresAt !== null &&
    choice.receipt.expiresAt <= Date.now()
  )
    return { kind: 'expired' };
  return choice;
}
