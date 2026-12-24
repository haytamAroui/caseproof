import { describe, expect, it } from 'vitest';
import type { FindingView } from '../../shared/api';
import { buildQueueProjection, sortFindingsCanonical } from './queueProjection';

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

describe('queueProjection (UX-02)', () => {
  it('reproduces and fixes the 50 correspondance + 1 ecart page-jump mismatch', () => {
    const fiftyClean = Array.from({ length: 50 }, (_, i) =>
      makeFinding(`clean-${i + 1}`, `Pièce ${i + 1}, p. 1`),
    );
    const mismatch = makeFinding('mismatch-1', 'Pièce 51, p. 2', {
      fidelity: 'quote_not_found',
    });
    const findings = [...fiftyClean, mismatch];

    const proj = buildQueueProjection(findings, {
      filter: 'all',
      search: '',
      rawPage: 0,
      pageSize: 50,
    });
    const target = proj.resolveTarget('mismatch-1');
    expect(target).not.toBeNull();
    expect(target?.page).toBe(0);
    expect(target?.index).toBe(0);
    expect(proj.visible.some((f) => f.reference_id === 'mismatch-1')).toBe(
      true,
    );

    const jumped = buildQueueProjection(findings, {
      filter: target?.resetFilters ? 'all' : 'all',
      search: '',
      rawPage: target!.page,
      pageSize: 50,
    });
    expect(jumped.page).toBe(target!.page);
    expect(jumped.visible.some((f) => f.reference_id === 'mismatch-1')).toBe(
      true,
    );
  });

  it('keeps canonical order, pagination boundaries and target lookup aligned across 120 mixed FR/NL findings', () => {
    const findings: FindingView[] = [];
    for (let i = 0; i < 120; i++) {
      const bucket = i % 4;
      const prefix = i % 2 === 0 ? 'Pièce' : 'Stuk';
      if (bucket === 0) {
        findings.push(makeFinding(`ref-${i}`, `${prefix} ${i + 1}, p. 1`));
      } else if (bucket === 1) {
        findings.push(
          makeFinding(`ref-${i}`, `${prefix} ${i + 1}, p. 2`, {
            fidelity: 'translation_review_required',
          }),
        );
      } else if (bucket === 2) {
        findings.push(
          makeFinding(`ref-${i}`, `${prefix} ${i + 1}, p. 3`, {
            page_mapping: 'unmapped',
          }),
        );
      } else {
        findings.push(
          makeFinding(`ref-${i}`, `${prefix} ${i + 1}, p. 4`, {
            fidelity: 'quote_not_found',
          }),
        );
      }
    }

    const canonical = sortFindingsCanonical(findings);
    expect(canonical).toHaveLength(120);
    // 30 ecart -> 30 impossible -> 30 appreciation -> 30 correspondance
    expect(canonical[0]?.fidelity).toBe('quote_not_found');
    expect(canonical[29]?.fidelity).toBe('quote_not_found');
    expect(canonical[30]?.page_mapping).toBe('unmapped');
    expect(canonical[60]?.fidelity).toBe('translation_review_required');
    expect(canonical[90]?.fidelity).toBe('exact_match');

    for (const boundaryIndex of [0, 49, 50, 99, 100, 119]) {
      const targetId = canonical[boundaryIndex]!.reference_id;
      const base = buildQueueProjection(findings, {
        filter: 'attention',
        search: 'nonexistent',
        rawPage: 0,
        pageSize: 50,
      });
      const resolved = base.resolveTarget(targetId);
      expect(resolved).not.toBeNull();
      expect(resolved?.resetFilters).toBe(true);
      expect(resolved?.page).toBe(Math.floor(boundaryIndex / 50));

      const afterJump = buildQueueProjection(findings, {
        filter: 'all',
        search: '',
        rawPage: resolved!.page,
        pageSize: 50,
      });
      expect(afterJump.visible.some((f) => f.reference_id === targetId)).toBe(
        true,
      );
    }
  });
});
