import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import { LocaleProvider } from '../../shared/i18n';
import { ModelAdviceResult } from './LegalModelAdvisory';

for (const [locale, warning] of [
  ['en', 'Review the applicable conditions'],
  ['fr', 'Vérifiez les conditions applicables'],
  ['nl', 'Controleer de toepasselijke voorwaarden'],
] as const) {
  test(`${locale} keeps unresolved legal conditions visible`, () => {
    const render = (unresolved: boolean) =>
      renderToStaticMarkup(
        <LocaleProvider initial={locale}>
          <ModelAdviceResult
            submitted
            failed={false}
            unresolved={unresolved}
            result={{
              state: 'advisory_only',
              disposition: 'no_issue_suggested',
              draftQuote: 'Article 5.90',
              sourceQuote: 'Source 5.90',
            }}
          />
        </LocaleProvider>,
      );
    expect(render(true)).toContain(warning);
    expect(render(true)).toContain('Source 5.90');
    expect(render(false)).not.toContain(warning);
  });
}
