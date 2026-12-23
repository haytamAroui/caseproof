import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import { ApiClient, type DossierView } from '../../shared/api';
import { LocaleProvider } from '../../shared/i18n';
import { SessionController } from '../../shared/session';
import { DossierLegalCheck } from './DossierLegalCheck';

for (const [locale, message] of [
  ['fr', 'Aucun texte de loi ni argument'],
  ['nl', 'geen wettekst of argument'],
] as const) {
  test(`${locale}: a located article without a source does not become a checked finding`, () => {
    const check: NonNullable<DossierView['legal_check']> = {
      status: 'not_configured',
      corpus_pack_sha256: null,
      rows: [],
      omitted_rows: 0,
      scanned_regions: [],
      skipped_regions: [],
      claim_support: 'not_assessed',
      document_article_routes: {
        basis: 'draft_names_document',
        check: 'compare_with_named_document',
        omitted_locations: 0,
        locations: [
          {
            region: 'word/document.xml',
            article: '12',
            instrument: 'contract',
            start: 41,
            end: 52,
          },
        ],
      },
      unassessed_article_inventory: {
        basis: 'draft_syntax_only',
        source_check: 'not_performed',
        locations: [
          {
            region: 'word/document.xml',
            article: '8.999',
            language: locale,
            start: 5,
            end: 27,
          },
        ],
        omitted_locations: 0,
        scanned_regions: ['word/document.xml'],
        skipped_regions: [],
      },
    };
    const html = renderToStaticMarkup(
      createElement(LocaleProvider, {
        initial: locale,
        children: createElement(DossierLegalCheck, {
          api: new ApiClient(new SessionController()),
          scope: { caseId: 'test', briefId: 'test', snapshot: 'a'.repeat(64) },
          findings: [],
          historical: false,
          check,
        }),
      }),
    );
    expect(html).toContain(message);
    expect(html).toContain('8.999');
    expect(html).toContain(locale === 'fr' ? 'Contrat' : 'Overeenkomst');
    expect(html).toContain(
      locale === 'fr' ? 'ne vérifie aucune pièce' : 'controleert geen stuk',
    );
    expect(html).not.toContain('<button');
    expect(html).not.toContain('<mark>');
  });
}
