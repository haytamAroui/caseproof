import type { SessionController } from '../session';
import type {
  ConsentScope,
  DeepReviewConsentReceipt,
} from './deepReviewConsent';

export type DeepReviewChoice =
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
};
const choices = new WeakMap<SessionController, SessionChoices>();

function key(scope: ConsentScope): string {
  return JSON.stringify([scope.caseId, scope.briefId, scope.snapshot]);
}

/** A local workflow choice, not a permission or a cache of server authority. */
export function recordDeepReviewChoice(
  controller: SessionController,
  epoch: number,
  scope: ConsentScope,
  choice: DeepReviewChoice,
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
    session = { epoch, revisions: new Map() };
    choices.set(controller, session);
  }
  // The latest explicit consent choice takes precedence over stale browser
  // history entries. It never crosses session, draft or snapshot boundaries.
  session.revisions.set(key(scope), choice);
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
