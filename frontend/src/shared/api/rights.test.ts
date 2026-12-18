import { expect, it } from 'vitest';
import { assertRecordRightsCommand, parseSourceRights } from './rights';
const id = '11111111-1111-4111-8111-111111111111';
it('accepts a consistent rights view and refuses a foreign or incoherent one', () => {
  const ready = {
    schema: 'caseproof-workspace-source-rights-v1',
    case_id: id,
    rights_ready: true,
    missing_count: 0,
    recorded_count: 4,
  };
  expect(parseSourceRights(ready, id).rights_ready).toBe(true);
  expect(
    parseSourceRights({ ...ready, rights_ready: false, missing_count: 2 }, id)
      .missing_count,
  ).toBe(2);
  expect(() =>
    parseSourceRights(
      { ...ready, case_id: '22222222-2222-4222-8222-222222222222' },
      id,
    ),
  ).toThrow();
  // Readiness and the missing count cannot disagree.
  expect(() =>
    parseSourceRights({ ...ready, rights_ready: true, missing_count: 1 }, id),
  ).toThrow();
  expect(() =>
    parseSourceRights({ ...ready, recorded_count: 33 }, id),
  ).toThrow();
});
it('requires a non-blank authorization reference in the command', () => {
  const command = {
    request_id: id,
    authorization_reference: 'synthetic run, fictional dossier',
  };
  expect(assertRecordRightsCommand(command).authorization_reference).toBe(
    'synthetic run, fictional dossier',
  );
  expect(() =>
    assertRecordRightsCommand({ ...command, authorization_reference: '   ' }),
  ).toThrow();
  expect(() =>
    assertRecordRightsCommand({
      ...command,
      authorization_reference: 'x'.repeat(257),
    }),
  ).toThrow();
});
