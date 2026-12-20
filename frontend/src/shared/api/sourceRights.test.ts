import { describe, expect, it } from 'vitest';
import { ContractError } from './contracts';
import {
  assertSourceRightsCommand,
  parseSourceRights,
  parseSourceRightsReceipt,
  sourceRightsPath,
} from './sourceRights';

const scope = {
  caseId: '11111111-1111-4111-8111-111111111111',
  documentId: '22222222-2222-4222-8222-222222222222',
  versionId: '33333333-3333-4333-8333-333333333333',
};
const requestId = '44444444-4444-4444-8444-444444444444';
const recordedBy = '55555555-5555-4555-8555-555555555555';
const recordedAt = '2026-12-20T07:40:00+00:00';

const missingProjection = {
  policy_status: 'missing' as const,
  policy_version: 0,
  origin: null,
  classification: null,
  authorization_reference_present: false,
  process: false,
  indexForSearch: false,
  useAcrossMatters: false,
  export: false,
};

const presentProjection = (
  overrides: Partial<{
    policy_version: number;
    authorization_reference_present: boolean;
    process: boolean;
    export: boolean;
    indexForSearch: boolean;
    useAcrossMatters: boolean;
  }> = {},
) => ({
  policy_status: 'present' as const,
  policy_version: overrides.policy_version ?? 1,
  origin: 'CLIENT_UPLOAD' as const,
  classification: 'CLIENT_CONFIDENTIAL' as const,
  authorization_reference_present:
    overrides.authorization_reference_present ?? true,
  process: overrides.process ?? true,
  indexForSearch: overrides.indexForSearch ?? false,
  useAcrossMatters: overrides.useAcrossMatters ?? false,
  export: overrides.export ?? true,
});

describe('source rights runtime contract boundary', () => {
  it('builds canonical paths and parses valid missing, present, and parent-restricted views', () => {
    expect(sourceRightsPath(scope)).toBe(
      `/v2/matters/${scope.caseId}/sources/${scope.documentId}/versions/${scope.versionId}/rights`,
    );
    const missing = parseSourceRights(
      {
        schema: 'caseproof-source-rights-v1',
        case_id: scope.caseId,
        document_id: scope.documentId,
        version_id: scope.versionId,
        recorded: missingProjection,
        effective: missingProjection,
        effective_block_reason: 'self_missing',
        recorded_by_user_id: null,
        recorded_at: null,
        inherited_from_version_id: null,
        effective_parent_policy_versions: [],
      },
      scope,
    );
    expect(missing.recorded.policy_status).toBe('missing');
    expect(missing.effective.policy_status).toBe('missing');

    const restricted = parseSourceRights(
      {
        schema: 'caseproof-source-rights-v1',
        case_id: scope.caseId,
        document_id: scope.documentId,
        version_id: scope.versionId,
        recorded: presentProjection({ policy_version: 2, export: true }),
        effective: presentProjection({ policy_version: 2, export: false }),
        effective_block_reason: null,
        recorded_by_user_id: recordedBy,
        recorded_at: recordedAt,
        inherited_from_version_id: null,
        effective_parent_policy_versions: [
          {
            version_id: '55555555-5555-4555-8555-555555555555',
            policy_version: 1,
          },
        ],
      },
      scope,
    );
    expect(restricted.recorded.export).toBe(true);
    expect(restricted.effective.export).toBe(false);
    expect(restricted.recorded_by_user_id).toBe(recordedBy);
    expect(restricted.effective_parent_policy_versions).toHaveLength(1);

    // Child recorded while parent is missing: effective stays missing, recorded keeps v1.
    const parentMissing = parseSourceRights(
      {
        schema: 'caseproof-source-rights-v1',
        case_id: scope.caseId,
        document_id: scope.documentId,
        version_id: scope.versionId,
        recorded: presentProjection({ policy_version: 1, export: true }),
        effective: missingProjection,
        effective_block_reason: 'parent_missing',
        recorded_by_user_id: recordedBy,
        recorded_at: recordedAt,
        inherited_from_version_id: '55555555-5555-4555-8555-555555555555',
        effective_parent_policy_versions: [],
      },
      scope,
    );
    expect(parentMissing.recorded.policy_version).toBe(1);
    expect(parentMissing.effective.policy_status).toBe('missing');
  });

  it('rejects scope mismatch, missing allow flags, effective widening, and torn versions', () => {
    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: { ...missingProjection, process: true },
          effective: missingProjection,
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);

    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: '99999999-9999-4999-8999-999999999999',
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: missingProjection,
          effective: missingProjection,
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);

    // Effective cannot widen export above recorded.
    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: presentProjection({ export: false }),
          effective: presentProjection({ export: true }),
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);

    // Torn policy_version between recorded and effective is refused.
    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: presentProjection({ policy_version: 1 }),
          effective: presentProjection({ policy_version: 2 }),
          recorded_by_user_id: recordedBy,
          recorded_at: recordedAt,
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);

    // Present recorded projection without who-and-when is refused.
    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: presentProjection({ policy_version: 1 }),
          effective: missingProjection,
          recorded_by_user_id: null,
          recorded_at: null,
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);

    // Missing recorded projection must not carry who-and-when metadata.
    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: missingProjection,
          effective: missingProjection,
          effective_block_reason: 'self_missing',
          recorded_by_user_id: recordedBy,
          recorded_at: recordedAt,
          inherited_from_version_id: null,
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);

    // Impossible calendar date in recorded_at is rejected.
    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: presentProjection({ policy_version: 1 }),
          effective: missingProjection,
          effective_block_reason: 'parent_missing',
          recorded_by_user_id: recordedBy,
          recorded_at: '2026-02-31T00:00:00Z',
          inherited_from_version_id: null,
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);

    // Missing projection with non-null origin is rejected.
    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: { ...missingProjection, origin: 'CLIENT_UPLOAD' },
          effective: missingProjection,
          effective_block_reason: 'self_missing',
          recorded_by_user_id: null,
          recorded_at: null,
          inherited_from_version_id: null,
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);

    // Torn root read (recorded present, effective missing, self_missing) is rejected.
    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: presentProjection({ policy_version: 1 }),
          effective: missingProjection,
          effective_block_reason: 'self_missing',
          recorded_by_user_id: recordedBy,
          recorded_at: recordedAt,
          inherited_from_version_id: null,
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);
  });

  it('enforces authorization_reference when process=true and verifies receipts against recorded version', () => {
    expect(() =>
      assertSourceRightsCommand({
        request_id: requestId,
        expected_version: 0,
        origin: 'CLIENT_UPLOAD',
        classification: 'CLIENT_CONFIDENTIAL',
        authorization_reference: null,
        process: true,
        export: false,
        indexForSearch: false,
        useAcrossMatters: false,
      }),
    ).toThrow(ContractError);

    for (const badRef of [
      'DPA\x7f1',
      'DPA\u00851',
      'DPA\u202e1',
      'DPA\ud8001',
    ]) {
      expect(() =>
        assertSourceRightsCommand({
          request_id: requestId,
          expected_version: 0,
          origin: 'CLIENT_UPLOAD',
          classification: 'CLIENT_CONFIDENTIAL',
          authorization_reference: badRef,
          process: true,
          export: false,
          indexForSearch: false,
          useAcrossMatters: false,
        }),
      ).toThrow(ContractError);
    }

    const command = assertSourceRightsCommand({
      request_id: requestId,
      expected_version: 0,
      origin: 'CLIENT_UPLOAD',
      classification: 'CLIENT_CONFIDENTIAL',
      authorization_reference: 'DPA-2026-BEL-01',
      process: true,
      export: true,
      indexForSearch: false,
      useAcrossMatters: false,
    });
    expect(command.process).toBe(true);

    const receipt = parseSourceRightsReceipt(
      {
        schema: 'caseproof-source-rights-receipt-v1',
        case_id: scope.caseId,
        document_id: scope.documentId,
        version_id: scope.versionId,
        request_id: requestId,
        policy_version: 1,
        replay: false,
        current: {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          recorded: presentProjection({ policy_version: 1 }),
          effective: missingProjection,
          effective_block_reason: 'parent_missing',
          recorded_by_user_id: recordedBy,
          recorded_at: recordedAt,
          inherited_from_version_id: null,
          effective_parent_policy_versions: [],
        },
      },
      scope,
      requestId,
    );
    expect(receipt.policy_version).toBe(1);
    expect(receipt.replay).toBe(false);
    expect(receipt.current.effective.policy_status).toBe('missing');
  });
});
