import { describe, expect, it, vi } from 'vitest';
import { SessionController } from '../session';
import {
  readDeepReviewChoice,
  beginDeepReviewWithdrawal,
  finishDeepReviewWithdrawal,
  subscribeDeepReviewChoice,
  recordDeepReviewChoice,
} from './deepReviewChoice';
import type {
  ConsentScope,
  DeepReviewConsentReceipt,
} from './deepReviewConsent';

const scope: ConsentScope = {
  caseId: 'case',
  briefId: 'brief',
  snapshot: 'a'.repeat(64),
};
const receipt = (now: number): DeepReviewConsentReceipt => ({
  scope,
  status: 'granted',
  queueItemId: null,
  destination: 'Requesty EU',
  termsVersion: 'caseproof-requesty-eu-v1',
  expiresAt: now + 300_000,
});

describe('revision-scoped deep review workflow choice (no server authority)', () => {
  it('lets a new validated grant supersede engine-only and uncertain states, never across revisions or sessions', () => {
    const controller = new SessionController();
    controller.connect({ getBearer: async () => 'synthetic-only' });
    const { epoch } = controller.getSnapshot();
    recordDeepReviewChoice(controller, epoch, scope, { kind: 'engine_only' });
    expect(readDeepReviewChoice(controller, epoch, scope)?.kind).toBe(
      'engine_only',
    );
    recordDeepReviewChoice(controller, epoch, scope, { kind: 'unconfirmed' });
    const grant = receipt(Date.now());
    recordDeepReviewChoice(controller, epoch, scope, {
      kind: 'granted',
      receipt: grant,
    });
    expect(readDeepReviewChoice(controller, epoch, scope)).toEqual({
      kind: 'granted',
      receipt: grant,
    });
    expect(
      readDeepReviewChoice(controller, epoch, {
        ...scope,
        snapshot: 'b'.repeat(64),
      }),
    ).toBeUndefined();
    expect(
      readDeepReviewChoice(controller, epoch, { ...scope, briefId: 'another' }),
    ).toBeUndefined();
    expect(() =>
      recordDeepReviewChoice(controller, epoch, scope, {
        kind: 'granted',
        receipt: { ...grant, scope: { ...scope, briefId: 'wrong' } },
      }),
    ).toThrow();
    expect(() =>
      recordDeepReviewChoice(controller, epoch, scope, {
        kind: 'granted',
        receipt: { ...grant, queueItemId: 'lclaim-' + 'a'.repeat(32) },
      }),
    ).toThrow();
    controller.clear();
    controller.connect({ getBearer: async () => 'another-synthetic' });
    expect(
      readDeepReviewChoice(controller, controller.getSnapshot().epoch, scope),
    ).toBeUndefined();
    expect(() =>
      recordDeepReviewChoice(controller, epoch, scope, {
        kind: 'granted',
        receipt: grant,
      }),
    ).toThrow();
  });
  it('expires at the actual deadline and records revocation or uncertainty without granting access', () => {
    const now = 1760000000000;
    vi.useFakeTimers();
    vi.setSystemTime(now);
    try {
      const controller = new SessionController();
      controller.connect({ getBearer: async () => 'synthetic-only' });
      const { epoch } = controller.getSnapshot();
      const grant = receipt(now);
      recordDeepReviewChoice(controller, epoch, scope, {
        kind: 'granted',
        receipt: grant,
      });
      vi.setSystemTime(now + 299_999);
      expect(readDeepReviewChoice(controller, epoch, scope)?.kind).toBe(
        'granted',
      );
      vi.setSystemTime(now + 300_000);
      expect(readDeepReviewChoice(controller, epoch, scope)?.kind).toBe(
        'expired',
      );
      expect(() =>
        recordDeepReviewChoice(controller, epoch, scope, {
          kind: 'granted',
          receipt: grant,
        }),
      ).toThrow();
      recordDeepReviewChoice(controller, epoch, scope, { kind: 'revoked' });
      expect(readDeepReviewChoice(controller, epoch, scope)?.kind).toBe(
        'revoked',
      );
      recordDeepReviewChoice(controller, epoch, scope, {
        kind: 'withdrawal_unconfirmed',
      });
      expect(readDeepReviewChoice(controller, epoch, scope)?.kind).toBe(
        'withdrawal_unconfirmed',
      );
    } finally {
      vi.useRealTimers();
    }
  });

  it('fences a live withdrawal across navigation and refuses a late receipt after a fresh grant', () => {
    const controller = new SessionController();
    controller.connect({ getBearer: async () => 'synthetic-only' });
    const { epoch } = controller.getSnapshot();
    recordDeepReviewChoice(controller, epoch, scope, {
      kind: 'granted',
      receipt: receipt(Date.now()),
    });
    const observer = vi.fn();
    const unsubscribe = subscribeDeepReviewChoice(controller, observer);
    const pending = beginDeepReviewWithdrawal(controller, epoch, scope);
    expect(readDeepReviewChoice(controller, epoch, scope)).toBe(pending);
    expect(() =>
      recordDeepReviewChoice(controller, epoch, scope, {
        kind: 'granted',
        receipt: receipt(Date.now()),
      }),
    ).toThrow();
    expect(observer).toHaveBeenCalledTimes(1);
    expect(
      finishDeepReviewWithdrawal(controller, epoch, scope, pending, false),
    ).toBe(true);
    expect(readDeepReviewChoice(controller, epoch, scope)?.kind).toBe(
      'withdrawal_unconfirmed',
    );
    const freshGrant = receipt(Date.now());
    recordDeepReviewChoice(controller, epoch, scope, {
      kind: 'granted',
      receipt: freshGrant,
    });
    expect(
      finishDeepReviewWithdrawal(controller, epoch, scope, pending, true),
    ).toBe(false);
    expect(readDeepReviewChoice(controller, epoch, scope)).toEqual({
      kind: 'granted',
      receipt: freshGrant,
    });
    unsubscribe();
  });
});
