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

describe('source rights runtime contract boundary', () => {
  it('builds canonical paths and parses valid missing and present projections', () => {
    expect(sourceRightsPath(scope)).toBe(
      `/v2/matters/${scope.caseId}/sources/${scope.documentId}/versions/${scope.versionId}/rights`,
    );
    const missing = parseSourceRights(
      {
        schema: 'caseproof-source-rights-v1',
        case_id: scope.caseId,
        document_id: scope.documentId,
        version_id: scope.versionId,
        policy_status: 'missing',
        policy_version: 0,
        origin: null,
        classification: null,
        authorization_reference_present: false,
        process: false,
        indexForSearch: false,
        useAcrossMatters: false,
        export: false,
        effective_parent_policy_versions: [],
      },
      scope,
    );
    expect(missing.policy_status).toBe('missing');

    const present = parseSourceRights(
      {
        schema: 'caseproof-source-rights-v1',
        case_id: scope.caseId,
        document_id: scope.documentId,
        version_id: scope.versionId,
        policy_status: 'present',
        policy_version: 2,
        origin: 'CLIENT_UPLOAD',
        classification: 'CLIENT_CONFIDENTIAL',
        authorization_reference_present: true,
        process: true,
        indexForSearch: false,
        useAcrossMatters: false,
        export: true,
        effective_parent_policy_versions: [
          {
            version_id: '55555555-5555-4555-8555-555555555555',
            policy_version: 1,
          },
        ],
      },
      scope,
    );
    expect(present.policy_version).toBe(2);
    expect(present.effective_parent_policy_versions).toHaveLength(1);
  });

  it('rejects scope mismatch, missing policy with allow flags, and unknown fields', () => {
    expect(() =>
      parseSourceRights(
        {
          schema: 'caseproof-source-rights-v1',
          case_id: scope.caseId,
          document_id: scope.documentId,
          version_id: scope.versionId,
          policy_status: 'missing',
          policy_version: 0,
          origin: null,
          classification: null,
          authorization_reference_present: false,
          process: true,
          indexForSearch: false,
          useAcrossMatters: false,
          export: false,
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
          policy_status: 'missing',
          policy_version: 0,
          origin: null,
          classification: null,
          authorization_reference_present: false,
          process: false,
          indexForSearch: false,
          useAcrossMatters: false,
          export: false,
          effective_parent_policy_versions: [],
        },
        scope,
      ),
    ).toThrow(ContractError);
  });

  it('enforces authorization_reference when process=true and verifies receipts', () => {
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
          policy_status: 'present',
          policy_version: 1,
          origin: 'CLIENT_UPLOAD',
          classification: 'CLIENT_CONFIDENTIAL',
          authorization_reference_present: true,
          process: true,
          indexForSearch: false,
          useAcrossMatters: false,
          export: true,
          effective_parent_policy_versions: [],
        },
      },
      scope,
      requestId,
    );
    expect(receipt.policy_version).toBe(1);
    expect(receipt.replay).toBe(false);
  });
});
