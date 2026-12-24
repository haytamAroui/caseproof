import type { DossierView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';

type Row = NonNullable<DossierView['legal_check']>['rows'][number];

export function uniqueMatch(source: string, quote: string | null | undefined) {
  if (!quote) return null;
  const start = source.indexOf(quote);
  if (start < 0 || source.indexOf(quote, start + 1) !== -1) return null;
  return {
    before: source.slice(0, start),
    quote,
    after: source.slice(start + quote.length),
  };
}

// Reopening an old snapshot reads this projection only. Rendering never fetches a
// publisher URL and cannot select another pack or dispatch a semantic opinion.
export function FrozenStatutorySource({
  row,
  pack,
}: {
  row: Row;
  pack?: string | null;
}) {
  const { t } = useLocale();
  const edition = row.edition_source;
  if (!row.article_excerpt && !edition) return null;
  const match =
    row.status === 'PASS' &&
    row.reason === 'quotation_found_verbatim_in_corpus_article'
      ? uniqueMatch(row.article_excerpt ?? '', row.quote)
      : null;
  const sourceTierLabel = edition
    ? edition.source_kind === 'synthetic'
      ? t('lawSynthetic')
      : edition.consolidated
        ? t('lawConsolidated')
        : t('lawCaptureOnly')
    : null;
  return (
    <section className="legal-compare-pane" aria-label={t('legalStored')}>
      <h3>{t('legalStored')}</h3>
      {edition && (
        <p className="legal-inline-provenance small">
          <strong>{edition.act}</strong> · Art. {edition.article} ·{' '}
          <span lang={edition.language}>{edition.language.toUpperCase()}</span>{' '}
          · {edition.edition} · <span>{sourceTierLabel}</span>
        </p>
      )}
      {row.article_excerpt && (
        <blockquote lang={edition?.language}>
          {match ? (
            <>
              {match.before}
              <mark>{match.quote}</mark>
              {match.after}
            </>
          ) : (
            row.article_excerpt
          )}
        </blockquote>
      )}
      {row.article_excerpt_truncated && (
        <small>{t('dossierLegalExcerpt')}</small>
      )}
      {edition ? (
        <details>
          <summary>{t('lawEditionDetails')}</summary>
          <p>{t('lawFrozenHelp')}</p>
          <dl>
            <dt>{t('lawArticleEdition')}</dt>
            <dd>
              {edition.act} · {edition.article} ·{' '}
              <span lang={edition.language}>
                {edition.language.toUpperCase()}
              </span>{' '}
              · {edition.edition}
            </dd>
            <dt>{t('lawCapture')}</dt>
            <dd>{edition.acquired_at}</dd>
            <dt>{t('lawSourceKind')}</dt>
            <dd>{sourceTierLabel}</dd>
            <dt>{t('lawCaptureHash')}</dt>
            <dd>
              <code>{edition.original_sha256}</code>
            </dd>
            <dt>{t('lawTextHash')}</dt>
            <dd>
              <code>{edition.derived_sha256}</code>
            </dd>
            {pack && (
              <>
                <dt>{t('lawPackHash')}</dt>
                <dd>
                  <code>{pack}</code>
                </dd>
              </>
            )}
            {row.source_uri && (
              <>
                <dt>{t('lawRecordedSource')}</dt>
                <dd>{row.source_uri}</dd>
              </>
            )}
          </dl>
        </details>
      ) : (
        <>
          <p>{row.corpus_version}</p>
          <small>{row.source_uri}</small>
        </>
      )}
    </section>
  );
}
