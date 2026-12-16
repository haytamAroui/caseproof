import { useLocale } from '../i18n';

export function WordParagraphScope({ value }: { value: unknown }) {
  const { t } = useLocale();
  const scan =
    value !== null && typeof value === 'object'
      ? (value as Record<string, unknown>)
      : null;
  const count = scan?.paragraphs_encountered;
  const valid =
    typeof count === 'number' &&
    Number.isInteger(count) &&
    count >= 0 &&
    count <= 10_000_000 &&
    typeof scan?.partial === 'boolean';

  return (
    <div>
      <p>
        {valid
          ? `${t('wordParagraphScanCount')}: ${count}`
          : t('wordParagraphScanUnavailable')}
      </p>
      {valid && scan?.partial === true && (
        <p>{t('wordParagraphScanPartial')}</p>
      )}
      <p>{t('wordParagraphScanLimit')}</p>
    </div>
  );
}
