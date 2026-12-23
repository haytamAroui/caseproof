import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import { LocaleProvider } from '../../shared/i18n';
import type { ApiClient } from '../../shared/api';
import {
  JudgmentEvidencePanel,
  parseJudgmentSection,
} from './JudgmentEvidencePanel';

const scope = { caseId: 'case', briefId: 'brief', snapshot: '1'.repeat(64) };
const base = { case_id: 'case', brief_id: 'brief', snapshot: scope.snapshot };
const row = {
  source_sha256: 'a'.repeat(64),
  citation_identity: {
    court: 'Demo',
    docket: '1',
    decision_date: '2026-04-04',
  },
  identity: 'matched_selected_copy',
  wording: 'matches_court_wording_only',
  holding: 'lawyer_review_required',
  later_treatment: 'not_assessed',
  raw_citation: 'ECLI:BE:DEMO:2026:ARR.1',
  excerpt: 'marked fictional court text',
  page: 2,
  paragraph: '3',
};
const valid = {
  ...base,
  state: 'reviewed_selection',
  section: 'selected_belgian_judgments_v1',
  holding_relevance_and_later_treatment: 'for_lawyer_review',
  rows: [row],
};
test('rejects stale scopes, private excerpts with no matched copy or a purported holding verdict', () => {
  expect(parseJudgmentSection(valid, scope).rows[0]?.page).toBe(2);
  expect(() =>
    parseJudgmentSection({ ...valid, brief_id: 'other' }, scope),
  ).toThrow();
  for (const patch of [
    { identity: 'withdrawn' },
    { wording: 'not_checked' },
    { holding: 'verified' },
  ]) {
    expect(() =>
      parseJudgmentSection({ ...valid, rows: [{ ...row, ...patch }] }, scope),
    ).toThrow();
  }
  expect(
    parseJudgmentSection({ ...base, state: 'not_configured', rows: [] }, scope)
      .unavailable,
  ).toBe(true);
});
for (const [locale, label, notice] of [
  ['fr', 'Vérifier les copies sélectionnées', 'à apprécier par l’avocat'],
  [
    'nl',
    'Geselecteerde kopieën controleren',
    'ter beoordeling van de advocaat',
  ],
  ['en', 'Check selected copies', 'remain for the lawyer'],
] as const) {
  test(
    locale +
      ' explicitly labels scope and keeps legal significance with the lawyer',
    () => {
      const html = renderToStaticMarkup(
        createElement(LocaleProvider, {
          initial: locale,
          children: createElement(JudgmentEvidencePanel, {
            ...scope,
            api: {} as ApiClient,
          }),
        }),
      );
      expect(html).toContain(label);
      expect(html).toContain(notice);
      expect(html).not.toContain('selected-judgment-review.json');
    },
  );
}
