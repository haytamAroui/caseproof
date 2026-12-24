import { describe, expect, it } from 'vitest';
import { recoveryDestination } from './recovery';
const matter = '/matters/11111111-1111-4111-8111-111111111111';
const briefId = '22222222-2222-4222-8222-222222222222';
const report = `${matter}/briefs/${briefId}`;
const snap = 'a'.repeat(64);
describe('private session recovery navigation', () => {
  it('retains only read-only matter, intake, export, legal and report bindings', () => {
    expect(recoveryDestination(matter, '?title=private')).toBe(matter);
    expect(recoveryDestination(`${matter}/sources`, '?token=secret')).toBe(
      `${matter}/sources`,
    );
    expect(recoveryDestination(`${matter}/inventory`, '?draft=private')).toBe(
      `${matter}/inventory`,
    );
    expect(
      recoveryDestination(
        `${matter}/exports`,
        `?brief=${briefId}&snapshot=${snap}&token=private`,
      ),
    ).toBe(`${matter}/exports?brief=${briefId}&snapshot=${snap}`);
    expect(
      recoveryDestination(`${report}/legal`, `?snapshot=${snap}&foo=bar`),
    ).toBe(`${report}/legal?snapshot=${snap}`);
    expect(recoveryDestination(`${report}/legal`, '?foo=bar')).toBe(
      `${report}/legal`,
    );
    expect(
      recoveryDestination(
        report,
        `?snapshot=${snap}&token=private&finding=private`,
      ),
    ).toBe(`${report}?snapshot=${snap}`);
  });
  it.each([
    '//outside.test',
    'https://outside.test',
    '/matters/new',
    `${report}/edit`,
    '/reports/open',
    '/matters/not-a-uuid',
    '/matters/not-a-uuid/sources',
  ])('discards unsupported destination %s', (path) => {
    expect(recoveryDestination(path, '?operation=private')).toBeNull();
  });
  it.each(['', '?snapshot=private', `?snapshot=${'a'.repeat(65)}`])(
    'discards invalid report binding %s',
    (search) => {
      expect(recoveryDestination(report, search)).toBeNull();
    },
  );
  it.each([
    '',
    `?brief=${briefId}`,
    `?snapshot=${snap}`,
    `?brief=bad-id&snapshot=${snap}`,
    `?brief=${briefId}&snapshot=bad`,
  ])('discards invalid exports binding %s', (search) => {
    expect(recoveryDestination(`${matter}/exports`, search)).toBeNull();
  });
  it('discards invalid legal snapshot param', () => {
    expect(recoveryDestination(`${report}/legal`, '?snapshot=bad')).toBeNull();
  });
});
