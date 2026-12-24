import { describe, expect, it } from 'vitest';
import type { FindingView } from '../../shared/api';
import { buildExhibitGroups } from './ExhibitSelector';

function makeFinding(
  reference_id: string,
  literal: string,
  overrides: Partial<FindingView> = {},
): FindingView {
  return {
    reference_id,
    literal,
    identity: 'resolved',
    page_mapping: 'mapped',
    fidelity: 'exact_match',
    support: 'not_assessed',
    ...overrides,
  };
}

describe('buildExhibitGroups (UX-03)', () => {
  it('excludes legal findings and deduplicates multiple quotes from the same exhibit', () => {
    const findings: FindingView[] = [
      makeFinding('ref-1', 'Pièce 1, p. 2', { version_id: 'ver-a' }),
      makeFinding('ref-2', 'Pièce 1, p. 5', { version_id: 'ver-a' }),
      makeFinding('ref-3', 'Stuk 2, p. 1', { version_id: 'ver-b' }),
      makeFinding('law-1', 'Art. 8.4 BW', { finding_kind: 'legal' }),
    ];

    const groups = buildExhibitGroups(findings);
    expect(groups).toHaveLength(2);
    expect(groups[0]).toEqual({
      key: 'src:ver-a',
      label: 'Pièce 1',
      count: 2,
      firstReferenceId: 'ref-1',
      referenceIds: ['ref-1', 'ref-2'],
    });
    expect(groups[1]).toEqual({
      key: 'src:ver-b',
      label: 'Stuk 2',
      count: 1,
      firstReferenceId: 'ref-3',
      referenceIds: ['ref-3'],
    });
  });

  it('retains all 12 unique exhibits without truncating at 8', () => {
    const findings = Array.from({ length: 12 }, (_, i) =>
      makeFinding(`ref-${i + 1}`, `Pièce ${i + 1}, p. 1`),
    );
    const groups = buildExhibitGroups(findings);
    expect(groups).toHaveLength(12);
    expect(groups[9]?.label).toBe('Pièce 10');
    expect(groups[11]?.firstReferenceId).toBe('ref-12');
  });

  it('groups findings by normalized exhibit prefix when version_id is absent', () => {
    const findings: FindingView[] = [
      makeFinding('ref-1', 'Pièce 4, p. 1'),
      makeFinding('ref-2', 'pièce 4, p. 3'),
      makeFinding('ref-3', 'Bijlage 7, p. 2'),
    ];
    const groups = buildExhibitGroups(findings);
    expect(groups).toHaveLength(2);
    expect(groups[0]?.count).toBe(2);
    expect(groups[0]?.referenceIds).toEqual(['ref-1', 'ref-2']);
    expect(groups[1]?.label).toBe('Bijlage 7');
  });

  it('picks the highest-priority triage finding as firstReferenceId within a multi-finding exhibit', () => {
    const findings: FindingView[] = [
      makeFinding('ref-clean', 'Pièce 3, p. 1', {
        version_id: 'ver-3',
        fidelity: 'exact_match',
      }),
      makeFinding('ref-ecart', 'Pièce 3, p. 9', {
        version_id: 'ver-3',
        fidelity: 'quote_not_found',
      }),
    ];
    const groups = buildExhibitGroups(findings);
    expect(groups).toHaveLength(1);
    expect(groups[0]?.firstReferenceId).toBe('ref-ecart');
    expect(groups[0]?.referenceIds).toEqual(['ref-ecart', 'ref-clean']);
  });
});

describe('canonical report source identity', () => {
  it('distinguishes preserved PDFs even when one exhibit label spans two originals', () => {
    const groups = buildExhibitGroups([
      makeFinding('a1', 'Pièce 8, p. 1', {
        version_id: 'a',
        source_sha256: 'a'.repeat(64),
      }),
      makeFinding('a2', 'Stuk 8, p. 2', {
        version_id: 'a',
        source_sha256: 'a'.repeat(64),
      }),
      makeFinding('b1', 'Pièce 8, p. 1', {
        version_id: 'b',
        source_sha256: 'b'.repeat(64),
      }),
      makeFinding('u1', 'Pièce 8, p. 3', {
        identity: 'ambiguous',
        version_id: null,
      }),
      makeFinding('u2', 'Pièce 8, p. 4', { identity: 'not_assessed' }),
    ]);
    expect(groups.find((g) => g.key === 'src:a')?.referenceIds).toEqual([
      'a1',
      'a2',
    ]);
    expect(groups.find((g) => g.key === 'src:b')?.referenceIds).toEqual(['b1']);
    expect(groups.find((g) => g.key === 'lbl:pièce 8')?.referenceIds).toEqual([
      'u1',
      'u2',
    ]);
  });
});
