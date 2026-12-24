import type { ApiClient } from './transport';
import type { DossierView } from './contracts';

const termsVersion = 'caseproof-requesty-eu-v1';
export const MAX_CONSENT_MILLISECONDS = 300_000;
// A withdrawal already in transit must finish (or return uncertain) before
// any new grant for that exact revision. This is ordering, not authorization.
const pendingRevocations = new WeakMap<ApiClient, Set<string>>();
const queueId = /^lclaim-[a-f0-9]{32}$/;
const sha256 = /^[a-f0-9]{64}$/;
export type DeepReviewConsentBrief = { caseId: string; briefId: string };
export type ConsentScope = DeepReviewConsentBrief & { snapshot: string };
export type DeepReviewConsentPolicy = {
  destination: string;
  termsVersion: typeof termsVersion;
};

/** A validated receipt is UI state only; the server must check authorization on every call. */
export type DeepReviewConsentReceipt = {
  scope: ConsentScope;
  destination: string;
  termsVersion: typeof termsVersion;
  queueItemId: string | null;
  expiresAt: number | null;
  status: 'granted' | 'revoked';
};

const record = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
function dossierPath({ caseId, briefId }: DeepReviewConsentBrief) {
  return `/v2/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(briefId)}/dossier`;
}

export async function readDeepReviewConsentPolicy(
  api: ApiClient,
  scope: DeepReviewConsentBrief,
  signal: AbortSignal,
): Promise<DeepReviewConsentPolicy | null> {
  const obj = record(
    await api.get(`${dossierPath(scope)}/deep-review/consent-policy`, signal),
  );
  if (
    !obj ||
    obj.schema !== 'caseproof-deep-review-consent-policy-v1' ||
    obj.case_id !== scope.caseId ||
    obj.brief_id !== scope.briefId ||
    obj.terms_version !== termsVersion ||
    typeof obj.destination !== 'string' ||
    obj.destination.trim() !== obj.destination ||
    !obj.destination ||
    obj.destination.length > 128 ||
    Array.from(obj.destination).some(
      (c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127,
    )
  )
    return null;
  return { destination: obj.destination, termsVersion };
}

export function checkedDraftMatches(
  report: DossierView,
  versionId: string,
  digest: string,
) {
  if (!sha256.test(digest) || !Array.isArray(report.sources)) return false;
  const drafts = report.sources
    .map(record)
    .filter((row) => row?.role === 'draft');
  return (
    drafts.length === 1 &&
    drafts[0]?.version_id === versionId &&
    drafts[0]?.sha256 === digest
  );
}

export async function changeDeepReviewConsent(
  api: ApiClient,
  scope: ConsentScope,
  policy: DeepReviewConsentPolicy,
  queueItemId: string | null,
  action: 'grant' | 'revoke',
  signal: AbortSignal,
): Promise<DeepReviewConsentReceipt> {
  if (
    !sha256.test(scope.snapshot) ||
    (queueItemId !== null && !queueId.test(queueItemId))
  )
    throw Error('Invalid review scope');
  let pending = pendingRevocations.get(api);
  if (!pending) {
    pending = new Set();
    pendingRevocations.set(api, pending);
  }
  const revision = JSON.stringify([
    scope.caseId,
    scope.briefId,
    scope.snapshot,
  ]);
  if (pending.has(revision)) throw Error('Withdrawal outcome pending');
  if (action === 'revoke') pending.add(revision);
  try {
    const path = `${dossierPath(scope)}/snapshots/${scope.snapshot}/deep-review/consent`;
    const body = {
      terms_version: policy.termsVersion,
      destination: policy.destination,
      queue_item_id: queueItemId,
    };
    const obj = record(
      await (action === 'grant'
        ? api.post(path, body, signal, { snapshot: scope.snapshot })
        : api.delete(path, body, signal, { snapshot: scope.snapshot })),
    );
    if (
      !obj ||
      obj.schema !== 'caseproof-deep-review-consent-v1' ||
      obj.case_id !== scope.caseId ||
      obj.brief_id !== scope.briefId ||
      obj.snapshot_hash !== scope.snapshot ||
      obj.terms_version !== policy.termsVersion ||
      obj.destination !== policy.destination ||
      obj.queue_item_id !== queueItemId ||
      obj.status !== (action === 'grant' ? 'granted' : 'revoked') ||
      (action === 'grant' &&
        (typeof obj.expires_at !== 'string' ||
          !Number.isFinite(Date.parse(obj.expires_at)) ||
          Date.parse(obj.expires_at) <= Date.now())) ||
      (action === 'revoke' && obj.expires_at != null)
    )
      throw Error('Invalid consent receipt');
    return {
      scope: { ...scope },
      destination: policy.destination,
      termsVersion: policy.termsVersion,
      queueItemId,
      // Use the server deadline, never extend the lifetime locally. Bound our
      // display deadline as protection against a clock skew or anomalous receipt.
      expiresAt:
        action === 'grant'
          ? Math.min(
              Date.parse(obj.expires_at as string),
              Date.now() + MAX_CONSENT_MILLISECONDS,
            )
          : null,
      status: action === 'grant' ? 'granted' : 'revoked',
    };
  } finally {
    if (action === 'revoke') pending.delete(revision);
  }
}
