import { useLocale } from '../../shared/i18n';
import { Notice } from '../../shared/ui';

const issueLabels = {
  cited_not_listed: 'reconciliationCitedNotListed',
  label_differs: 'reconciliationLabelDiffers',
  notation_differs: 'reconciliationNotationDiffers',
  binding_ambiguous: 'reconciliationAmbiguous',
  listed_without_confirmed_upload: 'reconciliationUnbound',
  listed_upload_missing: 'reconciliationMissingUpload',
  upload_without_confirmed_label: 'reconciliationUploadUnlabelled',
  upload_not_detected_in_pleading: 'reconciliationNotDetected',
} as const;
type IssueKind = keyof typeof issueLabels;

const record = (value: unknown) =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
const count = (value: unknown): value is number =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0;
const isKind = (value: unknown): value is IssueKind =>
  typeof value === 'string' && Object.hasOwn(issueLabels, value);
const isFamily = (value: unknown): value is 'piece' | 'stuk' =>
  value === 'piece' || value === 'stuk';
const isNumber = (value: unknown): value is string =>
  typeof value === 'string' && /^[0-9]{1,4}(?:bis|ter)?$/.test(value);

function parseReconciliation(input: unknown) {
  const data = record(input);
  if (
    !data ||
    data.schema !== 'caseproof-exhibit-reconciliation-v1' ||
    typeof data.main_body_scanned !== 'boolean' ||
    typeof data.inventory_readable !== 'boolean' ||
    typeof data.bindings_available !== 'boolean' ||
    (data.bindings_available && !data.inventory_readable) ||
    !count(data.detected_labels) ||
    !count(data.uploaded_exhibits) ||
    !count(data.omitted_rows) ||
    !(data.inventory_readable
      ? count(data.detected_inventory_entries)
      : data.detected_inventory_entries === null) ||
    !Array.isArray(data.rows) ||
    data.rows.length > 100 ||
    (!data.inventory_readable &&
      (data.rows.length > 0 || data.omitted_rows > 0))
  )
    return null;
  const groups = record(data.grouped_citations);
  const groupPreviews: { text: string; clipped: boolean }[] = [];
  if (data.grouped_citations !== undefined) {
    if (
      !groups ||
      !count(groups.count) ||
      groups.count === 0 ||
      !Array.isArray(groups.previews) ||
      groups.previews.length !== Math.min(groups.count, 20)
    )
      return null;
    for (const preview of groups.previews as unknown[]) {
      const row = record(preview);
      if (
        !row ||
        typeof row.part !== 'string' ||
        !count(row.start) ||
        typeof row.text !== 'string' ||
        row.text.length === 0 ||
        row.text.length > 240 ||
        typeof row.clipped !== 'boolean'
      )
        return null;
      groupPreviews.push({ text: row.text, clipped: row.clipped });
    }
  }
  const rows: {
    kind: IssueKind;
    identity: string;
    alternate: string;
    version: string;
  }[] = [];
  for (const value of data.rows as unknown[]) {
    const row = record(value);
    if (!row || !isKind(row.kind)) return null;
    const kind = row.kind;
    if (
      (!data.main_body_scanned || groupPreviews.length > 0) &&
      kind === 'upload_not_detected_in_pleading'
    )
      return null;
    const upload =
      kind === 'upload_without_confirmed_label' ||
      kind === 'upload_not_detected_in_pleading';
    const alternate = kind === 'label_differs' || kind === 'notation_differs';
    if (!data.bindings_available && kind !== 'cited_not_listed' && !alternate)
      return null;
    if (upload) {
      if (
        typeof row.source_version_id !== 'string' ||
        !row.source_version_id ||
        row.source_version_id.length > 200
      )
        return null;
      rows.push({
        kind,
        identity: '',
        alternate: '',
        version: row.source_version_id,
      });
    } else {
      if (!isFamily(row.label) || !isNumber(row.number)) return null;
      let other = '';
      if (alternate) {
        if (!isFamily(row.listed_label) || !isNumber(row.listed_number))
          return null;
        other = formatIdentity(row.listed_label, row.listed_number);
      }
      rows.push({
        kind,
        identity: formatIdentity(row.label, row.number),
        alternate: other,
        version: '',
      });
    }
  }
  return {
    rows,
    detected: data.detected_labels,
    listed: count(data.detected_inventory_entries)
      ? data.detected_inventory_entries
      : null,
    uploaded: data.uploaded_exhibits,
    bound: data.bindings_available,
    mainBodyScanned: data.main_body_scanned,
    omitted: data.omitted_rows,
    groupPreviews,
    unshownGroups:
      (count(groups?.count) ? groups.count : 0) - groupPreviews.length,
  };
}

function formatIdentity(label: 'piece' | 'stuk', number: string) {
  return (label === 'stuk' ? 'Stuk ' : 'Pièce ') + number;
}

export function ExhibitReconciliation({
  value,
  sources,
}: {
  value: unknown;
  sources: unknown;
}) {
  const { t } = useLocale();
  if (value === undefined) return null; // Existing frozen reports predate this section.
  const data = parseReconciliation(value);
  if (!data) return <Notice>{t('reconciliationUnavailable')}</Notice>;
  const findName = (version: string) => {
    const matched = (Array.isArray(sources) ? sources : [])
      .map(record)
      .filter((row) => row?.role === 'exhibit' && row.version_id === version);
    const name = matched.length === 1 ? matched[0]?.filename : null;
    return typeof name === 'string' && name.length <= 160 ? name : version;
  };
  return (
    <details>
      <summary>{t('reconciliationTitle')}</summary>
      <p>{t('reconciliationScope')}</p>
      <dl className="dimensions">
        <div className="dimension">
          <dt>{t('reconciliationDetected')}</dt>
          <dd>{data.detected}</dd>
        </div>
        <div className="dimension">
          <dt>{t('reconciliationListed')}</dt>
          <dd>{data.listed ?? t('reconciliationUnavailable')}</dd>
        </div>
        <div className="dimension">
          <dt>{t('reconciliationUploaded')}</dt>
          <dd>{data.uploaded}</dd>
        </div>
      </dl>
      {!data.bound && <Notice>{t('reconciliationNeedsBinding')}</Notice>}
      {!data.mainBodyScanned && <Notice>{t('reconciliationUnscanned')}</Notice>}
      {data.groupPreviews.length > 0 && (
        <>
          <Notice>{t('reconciliationGroupedReview')}</Notice>
          <ul>
            {data.groupPreviews.map((preview, i) => (
              <li key={JSON.stringify([preview.text, i])}>
                {preview.text}
                {preview.clipped && '…'}
              </li>
            ))}
          </ul>
          {data.unshownGroups > 0 && (
            <p>
              {t('reconciliationGroupedOmitted')}: {data.unshownGroups}
            </p>
          )}
        </>
      )}
      {data.omitted > 0 && (
        <Notice>
          {t('reconciliationOmitted')}: {data.omitted}
        </Notice>
      )}
      {data.rows.length > 0 ? (
        <ul>
          {data.rows.map((row, i) => (
            <li key={JSON.stringify([row.kind, row.identity, row.version, i])}>
              <strong>{t(issueLabels[row.kind])}:</strong>{' '}
              {row.version ? findName(row.version) : row.identity}
              {row.alternate && ' / ' + row.alternate}
            </li>
          ))}
        </ul>
      ) : (
        <p>{t('reconciliationNoRows')}</p>
      )}
    </details>
  );
}
