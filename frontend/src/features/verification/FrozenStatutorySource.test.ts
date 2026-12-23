import { parseDossier } from '../../shared/api/contracts';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { FrozenStatutorySource, uniqueMatch } from './FrozenStatutorySource';

const row = {
  region: 'word/document.xml',
  start: 0,
  end: 9,
  reference_id: 'law-' + 'e'.repeat(64),
  citation: 'Article 8.8',
  draft_context: '',
  quote: 'one quote',
  status: 'PASS' as const,
  reason: 'quotation_found_verbatim_in_corpus_article',
  article: '8.8',
  corpus_version: 'demo',
  source_uri: 'https://example.invalid/law',
  source_sha256: 'b'.repeat(64),
  article_excerpt: 'Here: one quote.',
  article_excerpt_truncated: false,
  edition_source: {
    act: 'demo',
    article: '8.8',
    language: 'fr',
    edition: 'demo',
    acquired_at: '2026-01-01T00:00:00Z',
    source_kind: 'synthetic',
    consolidated: true,
    original_sha256: 'a'.repeat(64),
    derived_sha256: 'b'.repeat(64),
  },
};

describe('inspection of the frozen source', () => {
  it('labels fixtures and never treats the recorded URI as a retrieval action', () => {
    const html = renderToStaticMarkup(
      createElement(FrozenStatutorySource, { row, pack: 'c'.repeat(64) }),
    );
    expect(html).toContain('Synthetic test source');
    expect(html).toContain('<mark>one quote</mark>');
    expect(html).toContain('a'.repeat(64));
    expect(html).toContain('b'.repeat(64));
    expect(html).not.toContain('href');
    expect(html).not.toContain('src=');
  });
  it('does not highlight repeated or unconfirmed quotations', () => {
    expect(uniqueMatch('two two', 'two')).toBeNull();
    expect(uniqueMatch('aaa', 'aa')).toBeNull();
    const html = renderToStaticMarkup(
      createElement(FrozenStatutorySource, {
        row: { ...row, status: 'UNDETERMINED' },
      }),
    );
    expect(html).not.toContain('<mark>');
  });
});

it('refuses mismatched edition and source digests in a stored report', () => {
  const snapshot = {
    schema: 'caseproof-dossier-v1',
    case_id: 'fixture',
    brief_id: 'word',
    snapshot_hash: 'a'.repeat(64),
    findings: [],
    coverage: {},
    legal_check: {
      status: 'checked_scope',
      edition_evidence_schema: 1,
      corpus_pack_sha256: 'b'.repeat(64),
      rows: [row],
      omitted_rows: 0,
      scanned_regions: [],
      skipped_regions: [],
      claim_support: 'not_assessed',
    },
  };
  expect(parseDossier(snapshot).legal_check?.rows).toHaveLength(1);
  expect(() =>
    parseDossier({
      ...snapshot,
      legal_check: {
        ...snapshot.legal_check,
        rows: [{ ...row, source_sha256: 'a'.repeat(64) }],
      },
    }),
  ).toThrow();
  expect(() =>
    parseDossier({
      ...snapshot,
      legal_check: {
        ...snapshot.legal_check,
        rows: [{ ...row, edition_source: null }],
      },
    }),
  ).toThrow();
});
