import { describe, expect, it } from 'vitest';
import { parseIsoMicros, parseReports } from './reports';

const CASE = '11111111-1111-4111-8111-111111111111';
const envelope = (reports: unknown[], next_cursor: string | null = null) => ({
  schema: 'caseproof-workspace-reports-v1',
  case_id: CASE,
  reports,
  next_cursor,
});

describe('chronological report catalog parser', () => {
  it('parses ISO timestamps with exact microsecond and offset precision', () => {
    const z = parseIsoMicros('2026-11-01T12:00:00.123456Z');
    const offset = parseIsoMicros('2026-11-01T13:00:00.123456+01:00');
    expect(z).toBe(offset);
    expect(parseIsoMicros('2026-11-01T12:00:00.123457Z') - z).toBe(1n);
    expect(() => parseIsoMicros('2026-02-30T12:00:00Z')).toThrow();
    expect(() => parseIsoMicros('2026-11-01T12:00:00')).toThrow();
  });

  it('accepts newest-first reports with microsecond tie-breaking and 20-row cursor', () => {
    const rows = [
      {
        brief_id: CASE,
        snapshot_hash: 'f'.repeat(64),
        created_at: '2026-11-01T12:00:00.123457Z',
      },
      {
        brief_id: CASE,
        snapshot_hash: 'b'.repeat(64),
        created_at: '2026-11-01T12:00:00.123456Z',
      },
      {
        brief_id: CASE,
        snapshot_hash: 'a'.repeat(64),
        created_at: '2026-11-01T12:00:00.123456Z',
      },
    ];
    expect(parseReports(envelope(rows), CASE, null).reports).toHaveLength(3);

    const twenty = Array.from({ length: 20 }, (_, i) => ({
      brief_id: CASE,
      snapshot_hash: String(i).padStart(64, '0'),
      created_at: `2026-11-01T12:00:${String(59 - i).padStart(2, '0')}.000000Z`,
    }));
    const cursor = `2026-11-01T12:00:40.000000Z_${String(19).padStart(64, '0')}`;
    expect(parseReports(envelope(twenty, cursor), CASE, null).next_cursor).toBe(
      cursor,
    );

    const page2 = [
      {
        brief_id: CASE,
        snapshot_hash: '9'.repeat(64),
        created_at: '2026-11-01T12:00:39.999999Z',
      },
    ];
    expect(parseReports(envelope(page2), CASE, cursor).reports).toHaveLength(1);
  });

  it('fails closed on ascending order, equal/future cursor, duplicate hash, or sub-20 next_cursor', () => {
    const newer = {
      brief_id: CASE,
      snapshot_hash: 'a'.repeat(64),
      created_at: '2026-11-01T12:00:01.000000Z',
    };
    const older = {
      brief_id: CASE,
      snapshot_hash: 'b'.repeat(64),
      created_at: '2026-11-01T12:00:00.000000Z',
    };
    const sameTsHigh = {
      brief_id: CASE,
      snapshot_hash: 'c'.repeat(64),
      created_at: '2026-11-01T12:00:00.000000Z',
    };
    expect(() => parseReports(envelope([older, newer]), CASE, null)).toThrow();
    expect(() =>
      parseReports(envelope([older, sameTsHigh]), CASE, null),
    ).toThrow();
    expect(() => parseReports(envelope([newer, newer]), CASE, null)).toThrow();
    expect(() =>
      parseReports(
        envelope([newer], `2026-11-01T12:00:01.000000Z_${'a'.repeat(64)}`),
        CASE,
        null,
      ),
    ).toThrow();
    expect(() =>
      parseReports(
        envelope([newer]),
        CASE,
        `2026-11-01T12:00:01.000000Z_${'a'.repeat(64)}`,
      ),
    ).toThrow();
    expect(() =>
      parseReports(
        envelope([newer]),
        CASE,
        `2026-11-01T12:00:00.000000Z_${'b'.repeat(64)}`,
      ),
    ).toThrow();
    expect(() =>
      parseReports(envelope([newer]), CASE, 'a'.repeat(64)),
    ).toThrow();
  });
});
