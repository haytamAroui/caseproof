import { useEffect, useId, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router';
import {
  ApiClient,
  ApiError,
  parseIntake,
  parseDossier,
  assertConfirmationCommand,
  checkedDraftMatches,
  changeDeepReviewConsent,
  readDeepReviewConsentPolicy,
  type DeepReviewConsentPolicy,
} from '../../shared/api';
import type {
  IntakeView,
  IdentityConfirmation,
  PageConfirmation,
  InventoryReviewException,
} from '../../shared/api';
import { useSession, useSessionController } from '../../shared/session';
import { useLocale } from '../../shared/i18n';
import { Button, Notice, UnsavedChanges } from '../../shared/ui';
import capacity from '../../shared/api/capacity-policy.json';

type BindingPart = NonNullable<IdentityConfirmation['source_bindings']>[number];

function normalizeBindings(entry: IdentityConfirmation): BindingPart[] {
  return (entry.source_bindings ?? []).map((b) => ({
    source_version_id: b.source_version_id,
    part_order: b.part_order ?? 1,
    pdf_page_start: b.pdf_page_start ?? null,
    pdf_page_end: b.pdf_page_end ?? null,
  }));
}

function confirmationFingerprint(
  entries: IdentityConfirmation[],
  complete: boolean,
  exceptions: InventoryReviewException[],
) {
  return JSON.stringify([
    complete,
    exceptions.map((e) => [
      e.version,
      e.kind,
      e.citation,
      e.rationale,
      e.review_state,
    ]),
    entries.map((e) => [
      e.label,
      e.number,
      e.source_version_id ?? null,
      normalizeBindings(e).map((b) => [
        b.source_version_id,
        b.part_order ?? 1,
        b.pdf_page_start ?? null,
        b.pdf_page_end ?? null,
      ]),
      (e.pages ?? []).map((p) => [
        p.space,
        p.label,
        p.pdf_page,
        p.rationale,
        p.source_version_id ?? null,
      ]),
    ]),
  ]);
}

export function InventoryScreen({ api }: { api: ApiClient }) {
  const { caseId = '' } = useParams();
  const valid =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(
      caseId,
    );
  const query = useQuery({
    enabled: valid,
    queryKey: ['inventory', caseId],
    queryFn: async ({ signal }) =>
      parseIntake(
        await api.get(`/v2/workspace/intake/matters/${caseId}`, signal),
        caseId,
      ),
  });
  if (!valid) return <Notice error>This matter link is invalid.</Notice>;
  return (
    <section className="intake">
      <Link to={`/matters/${caseId}/sources`}>Back to sources</Link>
      <h1>Confirm inventory</h1>
      <Button
        disabled={query.isFetching}
        onClick={() => {
          void query.refetch();
        }}
      >
        Refresh inventory
      </Button>
      {query.isPending ? (
        <Notice>Reading inventory and current revision…</Notice>
      ) : query.isError ? (
        <>
          <Notice error>
            Inventory is unavailable. No cached confirmation can be submitted.
          </Notice>
          <Button
            onClick={() => {
              void query.refetch();
            }}
          >
            Refresh inventory
          </Button>
        </>
      ) : !query.data.readback_complete ? (
        <Notice>Preserve all originals before confirming inventory.</Notice>
      ) : (
        <InventoryForm
          key={`${caseId}:${query.data.bundle_signature}:${query.data.confirmation_id ?? ''}`}
          api={api}
          data={query.data}
        />
      )}
    </section>
  );
}

function InventoryForm({ api, data }: { api: ApiClient; data: IntakeView }) {
  const session = useSessionController();
  const navigate = useNavigate();
  const { t } = useLocale();
  const [entries, setEntries] = useState<IdentityConfirmation[]>(data.entries);
  const [exceptions, setExceptions] = useState<InventoryReviewException[]>(
    data.exceptions ?? [],
  );
  const [exceptionKind, setExceptionKind] = useState<
    'detector_miss' | 'unsupported_notation'
  >('detector_miss');
  const [exceptionCitation, setExceptionCitation] = useState('');
  const [exceptionRationale, setExceptionRationale] = useState('');
  const [complete, setComplete] = useState(data.inventory_complete);
  const [busy, setBusy] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const [saved, setSaved] = useState(Boolean(data.confirmation_id));
  const [message, setMessage] = useState('');
  const frozen = useRef<{ request: string; fingerprint: string } | null>(null);
  const abort = useRef(new AbortController());
  const lock = useRef(false);
  useEffect(() => {
    const a = abort.current;
    return () => a.abort();
  }, []);
  const [dirty, setDirty] = useState(false);

  function update(index: number, entry: IdentityConfirmation) {
    setDirty(true);
    setSaved(false);
    setEntries((current) => current.map((e, i) => (i === index ? entry : e)));
  }

  const exhibits = data.sources.filter((s) => s.role === 'exhibit');
  const matching = data.matching;
  const candidateFor = (entry: IdentityConfirmation) =>
    matching?.candidates?.find(
      (c) => c.label === entry.label && c.number === entry.number,
    );
  const exhibitName = (versionId: string) =>
    exhibits.find((s) => s.version_id === versionId)?.filename ?? versionId;
  const base = `/v2/matters/${data.case_id}/briefs/${data.brief_id}/dossier`;
  const consentDescriptionId = useId();
  const sessionState = useSession();
  const consentPolicyQuery = useQuery({
    queryKey: [
      'deep-review-consent-policy',
      sessionState.epoch,
      data.case_id,
      data.brief_id,
    ],
    enabled: sessionState.connected && Boolean(data.brief_id),
    retry: false,
    queryFn: ({ signal }) =>
      data.brief_id
        ? readDeepReviewConsentPolicy(
            api,
            { caseId: data.case_id, briefId: data.brief_id },
            signal,
          )
        : null,
  });
  const draftSources = data.sources.filter((source) => source.role === 'draft');
  const currentDraft = draftSources.length === 1 ? draftSources[0] : undefined;
  const consentPolicy =
    currentDraft?.version_id === data.brief_id && !consentPolicyQuery.isError
      ? consentPolicyQuery.data
      : null;

  async function check(
    requireConfirmed: boolean,
    policy: DeepReviewConsentPolicy | null,
    engineOnly = false,
  ) {
    if (lock.current || !data.brief_id) return;
    lock.current = true;
    setBusy(true);
    const epoch = session.getSnapshot().epoch;
    try {
      const report = parseDossier(
        await api.post(
          base + '/checks',
          requireConfirmed ? {} : { require_confirmed_inventory: false },
          abort.current.signal,
        ),
      );
      session.assert(epoch);
      if (report.case_id !== data.case_id || report.brief_id !== data.brief_id)
        throw Error('Wrong check scope');
      let additionalReviewCouldNotConfirm = false;
      if (policy) {
        try {
          if (
            !currentDraft ||
            !checkedDraftMatches(
              report,
              currentDraft.version_id,
              currentDraft.sha256,
            )
          )
            throw Error('Displayed draft differs');
          await changeDeepReviewConsent(
            api,
            {
              caseId: data.case_id,
              briefId: data.brief_id,
              snapshot: report.snapshot_hash,
            },
            policy,
            null,
            'grant',
            abort.current.signal,
          );
        } catch {
          additionalReviewCouldNotConfirm = true;
        }
      }
      session.assert(epoch);
      if (abort.current.signal.aborted) return;
      await navigate(
        `/matters/${data.case_id}/briefs/${data.brief_id}?snapshot=${report.snapshot_hash}`,
        {
          state: {
            additionalReviewCouldNotConfirm,
            skipAdditionalReview: engineOnly || additionalReviewCouldNotConfirm,
          },
        },
      );
    } catch {
      if (
        !abort.current.signal.aborted &&
        session.getSnapshot().epoch === epoch
      )
        setMessage(
          'Check could not be opened. Refresh preserved reports before starting another check.',
        );
    } finally {
      lock.current = false;
      if (
        !abort.current.signal.aborted &&
        session.getSnapshot().epoch === epoch
      )
        setBusy(false);
    }
  }

  async function confirm() {
    if (lock.current) return;
    const fingerprint = confirmationFingerprint(entries, complete, exceptions);
    if (frozen.current && frozen.current.fingerprint !== fingerprint) {
      setMessage(
        'Reconcile the previous confirmation before changing its contents. Refresh inventory to load the current server revision.',
      );
      return;
    }
    setUncertain(true);
    frozen.current ??= { request: crypto.randomUUID(), fingerprint };
    const request = frozen.current.request;
    const epoch = session.getSnapshot().epoch;
    lock.current = true;
    setBusy(true);
    setMessage('Saving confirmation…');
    try {
      await api.post(
        base + '/confirmation',
        assertConfirmationCommand({
          request_id: request,
          bundle_signature: data.bundle_signature,
          inventory_complete: complete,
          entries,
          exceptions,
        }),
        abort.current.signal,
      );
      const current = parseIntake(
        await api.get(
          `/v2/workspace/intake/matters/${data.case_id}`,
          abort.current.signal,
        ),
        data.case_id,
      );
      session.assert(epoch);
      if (
        current.confirmation_id !== request ||
        current.bundle_signature !== data.bundle_signature ||
        current.inventory_complete !== complete ||
        confirmationFingerprint(
          current.entries,
          current.inventory_complete,
          current.exceptions ?? [],
        ) !== fingerprint
      )
        throw Error('Confirmation differs');
      frozen.current = null;
      setUncertain(false);
      setDirty(false);
      setSaved(true);
      setMessage(
        'Inventory confirmation saved and freshly read back. Unbound exhibits and uncertain page mappings remain unresolved.',
      );
    } catch (error) {
      if (
        !abort.current.signal.aborted &&
        session.getSnapshot().epoch === epoch
      ) {
        if (error instanceof ApiError && error.status === 422) {
          frozen.current = null;
          setUncertain(false);
          setMessage(
            'The confirmation failed validation. Correct the entries or page mappings before saving again.',
          );
        } else {
          setMessage(
            'Confirmation was rejected, stale or has an unknown outcome. Reconcile the unchanged confirmation, or refresh inventory to inspect the current revision.',
          );
        }
      }
    } finally {
      lock.current = false;
      if (
        !abort.current.signal.aborted &&
        session.getSnapshot().epoch === epoch
      )
        setBusy(false);
    }
  }

  const hasAnomalies =
    matching &&
    ((matching.missing_exhibits?.length ?? 0) > 0 ||
      (matching.duplicate_exhibits?.duplicate_content?.length ?? 0) > 0 ||
      (matching.duplicate_exhibits?.duplicate_inventory_entries?.length ?? 0) >
        0 ||
      (matching.unexpected_exhibits?.length ?? 0) > 0);

  return (
    <>
      <UnsavedChanges dirty={dirty} />
      <Notice>
        Entries are candidates detected in the preserved inventory. Bind each
        exhibit explicitly. Leave a source unbound when missing or ambiguous. A
        completeness declaration describes the inventory, not claim support,
        source authenticity or complete OCR. Manually reported detector misses
        stay review-needed and block completeness and absence conclusions. Total
        PDF pages: {data.total_pdf_pages ?? 0} /{' '}
        {data.max_total_dossier_pages ?? capacity.max_total_dossier_pages}.
      </Notice>
      {hasAnomalies && matching && (
        <section
          className="intake-anomalies"
          aria-label="Inventory matching anomalies"
        >
          <h2>Detected intake anomalies (advisory)</h2>
          {(matching.missing_exhibits?.length ?? 0) > 0 && (
            <p>
              <strong>Missing exhibits:</strong>{' '}
              {matching.missing_exhibits
                ?.map((m) => `${m.label} ${m.number}`)
                .join(', ')}
            </p>
          )}
          {(matching.duplicate_exhibits?.duplicate_content?.length ?? 0) >
            0 && (
            <p>
              <strong>Duplicate PDF content (same SHA-256):</strong>{' '}
              {matching.duplicate_exhibits.duplicate_content
                ?.map((g) => g.filenames.join(' = '))
                .join('; ')}
            </p>
          )}
          {(matching.duplicate_exhibits?.duplicate_inventory_entries?.length ??
            0) > 0 && (
            <p>
              <strong>Duplicate inventory entries:</strong>{' '}
              {matching.duplicate_exhibits.duplicate_inventory_entries
                ?.map((d) => `${d.label} ${d.number} (${d.occurrences}×)`)
                .join(', ')}
            </p>
          )}
          {(matching.unexpected_exhibits?.length ?? 0) > 0 && (
            <p>
              <strong>Unexpected uploaded PDFs:</strong>{' '}
              {matching.unexpected_exhibits?.map((u) => u.filename).join(', ')}
            </p>
          )}
        </section>
      )}
      {!entries.length && (
        <Notice>
          No supported Stuk/Pièce identities were detected. This is not proof
          that the inventory is complete; unsupported English Exhibit labels
          require human review.
        </Notice>
      )}
      <fieldset disabled={busy}>
        <legend>Inventory entries ({entries.length})</legend>
        {entries.map((entry, index) => {
          const bindings = entry.source_bindings ?? [];
          const isMultiPdf = bindings.length >= 2;
          const suggestion = candidateFor(entry);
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
            ? (exhibits.find((s) => s.version_id === activeSingleSource)
                ?.page_count ?? 0)
            : 0;
          return (
            <fieldset key={`${entry.label}:${entry.number}:${index}`}>
              <legend>
                {entry.label} {entry.number}
              </legend>
              {hasSuggestion && suggestion && (
                <div className="intake-suggestion">
                  <Notice>
                    Suggested match (unconfirmed):{' '}
                    {suggestion.suggested_bindings
                      ?.map((b) => exhibitName(b.source_version_id))
                      .join(' + ')}{' '}
                    — {suggestion.basis} ({suggestion.confidence})
                  </Notice>
                  <Button
                    onClick={() => {
                      const suggested = suggestion.suggested_bindings ?? [];
                      if (suggested.length === 1) {
                        update(index, {
                          ...entry,
                          source_version_id: suggested[0]!.source_version_id,
                          source_bindings: [],
                          pages: [],
                        });
                      } else if (suggested.length >= 2) {
                        update(index, {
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
                    Apply suggested binding
                  </Button>
                </div>
              )}
              {!isMultiPdf ? (
                <>
                  <label>
                    Preserved exhibit
                    <select
                      aria-label="Preserved exhibit"
                      value={
                        (bindings[0]?.source_version_id ??
                          entry.source_version_id) ||
                        ''
                      }
                      onChange={(e) => {
                        const nextId = e.target.value || null;
                        update(index, {
                          ...entry,
                          source_version_id: nextId,
                          source_bindings: [],
                          pages: [],
                        });
                      }}
                    >
                      <option value="">
                        No source supplied (missing or unavailable)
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
                        Start PDF page (optional)
                        <input
                          type="number"
                          min={1}
                          max={
                            activeSingleMax || capacity.max_pdf_pages_per_source
                          }
                          value={bindings[0]?.pdf_page_start ?? ''}
                          onChange={(e) => {
                            const startVal = e.target.value
                              ? Number(e.target.value)
                              : null;
                            const endVal = bindings[0]?.pdf_page_end ?? null;
                            update(index, {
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
                        End PDF page (optional)
                        <input
                          type="number"
                          min={1}
                          max={
                            activeSingleMax || capacity.max_pdf_pages_per_source
                          }
                          value={bindings[0]?.pdf_page_end ?? ''}
                          onChange={(e) => {
                            const endVal = e.target.value
                              ? Number(e.target.value)
                              : null;
                            const startVal =
                              bindings[0]?.pdf_page_start ?? null;
                            update(index, {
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
                  aria-label={`PDF parts for ${entry.label} ${entry.number}`}
                >
                  <p className="small">
                    This exhibit spans {bindings.length} ordered PDF parts.
                    Every printed/bundle mapping must select its PDF part.
                  </p>
                  {bindings.map((part, partIdx) => {
                    const partMax =
                      exhibits.find(
                        (s) => s.version_id === part.source_version_id,
                      )?.page_count ?? capacity.max_pdf_pages_per_source;
                    return (
                      <div
                        key={`${partIdx}:${part.part_order}`}
                        className="intake-binding-part"
                      >
                        <label>
                          Part {partIdx + 1} PDF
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
                              update(index, {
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
                          Start page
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
                              update(index, {
                                ...entry,
                                source_bindings: next,
                              });
                            }}
                          />
                        </label>
                        <label>
                          End page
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
                              update(index, {
                                ...entry,
                                source_bindings: next,
                              });
                            }}
                          />
                        </label>
                        <Button
                          onClick={() => {
                            const remaining = bindings
                              .filter((_, i) => i !== partIdx)
                              .map((item, i) => ({
                                ...item,
                                part_order: i + 1,
                              }));
                            if (remaining.length === 1) {
                              update(index, {
                                ...entry,
                                source_version_id:
                                  remaining[0]!.source_version_id,
                                source_bindings:
                                  remaining[0]!.pdf_page_start != null
                                    ? remaining
                                    : [],
                                pages: [],
                              });
                            } else {
                              update(index, {
                                ...entry,
                                source_version_id: null,
                                source_bindings: remaining,
                                pages: [],
                              });
                            }
                          }}
                        >
                          Remove part {partIdx + 1}
                        </Button>
                      </div>
                    );
                  })}
                </div>
              )}
              {entries.filter(
                (e) => e.label === entry.label && e.number === entry.number,
              ).length > 1 ? (
                <Notice>
                  Multiple candidate source bindings: identity remains ambiguous
                  until alternatives are resolved.
                </Notice>
              ) : !entry.source_version_id && bindings.length === 0 ? (
                <Notice>
                  No preserved exhibit is bound; source identity is unresolved.
                </Notice>
              ) : !saved ? (
                <Notice>
                  Selected source awaiting durable reviewer confirmation.
                  Selection alone does not verify identity.
                </Notice>
              ) : null}
              <div className="catalog-actions">
                {exhibits.length >= 2 && (
                  <Button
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
                        exhibits.find((s) => !usedIds.has(s.version_id))
                          ?.version_id ?? fallbackId;
                      update(index, {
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
                    Add PDF part
                  </Button>
                )}
                <Button
                  onClick={() => {
                    setDirty(true);
                    setSaved(false);
                    setEntries((current) => [
                      ...current,
                      {
                        label: entry.label,
                        number: entry.number,
                        source_version_id: null,
                        pages: [],
                      },
                    ]);
                  }}
                  disabled={entries.length >= 512}
                >
                  Add alternative source binding
                </Button>
                {entries.filter(
                  (e) => e.label === entry.label && e.number === entry.number,
                ).length > 1 && (
                  <Button
                    onClick={() => {
                      setDirty(true);
                      setSaved(false);
                      setEntries((current) =>
                        current.filter((_, i) => i !== index),
                      );
                    }}
                  >
                    Remove alternative binding for {entry.label} {entry.number}
                  </Button>
                )}
              </div>
              <PageMappings
                pages={entry.pages ?? []}
                max={
                  isMultiPdf
                    ? Math.max(...boundSources.map((s) => s.max), 0)
                    : activeSingleMax
                }
                boundSources={boundSources}
                change={(pages) => update(index, { ...entry, pages })}
              />
            </fieldset>
          );
        })}
      </fieldset>
      <fieldset disabled={busy}>
        <legend>
          Inventory detector misses and unsupported notation (
          {exceptions.length})
        </legend>
        <p>
          Record exact text visible in the preserved inventory and your reason
          for review. This note is not a verified exhibit identity. Reconcile by
          correcting the inventory in a new preserved bundle.
        </p>
        {exceptions.map((entry, index) => (
          <div key={index}>
            <p>
              {entry.kind}: {entry.citation} — {entry.rationale} (review needed)
            </p>
            <Button
              onClick={() => {
                setExceptions((current) =>
                  current.filter((_, i) => i !== index),
                );
                setSaved(false);
                setDirty(true);
              }}
            >
              Remove exception {index + 1}
            </Button>
          </div>
        ))}
        <label>
          Exception type
          <select
            value={exceptionKind}
            onChange={(event) =>
              setExceptionKind(
                event.target.value as 'detector_miss' | 'unsupported_notation',
              )
            }
          >
            <option value="detector_miss">
              Inventory reference missed by detector
            </option>
            <option value="unsupported_notation">
              Unsupported inventory notation
            </option>
          </select>
        </label>
        <label>
          Exact inventory excerpt
          <input
            value={exceptionCitation}
            onChange={(event) => setExceptionCitation(event.target.value)}
            maxLength={200}
          />
        </label>
        <label>
          Reason for human review
          <input
            value={exceptionRationale}
            onChange={(event) => setExceptionRationale(event.target.value)}
            maxLength={500}
          />
        </label>
        <Button
          disabled={exceptions.length >= 64}
          onClick={() => {
            if (
              exceptionCitation.length < 3 ||
              exceptionRationale.length < 5 ||
              exceptions.some(
                (e) =>
                  e.kind === exceptionKind && e.citation === exceptionCitation,
              )
            ) {
              setMessage(
                'Provide an exact excerpt of at least three characters, a review reason of at least five characters and no duplicate exception.',
              );
              return;
            }
            setExceptions((current) => [
              ...current,
              {
                version: 1,
                kind: exceptionKind,
                citation: exceptionCitation,
                rationale: exceptionRationale,
                review_state: 'review_needed',
              },
            ]);
            setComplete(false);
            setSaved(false);
            setDirty(true);
            setMessage(
              'Exception recorded locally; save confirmation to preserve it. Completeness is blocked.',
            );
            setExceptionCitation('');
            setExceptionRationale('');
          }}
        >
          Add review-needed exception
        </Button>
      </fieldset>
      <label className="check-label">
        <input
          type="checkbox"
          checked={complete}
          disabled={busy || exceptions.length > 0}
          onChange={(e) => {
            setDirty(true);
            setComplete(e.target.checked);
            setSaved(false);
          }}
        />
        I reviewed the inventory and declare it complete for this preserved
        bundle. Pending review exceptions block this declaration.
      </label>
      <div className="catalog-actions">
        <Button
          onClick={() => {
            void confirm();
          }}
          disabled={busy}
        >
          {busy
            ? 'Saving confirmation…'
            : uncertain
              ? 'Reconcile confirmation'
              : 'Save inventory confirmation'}
        </Button>
        {consentPolicy ? (
          <section aria-label={t('lunaVerifyTitle')}>
            <p id={consentDescriptionId}>
              {t('lunaConsentDraftDisclosure')}{' '}
              <strong>{consentPolicy.destination}</strong>.{' '}
              {t('lunaConsentDraftScope')}
            </p>
            {!saved && <p>{t('lunaConsentInventoryUnconfirmed')}</p>}
            <Button
              disabled={busy}
              aria-describedby={consentDescriptionId}
              onClick={() => void check(saved, consentPolicy)}
            >
              {t('lunaVerifyTitle')}
            </Button>{' '}
            <Button
              disabled={busy}
              onClick={() => void check(saved, null, true)}
            >
              {t('lunaEngineOnly')}
            </Button>
          </section>
        ) : (
          <>
            <Button
              disabled={busy || !saved}
              onClick={() => void check(true, null)}
            >
              Run explicit check
            </Button>
            {!saved && (
              <Button disabled={busy} onClick={() => void check(false, null)}>
                {t('runImmediateUnconfirmedBtn')}
              </Button>
            )}
          </>
        )}
      </div>
      {message && <Notice>{message}</Notice>}
    </>
  );
}

function PageMappings({
  pages,
  max,
  boundSources,
  change,
}: {
  pages: PageConfirmation[];
  max: number;
  boundSources: { version_id: string; filename: string; max: number }[];
  change: (p: PageConfirmation[]) => void;
}) {
  const [error, setError] = useState('');
  const isMulti = boundSources.length >= 2;
  return (
    <section>
      <h2>Printed / bundle page mappings</h2>
      <p>
        Physical PDF pages are separate. Add only mappings you inspected; no
        offset is inferred.
      </p>
      <ul>
        {pages.map((p, i) => (
          <li key={i}>
            {p.space} {p.label} →{' '}
            {p.source_version_id
              ? `${boundSources.find((s) => s.version_id === p.source_version_id)?.filename ?? p.source_version_id} `
              : ''}
            PDF {p.pdf_page}: {p.rationale}{' '}
            <Button onClick={() => change(pages.filter((_, n) => n !== i))}>
              Remove mapping {i + 1}
            </Button>
          </li>
        ))}
      </ul>
      <div className="mapping-fields">
        {isMulti && (
          <label>
            Exhibit PDF part
            <select name="mapping-source">
              {boundSources.map((src) => (
                <option key={src.version_id} value={src.version_id}>
                  {src.filename}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Page space
          <select name="space">
            <option value="printed">Printed</option>
            <option value="bundle">Bundle</option>
          </select>
        </label>
        <label>
          Page label
          <input name="page-label" maxLength={12} placeholder="4 or iv" />
        </label>
        <label>
          Physical PDF page
          <input name="pdf-page" type="number" min={1} max={max} />
        </label>
        <label>
          Mapping rationale
          <input name="mapping-rationale" maxLength={500} />
        </label>
        <Button
          disabled={!max || pages.length >= 512}
          onClick={(event) => {
            const area = event.currentTarget.closest('.mapping-fields')!;
            const value = (name: string) =>
              (
                area.querySelector(`[name="${name}"]`) as
                  HTMLInputElement | HTMLSelectElement
              ).value;
            const label = value('page-label');
            const pdf = Number(value('pdf-page'));
            const rationale = value('mapping-rationale').trim();
            const space = value('space') as 'printed' | 'bundle';
            const sourceVersionId = isMulti ? value('mapping-source') : null;
            const maxForTarget = isMulti
              ? (boundSources.find((s) => s.version_id === sourceVersionId)
                  ?.max ?? 0)
              : max;
            if (
              !/^(?:[0-9]{1,6}|m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})|M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))$/.test(
                label,
              ) ||
              !label ||
              !Number.isInteger(pdf) ||
              pdf < 1 ||
              pdf > maxForTarget ||
              rationale.length < 3 ||
              pages.some(
                (p) =>
                  p.space === space &&
                  p.label === label &&
                  (p.source_version_id ?? null) === sourceVersionId,
              )
            ) {
              setError(
                'Use a unique literal numeric or canonical Roman label, an existing PDF page and a rationale of at least three characters.',
              );
              return;
            }
            change([
              ...pages,
              {
                label,
                pdf_page: pdf,
                rationale,
                space,
                ...(sourceVersionId
                  ? { source_version_id: sourceVersionId }
                  : {}),
              },
            ]);
            setError('');
          }}
        >
          Add inspected mapping
        </Button>
      </div>
      {error && <Notice error>{error}</Notice>}
    </section>
  );
}
