import { useIntakeCopy } from './intakeCopy';
import { useId, useState } from 'react';
import type { PageConfirmation } from '../../shared/api';
import {
  Button,
  Notice,
  useDirtyGuard,
  useRegisterDirty,
} from '../../shared/ui';

const PAGE_LABEL_RE =
  /^(?:[0-9]{1,6}|m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})|M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))$/;

/**
 * Fully controlled printed/bundle page-mapping editor (replaces DOM querySelector
 * scraping in InventoryScreen, M2.3 / UX-06).
 */
export function PageMappingsEditor({
  pages,
  max,
  boundSources,
  onChange,
}: {
  pages: PageConfirmation[];
  max: number;
  boundSources: { version_id: string; filename: string; max: number }[];
  onChange: (next: PageConfirmation[]) => void;
}) {
  const copy = useIntakeCopy();
  const isMulti = boundSources.length >= 2;
  const guard = useDirtyGuard();
  const [selectedSource, setSelectedSource] = useState(
    () => boundSources[0]?.version_id ?? '',
  );
  const [space, setSpace] = useState<'printed' | 'bundle'>('printed');
  const [label, setLabel] = useState('');
  const [pdfPage, setPdfPage] = useState('');
  const [rationale, setRationale] = useState('');
  const [error, setError] = useState('');
  const errorId = useId();
  const hasDraftMapping = Boolean(label || pdfPage || rationale);
  useRegisterDirty(`page-mapping:${errorId}`, hasDraftMapping);

  const activeSourceId = isMulti
    ? boundSources.some((s) => s.version_id === selectedSource)
      ? selectedSource
      : (boundSources[0]?.version_id ?? '')
    : null;
  const maxForTarget = isMulti
    ? (boundSources.find((s) => s.version_id === activeSourceId)?.max ?? 0)
    : max;

  function clearDraft() {
    setLabel('');
    setPdfPage('');
    setRationale('');
    setError('');
  }

  function addMapping() {
    const trimmedLabel = label.trim();
    const numericPdf = Number(pdfPage);
    const trimmedRationale = rationale.trim();
    if (
      !PAGE_LABEL_RE.test(trimmedLabel) ||
      !trimmedLabel ||
      !Number.isInteger(numericPdf) ||
      numericPdf < 1 ||
      numericPdf > maxForTarget ||
      trimmedRationale.length < 3 ||
      pages.some(
        (p) =>
          p.space === space &&
          p.label === trimmedLabel &&
          (p.source_version_id ?? null) === activeSourceId,
      )
    ) {
      setError(
        copy(
          'Use a unique literal numeric or canonical Roman label, an existing PDF page and a rationale of at least three characters.',
        ),
      );
      return;
    }
    onChange([
      ...pages,
      {
        label: trimmedLabel,
        pdf_page: numericPdf,
        rationale: trimmedRationale,
        space,
        ...(activeSourceId ? { source_version_id: activeSourceId } : {}),
      },
    ]);
    clearDraft();
  }

  return (
    <section className="inventory-mappings">
      <h3>
        {copy('Printed / bundle page mappings')} ({pages.length})
      </h3>
      <p className="small">
        {copy(
          'Physical PDF pages are separate. Add only mappings you inspected; no offset is inferred.',
        )}
      </p>
      {pages.length > 0 && (
        <ul>
          {pages.map((p, i) => (
            <li key={`${p.space}:${p.label}:${p.source_version_id ?? ''}:${i}`}>
              {copy(p.space)} {p.label} →{' '}
              {p.source_version_id
                ? `${boundSources.find((s) => s.version_id === p.source_version_id)?.filename ?? p.source_version_id} `
                : ''}
              PDF {p.pdf_page}: {p.rationale}{' '}
              <Button
                className="button-secondary button-compact"
                onClick={() => onChange(pages.filter((_, n) => n !== i))}
              >
                {copy('Remove mapping')} {i + 1}
              </Button>
            </li>
          ))}
        </ul>
      )}
      <div className="mapping-fields">
        {isMulti && (
          <label>
            {copy('Exhibit PDF part')}
            <select
              name="mapping-source"
              value={activeSourceId ?? ''}
              onChange={(e) => {
                const next = e.target.value;
                guard.requestTransition(
                  () => {
                    clearDraft();
                    setSelectedSource(next);
                  },
                  { scope: 'finding', restoreFocus: e.currentTarget },
                );
              }}
            >
              {boundSources.map((src) => (
                <option key={src.version_id} value={src.version_id}>
                  {src.filename}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          {copy('Page space')}
          <select
            name="space"
            value={space}
            onChange={(e) =>
              setSpace(e.target.value === 'bundle' ? 'bundle' : 'printed')
            }
          >
            <option value="printed">{copy('Printed')}</option>
            <option value="bundle">{copy('Bundle')}</option>
          </select>
        </label>
        <label>
          {copy('Page label')}
          <input
            name="page-label"
            maxLength={12}
            placeholder={copy('4 or iv')}
            value={label}
            aria-invalid={error !== ''}
            aria-describedby={error ? errorId : undefined}
            onChange={(e) => {
              setLabel(e.target.value);
              if (error) setError('');
            }}
          />
        </label>
        <label>
          {copy('Physical PDF page')}
          <input
            name="pdf-page"
            type="number"
            min={1}
            max={maxForTarget || max}
            value={pdfPage}
            aria-invalid={error !== ''}
            aria-describedby={error ? errorId : undefined}
            onChange={(e) => {
              setPdfPage(e.target.value);
              if (error) setError('');
            }}
          />
        </label>
        <label>
          {copy('Mapping rationale')}
          <input
            name="mapping-rationale"
            maxLength={500}
            value={rationale}
            aria-invalid={error !== ''}
            aria-describedby={error ? errorId : undefined}
            onChange={(e) => {
              setRationale(e.target.value);
              if (error) setError('');
            }}
          />
        </label>
        <Button
          className="button-secondary button-compact"
          disabled={!maxForTarget || pages.length >= 512}
          onClick={addMapping}
        >
          {copy('Add inspected mapping')}
        </Button>
        {hasDraftMapping && (
          <Button
            className="button-secondary button-compact"
            onClick={clearDraft}
          >
            {copy('Discard unfinished mapping')}
          </Button>
        )}
      </div>
      {error && (
        <div id={errorId}>
          <Notice error>{error}</Notice>
        </div>
      )}
    </section>
  );
}
