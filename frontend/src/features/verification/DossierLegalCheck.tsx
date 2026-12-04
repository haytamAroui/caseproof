import type { DossierView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { Notice } from '../../shared/ui';

export function DossierLegalCheck({
  check,
}: {
  check: DossierView['legal_check'];
}) {
  const { t, legalStatusLabel } = useLocale();
  if (!check) return null;
  const rows = [...check.rows].sort(
    (a, b) =>
      Number(Boolean(b.semantic_advisory)) -
        Number(Boolean(a.semantic_advisory)) ||
      Number(a.status === 'PASS') - Number(b.status === 'PASS'),
  );
  return (
    <section className="draft-context" aria-labelledby="dossier-legal-heading">
      <h2 id="dossier-legal-heading">{t('legalTitle')}</h2>
      <p>{t('dossierLegalScope')}</p>
      {check.status === 'not_configured' ? (
        <Notice>{t('legalNoCorpus')}</Notice>
      ) : check.status === 'corpus_unavailable' ? (
        <Notice>{t('dossierLegalUnavailable')}</Notice>
      ) : (
        <>
          {check.status === 'partial_scope' && (
            <Notice>{t('dossierLegalPartial')}</Notice>
          )}
          {rows.length === 0 && <p>{t('dossierLegalNoRows')}</p>}
          {rows.map((row) => (
            <details key={row.region + ':' + row.reference_id}>
              <summary>
                {row.citation} · {legalStatusLabel(row.status)}
                {row.semantic_advisory
                  ? ` · ${t('dossierPossibleOverstatement')}`
                  : ''}
              </summary>
              <p>{row.draft_context}</p>
              <p>
                {row.reason === 'draft_version_not_resolved'
                  ? t('dossierLegalVersionUnresolved')
                  : row.reason}
              </p>
              {row.semantic_advisory && (
                <Notice>
                  <strong>{t('dossierPossibleOverstatement')}</strong>
                  <p>{t('dossierOverstatementHelp')}</p>
                  <blockquote>
                    {row.semantic_advisory.source_passage}
                  </blockquote>
                </Notice>
              )}
              {row.article_excerpt && (
                <div>
                  <h3>{t('legalStored')}</h3>
                  <p>{row.article_excerpt}</p>
                  {row.article_excerpt_truncated && (
                    <small>{t('dossierLegalExcerpt')}</small>
                  )}
                  <p>{row.corpus_version}</p>
                  <small>{row.source_uri}</small>
                </div>
              )}
            </details>
          ))}
        </>
      )}
    </section>
  );
}
