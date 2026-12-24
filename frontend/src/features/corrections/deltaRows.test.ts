import { describe, expect, it } from 'vitest';
import type { FindingView } from '../../shared/api';
import { buildRecheckRows, type DriftRow } from './deltaRows';

const old: FindingView = {
  reference_id: 'r1',
  literal: 'Pièce 1 p. 2',
  identity: 'resolved',
  page_mapping: 'mapped',
  fidelity: 'exact_match',
  support: 'not_assessed',
  version_id: 'source-v1',
  source_sha256: '1'.repeat(64),
  pdf_page: 2,
  printed_page: 2,
  bundle_page: 12,
  region: 'word.p1',
  offsets: { start: 0, end: 12 },
};
const pair: DriftRow = {
  previous_reference_id: 'r1',
  current_reference_id: 'r1',
  status: 'unchanged',
  reasons: [],
  review_transfer: 'never',
};

describe('recheck uses conservative server correspondence', () => {
  it.each([
    { version_id: 'source-v2' },
    { source_sha256: '2'.repeat(64) },
    { printed_page: 3 },
    { bundle_page: 25 },
    { page_spaces: { printed: '3a' } },
    { legal_corpus_version: 'new-edition' },
    { legal_corpus_text_sha256: '3'.repeat(64) },
  ])('cannot hide changed evidence: %j', (change) => {
    expect(
      buildRecheckRows([old], [{ ...old, ...change }], [pair])[0]?.status,
    ).toBe('changed');
  });

  it('reused ID and different literal is uncertain, not resolved', () => {
    const rows = buildRecheckRows(
      [{ ...old, fidelity: 'quote_not_found' }],
      [{ ...old, literal: 'Pièce 24' }],
      [pair],
    );
    expect(rows[0]?.status).toBe('uncertain');
  });

  it('does not convert cleared human support into objective resolution', () => {
    expect(
      buildRecheckRows([{ ...old, support: 'contradicted' }], [old], [pair])[0]
        ?.status,
    ).toBe('changed');
  });

  it('follows server pairing across different IDs and never guesses moved/ambiguous references', () => {
    const current = { ...old, reference_id: 'r9' };
    expect(
      buildRecheckRows(
        [old],
        [current],
        [{ ...pair, current_reference_id: 'r9' }],
      )[0]?.curr,
    ).toBe(current);
    const rows = buildRecheckRows(
      [old],
      [current],
      [
        { ...pair, current_reference_id: null, status: 'removed' },
        {
          ...pair,
          previous_reference_id: null,
          current_reference_id: 'r9',
          status: 'uncertain',
        },
      ],
    );
    expect(rows.map((r) => r.status)).toEqual(['removed', 'uncertain']);
  });

  it('unavailable/incomplete/duplicate rows never imply a pair', () => {
    for (const drift of [null, [], [pair, pair]]) {
      const rows = buildRecheckRows([old], [old], drift);
      expect(rows.map((r) => r.status)).toEqual(['uncertain', 'uncertain']);
      expect(rows.every((r) => !r.prev || !r.curr)).toBe(true);
    }
  });
});
