import { useIntakeCopy } from './intakeCopy';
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
  recordDeepReviewChoice,
  type DeepReviewChoice,
  type DeepReviewConsentPolicy,
} from '../../shared/api';
import type {
  IntakeView,
  IdentityConfirmation,
  InventoryReviewException,
} from '../../shared/api';
import { useSession, useSessionController } from '../../shared/session';
import { useLocale } from '../../shared/i18n';
import {
  Button,
  DirtyGuardProvider,
  Notice,
  useDirtyGuard,
  useRegisterDirty,
} from '../../shared/ui';
import capacity from '../../shared/api/capacity-policy.json';
import { InventoryRowEditor } from './InventoryRowEditor';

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
  return (
    <DirtyGuardProvider>
      <InventoryScreenBody api={api} />
    </DirtyGuardProvider>
  );
}

function InventoryScreenBody({ api }: { api: ApiClient }) {
  const copy = useIntakeCopy();
  const guard = useDirtyGuard();
  const [reset, setReset] = useState(0);
  const [formBusy, setFormBusy] = useState(false);
  const { caseId = '' } = useParams();
  const valid =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(
      caseId,
    );
  const query = useQuery({
    enabled: valid,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    queryKey: ['inventory', caseId],
    queryFn: async ({ signal }) =>
      parseIntake(
        await api.get(`/v2/workspace/intake/matters/${caseId}`, signal),
        caseId,
      ),
  });
  if (!valid)
    return <Notice error>{copy('This matter link is invalid.')}</Notice>;
  return (
    <section className="intake">
      <Link to={`/matters/${caseId}/sources`}>{copy('Back to sources')}</Link>
      <h1>{copy('Confirm inventory')}</h1>
      <Button
        disabled={query.isFetching || formBusy}
        onClick={(event) => {
          guard.requestTransition(
            () => {
              setReset((n) => n + 1);
              void query.refetch();
            },
            { scope: 'all', restoreFocus: event.currentTarget },
          );
        }}
      >
        {copy('Refresh inventory')}
      </Button>
      {query.isPending ? (
        <Notice>{copy('Reading inventory and current revision…')}</Notice>
      ) : query.isError ? (
        <>
          <Notice error>
            {copy(
              'Inventory is unavailable. No cached confirmation can be submitted.',
            )}
          </Notice>
          <Button
            onClick={() => {
              void query.refetch();
            }}
          >
            {copy('Refresh inventory')}
          </Button>
        </>
      ) : !query.data.readback_complete ? (
        <Notice>
          {copy('Preserve all originals before confirming inventory.')}
        </Notice>
      ) : (
        <InventoryForm
          key={`${caseId}:${query.data.bundle_signature}:${query.data.confirmation_id ?? ''}:${reset}`}
          api={api}
          data={query.data}
          onBusyChange={setFormBusy}
        />
      )}
    </section>
  );
}

function InventoryForm({
  api,
  data,
  onBusyChange,
}: {
  api: ApiClient;
  data: IntakeView;
  onBusyChange: (busy: boolean) => void;
}) {
  const copy = useIntakeCopy();
  const dirtyGuard = useDirtyGuard();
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
  useEffect(() => {
    onBusyChange(busy);
    return () => onBusyChange(false);
  }, [busy, onBusyChange]);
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
  const exceptionDraftPending = Boolean(
    exceptionCitation || exceptionRationale,
  );
  useRegisterDirty('inventory-confirmation', dirty || uncertain, 'page');
  useRegisterDirty('inventory-exception-draft', exceptionDraftPending, 'page');
  const [search, setSearch] = useState('');
  const [rowFilter, setRowFilter] = useState<
    'all' | 'issues' | 'suggested' | 'multi' | 'unbound'
  >('all');
  const [activeKey, setActiveKey] = useState<string>(() =>
    data.entries[0] ? `${data.entries[0].label}:${data.entries[0].number}` : '',
  );

  const [activeAlternative, setActiveAlternative] = useState(0);
  const [editorEpoch, setEditorEpoch] = useState(0);
  const editorPane = useRef<HTMLElement>(null);
  const previousActiveKey = useRef(activeKey);
  useEffect(() => {
    if (
      previousActiveKey.current !== activeKey &&
      matchMedia('(max-width: 1024px)').matches
    ) {
      editorPane.current?.scrollIntoView({ block: 'start' });
      editorPane.current?.focus({ preventScroll: true });
    }
    previousActiveKey.current = activeKey;
  }, [activeKey]);

  function update(index: number, entry: IdentityConfirmation) {
    const apply = () => {
      setDirty(true);
      setSaved(false);
      setEntries((current) => current.map((e, i) => (i === index ? entry : e)));
    };
    const previous = entries[index];
    const bindingKey = (e: IdentityConfirmation) =>
      JSON.stringify([e.source_version_id ?? null, normalizeBindings(e)]);
    if (previous && bindingKey(previous) !== bindingKey(entry)) {
      dirtyGuard.requestTransition(apply, { scope: 'finding' });
    } else {
      apply();
    }
  }

  function hasPendingInputs() {
    if (dirtyGuard.hasDirty('finding') || exceptionDraftPending) {
      setMessage(
        copy(
          'Add or discard the unfinished page mapping or inventory exception first.',
        ),
      );
      return true;
    }
    return false;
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
    if (lock.current || !data.brief_id || hasPendingInputs()) return;
    if (dirty || uncertain) {
      setMessage(
        copy(
          'Save or reconcile the inventory changes before starting a check.',
        ),
      );
      return;
    }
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
      let choice: DeepReviewChoice = { kind: 'engine_only' };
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
          const receipt = await changeDeepReviewConsent(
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
          choice = { kind: 'granted', receipt };
        } catch {
          choice = { kind: 'unconfirmed' };
          additionalReviewCouldNotConfirm = true;
        }
      }
      session.assert(epoch);
      if (abort.current.signal.aborted) return;
      recordDeepReviewChoice(
        session,
        epoch,
        {
          caseId: data.case_id,
          briefId: data.brief_id,
          snapshot: report.snapshot_hash,
        },
        choice,
      );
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
          copy(
            'Check could not be opened. Refresh preserved reports before starting another check.',
          ),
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
    if (lock.current || hasPendingInputs()) return;
    const fingerprint = confirmationFingerprint(entries, complete, exceptions);
    if (frozen.current && frozen.current.fingerprint !== fingerprint) {
      setMessage(
        copy(
          'Reconcile the previous confirmation before changing its contents. Refresh inventory to load the current server revision.',
        ),
      );
      return;
    }
    setUncertain(true);
    frozen.current ??= { request: crypto.randomUUID(), fingerprint };
    const request = frozen.current.request;
    const epoch = session.getSnapshot().epoch;
    lock.current = true;
    setBusy(true);
    setMessage(copy('Saving confirmation…'));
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
        copy(
          'Inventory confirmation saved and freshly read back. Unbound exhibits and uncertain page mappings remain unresolved.',
        ),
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
            copy(
              'The confirmation failed validation. Correct the entries or page mappings before saving again.',
            ),
          );
        } else {
          setMessage(
            copy(
              'Confirmation was rejected, stale or has an unknown outcome. Reconcile the unchanged confirmation, or refresh inventory to inspect the current revision.',
            ),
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

  const exhibitKey = (entry: IdentityConfirmation) =>
    `${entry.label}:${entry.number}`;
  const siblingCounts = new Map<string, number>();
  for (const e of entries) {
    const k = exhibitKey(e);
    siblingCounts.set(k, (siblingCounts.get(k) ?? 0) + 1);
  }
  const entryStatus = (entry: IdentityConfirmation) => {
    const bindings = entry.source_bindings ?? [];
    const k = exhibitKey(entry);
    const hasAlt = (siblingCounts.get(k) ?? 0) > 1;
    const isUnbound = !entry.source_version_id && bindings.length === 0;
    const isMulti = bindings.length >= 2;
    const sug = candidateFor(entry);
    const hasSug =
      Boolean(sug) &&
      sug?.match_kind !== 'unmatched' &&
      (sug?.suggested_bindings?.length ?? 0) > 0;
    return { hasAlt, isUnbound, isMulti, hasSug };
  };
  const uniqueRows: Array<{
    key: string;
    firstEntry: IdentityConfirmation;
    entries: IdentityConfirmation[];
    indices: number[];
  }> = [];
  const rowIndexMap = new Map<string, number>();
  entries.forEach((entry, idx) => {
    const k = exhibitKey(entry);
    const existingIdx = rowIndexMap.get(k);
    if (existingIdx !== undefined) {
      uniqueRows[existingIdx]!.indices.push(idx);
      uniqueRows[existingIdx]!.entries.push(entry);
    } else {
      rowIndexMap.set(k, uniqueRows.length);
      uniqueRows.push({
        key: k,
        firstEntry: entry,
        entries: [entry],
        indices: [idx],
      });
    }
  });
  const rowStatus = (row: (typeof uniqueRows)[number]) => {
    const statuses = row.entries.map(entryStatus);
    return {
      hasAlt: row.entries.length > 1 || statuses.some((s) => s.hasAlt),
      isUnbound: statuses.some((s) => s.isUnbound),
      isMulti: statuses.some((s) => s.isMulti),
      hasSug: statuses.some((s) => s.hasSug),
    };
  };
  const unboundCount = uniqueRows.filter((r) => rowStatus(r).isUnbound).length;
  const multiCount = uniqueRows.filter((r) => rowStatus(r).isMulti).length;
  const suggestedCount = uniqueRows.filter((r) => rowStatus(r).hasSug).length;
  const issueCount = uniqueRows.filter((r) => {
    const st = rowStatus(r);
    return st.isUnbound || st.hasAlt;
  }).length;
  const normalizeSearch = (value: string) =>
    value
      .normalize('NFD')
      .replace(/\p{Diacritic}/gu, '')
      .toLocaleLowerCase();
  const needle = normalizeSearch(search.trim());
  const filteredRows = uniqueRows
    .filter((row) => {
      const st = rowStatus(row);
      if (rowFilter === 'issues' && !st.isUnbound && !st.hasAlt) return false;
      if (rowFilter === 'suggested' && !st.hasSug) return false;
      if (rowFilter === 'multi' && !st.isMulti) return false;
      if (rowFilter === 'unbound' && !st.isUnbound) return false;
      if (!needle) return true;
      const boundNames = normalizeSearch(
        row.entries
          .flatMap((entry) => [
            entry.source_version_id ? exhibitName(entry.source_version_id) : '',
            ...(entry.source_bindings ?? []).map((b) =>
              exhibitName(b.source_version_id),
            ),
          ])
          .join(' '),
      );
      return (
        normalizeSearch(
          `${row.firstEntry.label} ${row.firstEntry.number}`,
        ).includes(needle) || boundNames.includes(needle)
      );
    })
    .sort(
      (a, b) =>
        Number(rowStatus(b).hasAlt || rowStatus(b).isUnbound) -
        Number(rowStatus(a).hasAlt || rowStatus(a).isUnbound),
    );
  const resolvedActiveKey = uniqueRows.some((r) => r.key === activeKey)
    ? activeKey
    : (uniqueRows[0]?.key ?? '');
  const activeIndices = entries
    .map((entry, idx) => ({ entry, idx }))
    .filter(({ entry }) => exhibitKey(entry) === resolvedActiveKey);
  const activeBinding = Math.min(
    activeAlternative,
    Math.max(0, activeIndices.length - 1),
  );
  const activeEntry = activeIndices[activeBinding];

  return (
    <>
      <div
        className="inventory-summary-strip tabular-nums"
        role="status"
        aria-label={copy('Inventory summary')}
      >
        <span>
          <strong>{uniqueRows.length}</strong> {copy('exhibits')}
        </span>
        <span>
          <strong>{data.total_pdf_pages ?? 0}</strong> /{' '}
          {data.max_total_dossier_pages ?? capacity.max_total_dossier_pages}{' '}
          {copy('pages')}
        </span>
        <span>
          <strong>{suggestedCount}</strong> {copy('suggested (unconfirmed)')}
        </span>
        <span>
          <strong>{issueCount}</strong> {copy('issues')}
        </span>
        <span>
          <strong>{saved ? copy('Confirmed') : copy('Unconfirmed')}</strong>
        </span>
      </div>
      <Notice>
        {copy(
          'Entries are candidates detected in the preserved inventory. Bind each exhibit explicitly. A completeness declaration describes the inventory, not claim support, source authenticity or complete OCR.',
        )}
      </Notice>
      {hasAnomalies && matching && (
        <section
          className="intake-anomalies"
          aria-label={copy('Inventory matching anomalies')}
        >
          <h2>{copy('Detected intake anomalies (advisory)')}</h2>
          {(matching.missing_exhibits?.length ?? 0) > 0 && (
            <p>
              <strong>{copy('Missing exhibits:')}</strong>{' '}
              {matching.missing_exhibits
                ?.map((m) => `${m.label} ${m.number}`)
                .join(', ')}
            </p>
          )}
          {(matching.duplicate_exhibits?.duplicate_content?.length ?? 0) >
            0 && (
            <p>
              <strong>{copy('Duplicate PDF content (same SHA-256):')}</strong>{' '}
              {matching.duplicate_exhibits.duplicate_content
                ?.map((g) => g.filenames.join(' = '))
                .join('; ')}
            </p>
          )}
          {(matching.duplicate_exhibits?.duplicate_inventory_entries?.length ??
            0) > 0 && (
            <p>
              <strong>{copy('Duplicate inventory entries:')}</strong>{' '}
              {matching.duplicate_exhibits.duplicate_inventory_entries
                ?.map((d) => `${d.label} ${d.number} (${d.occurrences}×)`)
                .join(', ')}
            </p>
          )}
          {(matching.unexpected_exhibits?.length ?? 0) > 0 && (
            <p>
              <strong>{copy('Unexpected uploaded PDFs:')}</strong>{' '}
              {matching.unexpected_exhibits?.map((u) => u.filename).join(', ')}
            </p>
          )}
        </section>
      )}
      {!entries.length ? (
        <Notice>
          {copy(
            'No supported Stuk/Pièce identities were detected. This is not proof that the inventory is complete; unsupported English Exhibit labels require human review.',
          )}
        </Notice>
      ) : (
        <div className="inventory-workbench">
          <div className="inventory-table-pane">
            <div className="inventory-toolbar">
              <label className="matter-search-field">
                <span className="sr-only">{copy('Search exhibits')}</span>
                <input
                  type="search"
                  value={search}
                  placeholder={copy('Search exhibit or filename…')}
                  onChange={(e) => setSearch(e.target.value)}
                  maxLength={120}
                />
              </label>
              <div
                className="catalog-actions"
                role="group"
                aria-label={copy('Filter')}
              >
                {(
                  [
                    ['all', `${copy('All')} (${uniqueRows.length})`],
                    ['issues', `${copy('Issues')} (${issueCount})`],
                    ['suggested', `${copy('Suggested')} (${suggestedCount})`],
                    ['multi', `${copy('Multi-PDF')} (${multiCount})`],
                    ['unbound', `${copy('Unbound')} (${unboundCount})`],
                  ] as const
                ).map(([kind, label]) => (
                  <button
                    key={kind}
                    type="button"
                    className="button button-secondary button-compact"
                    aria-pressed={rowFilter === kind}
                    onClick={() => setRowFilter(kind)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div className="intake-table-scroll inventory-table-scroll">
              <table className="intake-table inventory-table">
                <thead>
                  <tr>
                    <th>{copy('Exhibit')}</th>
                    <th>{copy('Preserved original')}</th>
                    <th>{copy('Status')}</th>
                    <th>{copy('Mappings')}</th>
                    <th>{copy('Edit')}</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredRows.map((row) => {
                    const entry = row.firstEntry;
                    const bindings = entry.source_bindings ?? [];
                    const st = entryStatus(entry);
                    const fileSummary =
                      bindings.length >= 2
                        ? `${bindings.length} ${copy('PDF parts')}`
                        : (bindings[0]?.source_version_id ??
                            entry.source_version_id)
                          ? exhibitName(
                              (bindings[0]?.source_version_id ??
                                entry.source_version_id)!,
                            )
                          : copy('Unbound');
                    const statusLabel = st.hasAlt
                      ? copy('Ambiguous (multiple)')
                      : st.isUnbound
                        ? copy('Missing source')
                        : saved
                          ? copy('Confirmed')
                          : st.hasSug
                            ? copy('Suggested (unconfirmed)')
                            : copy('Bound (unconfirmed)');
                    const isSelected = row.key === resolvedActiveKey;
                    return (
                      <tr
                        key={row.key}
                        data-selected={isSelected ? 'true' : undefined}
                      >
                        <td>
                          <strong>
                            {entry.label} {entry.number}
                          </strong>
                        </td>
                        <td>{fileSummary}</td>
                        <td>{statusLabel}</td>
                        <td className="tabular-nums">
                          {row.entries.reduce(
                            (n, e) => n + (e.pages?.length ?? 0),
                            0,
                          )}
                        </td>
                        <td>
                          <Button
                            className="button-secondary button-compact"
                            aria-pressed={isSelected}
                            aria-controls={
                              isSelected ? 'active-inventory-editor' : undefined
                            }
                            aria-label={`${isSelected ? copy('Editing') : copy('Edit')} ${entry.label} ${entry.number}`}
                            onClick={(event) => {
                              if (row.key === resolvedActiveKey) return;
                              dirtyGuard.requestTransition(
                                () => {
                                  setActiveKey(row.key);
                                  setActiveAlternative(0);
                                },
                                {
                                  scope: 'finding',
                                  restoreFocus: event.currentTarget,
                                },
                              );
                            }}
                          >
                            {isSelected ? copy('Editing') : copy('Edit')}
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
          <section
            className="inventory-editor-pane"
            id="active-inventory-editor"
            ref={editorPane}
            tabIndex={-1}
            aria-labelledby="active-exhibit-heading"
          >
            <h2
              id="active-exhibit-heading"
              className="inventory-editor-heading"
            >
              {copy('Active exhibit')} ({activeIndices.length}{' '}
              {copy(activeIndices.length === 1 ? 'binding' : 'bindings')})
            </h2>
            <fieldset disabled={busy} aria-labelledby="active-exhibit-heading">
              {activeIndices.length > 1 && (
                <label>
                  {copy('Candidate binding')}
                  <select
                    value={activeBinding}
                    onChange={(event) => {
                      const next = Number(event.currentTarget.value);
                      dirtyGuard.requestTransition(
                        () => setActiveAlternative(next),
                        { scope: 'finding', restoreFocus: event.currentTarget },
                      );
                    }}
                  >
                    {activeIndices.map(({ entry, idx }, alternative) => (
                      <option key={idx} value={alternative}>
                        {alternative + 1}:{' '}
                        {entry.source_version_id
                          ? exhibitName(entry.source_version_id)
                          : entry.source_bindings?.length
                            ? entry.source_bindings
                                .map((part) =>
                                  exhibitName(part.source_version_id),
                                )
                                .join(' + ')
                            : copy('Unbound')}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {activeEntry && (
                <InventoryRowEditor
                  key={`${resolvedActiveKey}:${activeEntry.idx}:${editorEpoch}`}
                  entry={activeEntry.entry}
                  index={activeEntry.idx}
                  siblingCount={activeIndices.length}
                  exhibits={exhibits}
                  suggestion={candidateFor(activeEntry.entry)}
                  saved={saved}
                  exhibitName={exhibitName}
                  onUpdate={update}
                  canAddAlternative={entries.length < 512}
                  onAddAlternative={(sourceEntry) => {
                    dirtyGuard.requestTransition(
                      () => {
                        setDirty(true);
                        setSaved(false);
                        setEntries((current) => [
                          ...current,
                          {
                            label: sourceEntry.label,
                            number: sourceEntry.number,
                            source_version_id: null,
                            pages: [],
                          },
                        ]);
                        setActiveAlternative(activeIndices.length);
                      },
                      { scope: 'finding' },
                    );
                  }}
                  onRemoveAlternative={(removeIdx) => {
                    dirtyGuard.requestTransition(
                      () => {
                        setDirty(true);
                        setSaved(false);
                        setEntries((current) =>
                          current.filter((_, i) => i !== removeIdx),
                        );
                        setActiveAlternative(0);
                        setEditorEpoch((n) => n + 1);
                      },
                      { scope: 'finding' },
                    );
                  }}
                />
              )}
            </fieldset>
          </section>
        </div>
      )}
      <details className="inventory-exceptions-disclosure">
        <summary>
          {copy('Inventory detector misses and unsupported notation')} (
          {exceptions.length})
        </summary>
        <fieldset disabled={busy}>
          <legend className="sr-only">
            {copy('Inventory detector misses and unsupported notation')}
          </legend>
          <p>
            {copy(
              'Record exact text visible in the preserved inventory and your reason for review. This note is not a verified exhibit identity. Reconcile by correcting the inventory in a new preserved bundle.',
            )}
          </p>
          {exceptions.map((entry, index) => (
            <div key={index}>
              <p>
                {copy(entry.kind)}: {entry.citation} — {entry.rationale}{' '}
                {copy('(review needed)')}
              </p>
              <Button
                className="button-secondary button-compact"
                onClick={() => {
                  setExceptions((current) =>
                    current.filter((_, i) => i !== index),
                  );
                  setSaved(false);
                  setDirty(true);
                }}
              >
                {copy('Remove exception')} {index + 1}
              </Button>
            </div>
          ))}
          <label>
            {copy('Exception type')}
            <select
              value={exceptionKind}
              onChange={(event) =>
                setExceptionKind(
                  event.target.value as
                    'detector_miss' | 'unsupported_notation',
                )
              }
            >
              <option value="detector_miss">
                {copy('Inventory reference missed by detector')}
              </option>
              <option value="unsupported_notation">
                {copy('Unsupported inventory notation')}
              </option>
            </select>
          </label>
          <label>
            {copy('Exact inventory excerpt')}
            <input
              value={exceptionCitation}
              onChange={(event) => setExceptionCitation(event.target.value)}
              maxLength={200}
            />
          </label>
          <label>
            {copy('Reason for human review')}
            <input
              value={exceptionRationale}
              onChange={(event) => setExceptionRationale(event.target.value)}
              maxLength={500}
            />
          </label>
          <Button
            className="button-secondary button-compact"
            disabled={exceptions.length >= 64}
            onClick={() => {
              if (
                exceptionCitation.length < 3 ||
                exceptionRationale.length < 5 ||
                exceptions.some(
                  (e) =>
                    e.kind === exceptionKind &&
                    e.citation === exceptionCitation,
                )
              ) {
                setMessage(
                  copy(
                    'Provide an exact excerpt of at least three characters, a review reason of at least five characters and no duplicate exception.',
                  ),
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
                copy(
                  'Exception recorded locally; save confirmation to preserve it. Completeness is blocked.',
                ),
              );
              setExceptionCitation('');
              setExceptionRationale('');
            }}
          >
            {copy('Add review-needed exception')}
          </Button>
          {exceptionDraftPending && (
            <Button
              className="button-secondary button-compact"
              onClick={() => {
                setExceptionCitation('');
                setExceptionRationale('');
              }}
            >
              {copy('Discard unfinished exception')}
            </Button>
          )}
        </fieldset>
      </details>
      <div className="intake-sticky-bar inventory-footer-bar">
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
          {copy(
            'I reviewed the inventory and declare it complete for this preserved bundle. Pending review exceptions block this declaration.',
          )}
        </label>
        <div className="catalog-actions">
          <Button
            onClick={() => {
              void confirm();
            }}
            disabled={busy}
          >
            {busy
              ? copy('Saving confirmation…')
              : uncertain
                ? copy('Reconcile confirmation')
                : copy('Save inventory confirmation')}
          </Button>
          {consentPolicy ? (
            <section aria-label={t('lunaVerifyTitle')}>
              <p id={consentDescriptionId}>
                {t('lunaConsentDraftDisclosure')}{' '}
                <strong>{consentPolicy.destination}</strong>.{' '}
                {t('lunaConsentDraftScope')} {t('lunaConsentExpiryNote')}{' '}
                {t('lunaConsentNotRecalledHint')}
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
                {copy('Run explicit check')}
              </Button>
              {!saved && (
                <Button disabled={busy} onClick={() => void check(false, null)}>
                  {t('runImmediateUnconfirmedBtn')}
                </Button>
              )}
            </>
          )}
        </div>
      </div>
      {message && <Notice>{message}</Notice>}
    </>
  );
}
