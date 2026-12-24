import { describe, expect, it, vi } from 'vitest';
import type { ApiClient } from './transport';
import {
  changeDeepReviewConsent,
  type ConsentScope,
  type DeepReviewConsentPolicy,
} from './deepReviewConsent';

describe('consent command ordering', () => {
  it('does not send a new grant while the exact revision DELETE is outstanding, then allows a fresh explicit grant', async () => {
    const scope: ConsentScope = {
      caseId: 'case',
      briefId: 'brief',
      snapshot: 'a'.repeat(64),
    };
    const policy: DeepReviewConsentPolicy = {
      termsVersion: 'caseproof-requesty-eu-v1',
      destination: 'Requesty EU',
    };
    const receipt = {
      schema: 'caseproof-deep-review-consent-v1',
      case_id: scope.caseId,
      brief_id: scope.briefId,
      snapshot_hash: scope.snapshot,
      terms_version: policy.termsVersion,
      destination: policy.destination,
      queue_item_id: null,
    };
    let acknowledge!: (value: unknown) => void;
    const pendingResponse = new Promise<unknown>((resolve) => {
      acknowledge = resolve;
    });
    const post = vi
      .fn()
      .mockResolvedValue({
        ...receipt,
        status: 'granted',
        expires_at: new Date(Date.now() + 300_000).toISOString(),
      });
    const remove = vi.fn().mockReturnValue(pendingResponse);
    const api = { post, delete: remove } as unknown as ApiClient;
    const sig = new AbortController().signal;
    const pending = changeDeepReviewConsent(
      api,
      scope,
      policy,
      null,
      'revoke',
      sig,
    );
    await expect(
      changeDeepReviewConsent(api, scope, policy, null, 'grant', sig),
    ).rejects.toThrow('Withdrawal outcome pending');
    expect(post).not.toHaveBeenCalled();
    acknowledge({ ...receipt, status: 'revoked', expires_at: null });
    await expect(pending).resolves.toMatchObject({ status: 'revoked' });
    await expect(
      changeDeepReviewConsent(api, scope, policy, null, 'grant', sig),
    ).resolves.toMatchObject({ status: 'granted' });
    expect(post).toHaveBeenCalledTimes(1);
  });
});
