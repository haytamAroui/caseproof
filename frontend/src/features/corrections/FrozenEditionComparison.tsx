import type { DossierView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';

type Frozen = Pick<
  DossierView,
  'case_id' | 'brief_id' | 'snapshot_hash' | 'legal_check'
>;
export function FrozenEditionComparison({
  previous,
  current,
}: {
  previous: Frozen;
  current: Frozen;
}) {
  const { t } = useLocale();
  if (
    previous.case_id !== current.case_id ||
    previous.snapshot_hash === current.snapshot_hash ||
    ![previous, current].some((r) => r.legal_check?.rows.length)
  )
    return null;
  return (
    <details>
      <summary>{t('lawCompareFrozen')}</summary>
      <p>{t('lawCompareLimit')}</p>
      {[previous, current].map((r, i) => (
        <section key={r.snapshot_hash}>
          <h4>
            {i === 0 ? t('lawPreviousEdition') : t('lawRecheckedEdition')}
          </h4>
          <p>
            {t('lawSnapshotId')}: <code>{r.snapshot_hash}</code>
          </p>
          {r.legal_check?.corpus_pack_sha256 && (
            <p>
              {t('lawPackHash')}:{' '}
              <code>{r.legal_check.corpus_pack_sha256}</code>
            </p>
          )}
          <ul>
            {r.legal_check?.rows.map((row) => (
              <li key={row.reference_id}>
                {row.citation}:{' '}
                {row.edition_source ? (
                  <>
                    {row.edition_source.edition} ·{' '}
                    {row.edition_source.language.toUpperCase()} ·{' '}
                    <code>{row.edition_source.derived_sha256}</code>
                  </>
                ) : (
                  t('lawEditionNotBound')
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </details>
  );
}
