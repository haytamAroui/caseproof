import { useIntakeCopy } from './intakeCopy';
import type { IdentityConfirmation, IntakeView } from '../../shared/api';
import capacity from '../../shared/api/capacity-policy.json';
import { Button, Notice } from '../../shared/ui';
import { PageMappingsEditor } from './PageMappingsEditor';

type BindingPart = NonNullable<IdentityConfirmation['source_bindings']>[number];
type IntakeSource = IntakeView['sources'][number];
type MatchingCandidate = NonNullable<
  NonNullable<IntakeView['matching']>['candidates']
>[number];

export function InventoryRowEditor({
  entry,
  index,
  siblingCount,
  exhibits,
  suggestion,
  saved,
  exhibitName,
  onUpdate,
  onAddAlternative,
  onRemoveAlternative,
  canAddAlternative,
}: {
  entry: IdentityConfirmation;
  index: number;
  siblingCount: number;
  exhibits: IntakeSource[];
  suggestion: MatchingCandidate | undefined;
  saved: boolean;
  exhibitName: (versionId: string) => string;
  onUpdate: (index: number, next: IdentityConfirmation) => void;
  onAddAlternative: (entry: IdentityConfirmation) => void;
  onRemoveAlternative: (index: number) => void;
  canAddAlternative: boolean;
}) {
  const copy = useIntakeCopy();
  const bindings = entry.source_bindings ?? [];
  const isMultiPdf = bindings.length >= 2;
  const hasSuggestion =
    suggestion &&
    suggestion.match_kind !== 'unmatched' &&
    (suggestion.suggested_bindings?.length ?? 0) > 0;
  const boundSources = isMultiPdf
    ? bindings.map((b) => ({
        version_id: b.source_version_id,
        filename: exhibitName(b.source_version_id),
        max:
          exhibits.find((s) => s.version_id === b.source_version_id)
            ?.page_count ?? 0,
      }))
    : [];
  const activeSingleSource =
    !isMultiPdf &&
    (bindings[0]?.source_version_id ?? entry.source_version_id ?? '');
  const activeSingleMax = activeSingleSource
    ? (exhibits.find((s) => s.version_id === activeSingleSource)?.page_count ??
      0)
    : 0;

  return (
    <fieldset
      className="inventory-editor-card"
      data-exhibit-key={`${entry.label}:${entry.number}`}
    >
      <legend>
        {entry.label} {entry.number}
        {siblingCount > 1 ? ` (${copy('candidate binding')})` : ''}
      </legend>
      {hasSuggestion && suggestion && (
        <div className="intake-suggestion">
          <Notice>
            {copy('Suggested match (unconfirmed):')}{' '}
            {suggestion.suggested_bindings
              ?.map((b) => exhibitName(b.source_version_id))
              .join(' + ')}{' '}
            — {suggestion.basis} ({suggestion.confidence})
          </Notice>
          <details className="small">
            <summary>{copy('Suggestion details')}</summary>
            {suggestion.basis}
          </details>
          <Button
            className="button-secondary button-compact"
            onClick={() => {
              const suggested = suggestion.suggested_bindings ?? [];
              if (suggested.length === 1) {
                onUpdate(index, {
                  ...entry,
                  source_version_id: suggested[0]!.source_version_id,
                  source_bindings: [],
                  pages: [],
                });
              } else if (suggested.length >= 2) {
                onUpdate(index, {
                  ...entry,
                  source_version_id: null,
                  source_bindings: suggested.map((b, idx) => ({
                    source_version_id: b.source_version_id,
                    part_order: b.part_order ?? idx + 1,
                    pdf_page_start: b.pdf_page_start ?? null,
                    pdf_page_end: b.pdf_page_end ?? null,
                  })),
                  pages: [],
                });
              }
            }}
          >
            {copy('Apply suggested binding')}
          </Button>
        </div>
      )}
      {!isMultiPdf ? (
        <>
          <label>
            {copy('Preserved exhibit')}
            <select
              aria-label={copy('Preserved exhibit')}
              value={
                (bindings[0]?.source_version_id ?? entry.source_version_id) ||
                ''
              }
              onChange={(e) => {
                const nextId = e.target.value || null;
                onUpdate(index, {
                  ...entry,
                  source_version_id: nextId,
                  source_bindings: [],
                  pages: [],
                });
              }}
            >
              <option value="">
                {copy('No source supplied (missing or unavailable)')}
              </option>
              {exhibits.map((s) => (
                <option key={s.version_id} value={s.version_id}>
                  {s.filename}
                </option>
              ))}
            </select>
          </label>
          {activeSingleSource && (
            <div className="intake-binding-part">
              <label>
                {copy('Start PDF page (optional)')}
                <input
                  type="number"
                  min={1}
                  max={activeSingleMax || capacity.max_pdf_pages_per_source}
                  value={bindings[0]?.pdf_page_start ?? ''}
                  onChange={(e) => {
                    const startVal = e.target.value
                      ? Number(e.target.value)
                      : null;
                    const endVal = bindings[0]?.pdf_page_end ?? null;
                    onUpdate(index, {
                      ...entry,
                      source_version_id: activeSingleSource,
                      source_bindings:
                        startVal === null && endVal === null
                          ? []
                          : [
                              {
                                source_version_id: activeSingleSource,
                                part_order: 1,
                                pdf_page_start: startVal,
                                pdf_page_end: endVal,
                              },
                            ],
                    });
                  }}
                />
              </label>
              <label>
                {copy('End PDF page (optional)')}
                <input
                  type="number"
                  min={1}
                  max={activeSingleMax || capacity.max_pdf_pages_per_source}
                  value={bindings[0]?.pdf_page_end ?? ''}
                  onChange={(e) => {
                    const endVal = e.target.value
                      ? Number(e.target.value)
                      : null;
                    const startVal = bindings[0]?.pdf_page_start ?? null;
                    onUpdate(index, {
                      ...entry,
                      source_version_id: activeSingleSource,
                      source_bindings:
                        startVal === null && endVal === null
                          ? []
                          : [
                              {
                                source_version_id: activeSingleSource,
                                part_order: 1,
                                pdf_page_start: startVal,
                                pdf_page_end: endVal,
                              },
                            ],
                    });
                  }}
                />
              </label>
            </div>
          )}
        </>
      ) : (
        <div
          aria-label={copy('PDF parts for {label} {number}', {
            label: entry.label,
            number: entry.number,
          })}
        >
          <p className="small">
            {copy('This exhibit spans')} {bindings.length}{' '}
            {copy(
              'ordered PDF parts. Every printed/bundle mapping must select its PDF part.',
            )}
          </p>
          {bindings.map((part, partIdx) => {
            const partMax =
              exhibits.find((s) => s.version_id === part.source_version_id)
                ?.page_count ?? capacity.max_pdf_pages_per_source;
            return (
              <div
                key={`${partIdx}:${part.part_order}`}
                className="intake-binding-part"
              >
                <label>
                  {copy('Part')} {partIdx + 1} PDF
                  <select
                    value={part.source_version_id}
                    onChange={(e) => {
                      const next = bindings.map((item, i) =>
                        i === partIdx
                          ? {
                              ...item,
                              source_version_id: e.target.value,
                              pdf_page_start: null,
                              pdf_page_end: null,
                            }
                          : item,
                      );
                      onUpdate(index, {
                        ...entry,
                        source_version_id: null,
                        source_bindings: next,
                        pages: [],
                      });
                    }}
                  >
                    {exhibits.map((s) => (
                      <option key={s.version_id} value={s.version_id}>
                        {s.filename}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {copy('Start page')}
                  <input
                    type="number"
                    min={1}
                    max={partMax}
                    value={part.pdf_page_start ?? ''}
                    onChange={(e) => {
                      const next = bindings.map((item, i) =>
                        i === partIdx
                          ? {
                              ...item,
                              pdf_page_start: e.target.value
                                ? Number(e.target.value)
                                : null,
                            }
                          : item,
                      );
                      onUpdate(index, { ...entry, source_bindings: next });
                    }}
                  />
                </label>
                <label>
                  {copy('End page')}
                  <input
                    type="number"
                    min={1}
                    max={partMax}
                    value={part.pdf_page_end ?? ''}
                    onChange={(e) => {
                      const next = bindings.map((item, i) =>
                        i === partIdx
                          ? {
                              ...item,
                              pdf_page_end: e.target.value
                                ? Number(e.target.value)
                                : null,
                            }
                          : item,
                      );
                      onUpdate(index, { ...entry, source_bindings: next });
                    }}
                  />
                </label>
                <Button
                  className="button-secondary button-compact"
                  onClick={() => {
                    const remaining = bindings
                      .filter((_, i) => i !== partIdx)
                      .map((item, i) => ({ ...item, part_order: i + 1 }));
                    if (remaining.length === 1) {
                      onUpdate(index, {
                        ...entry,
                        source_version_id: remaining[0]!.source_version_id,
                        source_bindings:
                          remaining[0]!.pdf_page_start != null ||
                          remaining[0]!.pdf_page_end != null
                            ? remaining
                            : [],
                        pages: [],
                      });
                    } else {
                      onUpdate(index, {
                        ...entry,
                        source_version_id: null,
                        source_bindings: remaining,
                        pages: [],
                      });
                    }
                  }}
                >
                  {copy('Remove part')} {partIdx + 1}
                </Button>
              </div>
            );
          })}
        </div>
      )}
      {siblingCount > 1 ? (
        <Notice>
          {copy(
            'Multiple candidate source bindings: identity remains ambiguous until alternatives are resolved.',
          )}
        </Notice>
      ) : !entry.source_version_id && bindings.length === 0 ? (
        <Notice>
          {copy(
            'No preserved exhibit is bound; source identity is unresolved.',
          )}
        </Notice>
      ) : !saved ? (
        <Notice>
          {copy(
            'Selected source awaiting durable reviewer confirmation. Selection alone does not verify identity.',
          )}
        </Notice>
      ) : null}
      <div className="catalog-actions">
        {exhibits.length >= 2 && (
          <Button
            className="button-secondary button-compact"
            disabled={bindings.length >= capacity.max_exhibits}
            onClick={() => {
              const fallbackId = exhibits[0]!.version_id;
              const currentParts: BindingPart[] =
                bindings.length > 0
                  ? bindings
                  : entry.source_version_id
                    ? [
                        {
                          source_version_id: entry.source_version_id,
                          part_order: 1,
                          pdf_page_start: null,
                          pdf_page_end: null,
                        },
                      ]
                    : [
                        {
                          source_version_id: fallbackId,
                          part_order: 1,
                          pdf_page_start: null,
                          pdf_page_end: null,
                        },
                      ];
              const usedIds = new Set(
                currentParts.map((p) => p.source_version_id),
              );
              const nextSource =
                exhibits.find((s) => !usedIds.has(s.version_id))?.version_id ??
                fallbackId;
              onUpdate(index, {
                ...entry,
                source_version_id: null,
                source_bindings: [
                  ...currentParts,
                  {
                    source_version_id: nextSource,
                    part_order: currentParts.length + 1,
                    pdf_page_start: null,
                    pdf_page_end: null,
                  },
                ],
                pages: [],
              });
            }}
          >
            {copy('Add PDF part')}
          </Button>
        )}
        <Button
          className="button-secondary button-compact"
          onClick={() => onAddAlternative(entry)}
          disabled={!canAddAlternative}
        >
          {copy('Add alternative source binding')}
        </Button>
        {siblingCount > 1 && (
          <Button
            className="button-secondary button-compact"
            onClick={() => onRemoveAlternative(index)}
          >
            {copy('Remove alternative binding for')} {entry.label}{' '}
            {entry.number}
          </Button>
        )}
      </div>
      <PageMappingsEditor
        key={JSON.stringify([
          entry.label,
          entry.number,
          index,
          entry.source_version_id ?? null,
          bindings,
        ])}
        pages={entry.pages ?? []}
        max={
          isMultiPdf
            ? Math.max(...boundSources.map((s) => s.max), 0)
            : activeSingleMax
        }
        boundSources={boundSources}
        onChange={(pages) => onUpdate(index, { ...entry, pages })}
      />
    </fieldset>
  );
}
