import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router';
import {
  ApiClient,
  ApiError,
  IntakeReadbackTransient,
  parseIntake,
  parseSourceUploadReceipt,
} from '../../shared/api';
import type { IntakeView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSessionController } from '../../shared/session';
import {
  Button,
  DirtyGuardProvider,
  Notice,
  useDirtyGuard,
  useRegisterDirty,
} from '../../shared/ui';
import capacity from '../../shared/api/capacity-policy.json';
import {
  IntakeValidationError,
  buildSelection,
  formatBytes,
  hashFileSha256,
  validateSelectedFiles,
  type IntakeFileIssue,
  type ManifestSourceMetadata,
} from './files';
import { SourceRightsPanel } from './SourceRightsPanel';

const UPLOAD_CONCURRENCY = 6;

type PerFileStatus =
  | 'pending'
  | 'hashing'
  | 'ready'
  | 'uploading'
  | 'verified'
  | 'rights_required'
  | 'failed';

type FileProgressItem = {
  filename: string;
  role: 'draft' | 'inventory' | 'exhibit';
  byteLength: number;
  sha256: string | null;
  status: PerFileStatus;
  detail: string;
};

export function IntakeScreen({ api }: { api: ApiClient }) {
  const { caseId = '' } = useParams();
  if (
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(
      caseId,
    )
  )
    return <Notice error>This matter link is invalid.</Notice>;
  return <IntakeForm key={caseId} caseId={caseId} api={api} />;
}

function IntakeForm({ api, caseId }: { api: ApiClient; caseId: string }) {
  return (
    <DirtyGuardProvider>
      <IntakeFormBody api={api} caseId={caseId} />
    </DirtyGuardProvider>
  );
}

function IntakeFormBody({ api, caseId }: { api: ApiClient; caseId: string }) {
  const { t } = useLocale();
  const session = useSessionController();
  const dirtyGuard = useDirtyGuard();
  const [dirty, setDirty] = useState(false);
  useRegisterDirty('intake-upload-selection', dirty, 'page');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [fileIssues, setFileIssues] = useState<IntakeFileIssue[]>([]);
  const [validCheckedFiles, setValidCheckedFiles] = useState<string[]>([]);
  const [selectedDraft, setSelectedDraft] = useState<File | null>(null);
  const [selectedInventory, setSelectedInventory] = useState<File | null>(null);
  const [selectedExhibits, setSelectedExhibits] = useState<File[]>([]);
  const [progressItems, setProgressItems] = useState<FileProgressItem[]>([]);
  const [receipt, setReceipt] = useState<IntakeView | null>(null);
  const [sourceSearch, setSourceSearch] = useState('');
  const [activeRightsVersionId, setActiveRightsVersionId] = useState<
    string | null
  >(null);
  const [rightsSaving, setRightsSaving] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const lock = useRef(false);
  const preflightCache = useRef<Map<string, unknown>>(new Map());
  useEffect(() => {
    const holder = abort;
    return () => {
      holder.current?.abort();
    };
  }, []);

  const query = useQuery({
    queryKey: ['intake', caseId],
    queryFn: async ({ signal }) =>
      parseIntake(
        await api.get(`/v2/workspace/intake/matters/${caseId}`, signal),
        caseId,
      ),
  });
  const data = receipt ?? (query.isError ? undefined : query.data);
  const combinedBytes =
    (selectedDraft?.size ?? 0) +
    (selectedInventory?.size ?? 0) +
    selectedExhibits.reduce((sum, f) => sum + f.size, 0);
  const duplicateContent =
    data?.matching?.duplicate_exhibits?.duplicate_content ?? [];
  const verifiedCount = progressItems.filter(
    (item) => item.status === 'verified',
  ).length;

  function updateItem(filename: string, patch: Partial<FileProgressItem>) {
    setProgressItems((current) =>
      current.map((item) =>
        item.filename === filename ? { ...item, ...patch } : item,
      ),
    );
  }

  async function runStagedUpload() {
    if (lock.current) return;
    const form = document.getElementById(
      'intake-upload-form',
    ) as HTMLFormElement | null;
    const draft = selectedDraft;
    const inventory = selectedInventory;
    if (!draft || draft.size < 1) {
      setMessage('Choose a DOCX draft before preserving originals.');
      (form?.elements.namedItem('file-0') as HTMLElement | null)?.focus();
      return;
    }
    if (!inventory || inventory.size < 1) {
      setMessage('Choose a UTF-8 inventory before preserving originals.');
      (form?.elements.namedItem('file-1') as HTMLElement | null)?.focus();
      return;
    }
    if (selectedExhibits.length < capacity.min_exhibits) {
      setMessage(
        `Choose between ${capacity.min_exhibits} and ${capacity.max_exhibits} PDF exhibits before preserving originals.`,
      );
      (form?.elements.namedItem('exhibits') as HTMLElement | null)?.focus();
      return;
    }
    const selection = buildSelection(draft, inventory, selectedExhibits);
    const { fileErrors, validFiles } = validateSelectedFiles(selection);
    if (fileErrors.length > 0) {
      setFileIssues(fileErrors);
      setValidCheckedFiles(validFiles);
      setMessage(
        'No completed intake receipt was received. One or more files failed fail-closed intake validation; replace the rejected file(s) while keeping valid files selected.',
      );
      return;
    }

    const control = new AbortController();
    abort.current = control;
    lock.current = true;
    setBusy(true);
    setFileIssues([]);
    setValidCheckedFiles([]);
    setProgressItems(
      selection.map((item) => ({
        filename: item.file.name,
        role: item.role,
        byteLength: item.file.size,
        sha256: null,
        status: 'pending',
        detail: 'Queued',
      })),
    );
    setMessage(
      `Hashing ${selection.length} selected original(s) for manifest registration…`,
    );
    const epoch = session.getSnapshot().epoch;
    try {
      const checks: unknown[] = [];
      const manifestItems: ManifestSourceMetadata[] = [];
      const filesByName = new Map<
        string,
        { file: File; sha256: string; mediaType: string; role: string }
      >();
      for (const item of selection) {
        updateItem(item.file.name, { status: 'hashing', detail: 'Hashing…' });
        const { bytes, sha256 } = await hashFileSha256(
          item.file,
          control.signal,
        );
        session.assert(epoch);
        setMessage(`Checking ${item.file.name} before registration…`);
        const preflightKey = `${item.role}:${item.file.name}:${sha256}:${item.file.size}`;
        const cachedReceipt = preflightCache.current.get(preflightKey);
        if (cachedReceipt !== undefined) {
          checks.push(cachedReceipt);
        } else {
          try {
            const receiptResult = await api.uploadSourceBytes(
              `/v2/workspace/intake/matters/${caseId}/preflight/${item.role}`,
              bytes,
              { sha256, mediaType: item.media_type },
              control.signal,
            );
            preflightCache.current.set(preflightKey, receiptResult);
            checks.push(receiptResult);
          } catch (error) {
            if (!(error instanceof ApiError) || error.status !== 422)
              throw error;
            throw new IntakeValidationError(
              'File failed preflight.',
              [
                {
                  filename: item.file.name,
                  role: item.role,
                  code: 'CORRUPT_OR_UNREADABLE',
                  message: 'File failed content checks. Replace it and retry.',
                },
              ],
              manifestItems.map((file) => file.filename),
            );
          }
        }
        session.assert(epoch);
        manifestItems.push({
          role: item.role,
          filename: item.file.name,
          media_type: item.media_type,
          byte_length: item.file.size,
          sha256,
        });
        filesByName.set(item.file.name, {
          file: item.file,
          sha256,
          mediaType: item.media_type,
          role: item.role,
        });
        updateItem(item.file.name, {
          status: 'ready',
          sha256,
          detail: 'Ready',
        });
      }

      setMessage('Registering source manifest and checking prior readback…');
      const registered = parseIntake(
        await api.post(
          `/v2/workspace/intake/matters/${caseId}/manifests`,
          { request_id: crypto.randomUUID(), files: manifestItems, checks },
          control.signal,
        ),
        caseId,
      );
      session.assert(epoch);
      // A server-side readback must refer to the local bytes actually selected,
      // including when reconciling an already-uploaded source on a partial retry.
      if (
        registered.sources.length !== filesByName.size ||
        registered.sources.some((source) => {
          const local = filesByName.get(source.filename);
          return (
            !local ||
            local.sha256 !== source.sha256 ||
            local.file.size !== source.byte_length ||
            local.mediaType !== source.media_type ||
            local.role !== source.role
          );
        })
      )
        throw Error('Registered source binding changed');
      // Registration is evidence for individual rows, not the final fresh GET.
      setReceipt({ ...registered, readback_complete: false });

      const pageProofs = registered.capacity_proof ?? undefined;

      let rightsBlocked = false;
      let anyFailed = false;
      const failedIssues: IntakeFileIssue[] = [];
      const succeededNames: string[] = [];

      const pendingSources: typeof registered.sources = [];
      for (const source of registered.sources) {
        if (source.readback === 'verified') {
          updateItem(source.filename, {
            status: 'verified',
            sha256: source.sha256,
            detail: 'Verified readback',
          });
          succeededNames.push(source.filename);
          continue;
        }
        if (filesByName.has(source.filename)) {
          pendingSources.push(source);
        }
      }

      const uploadOne = async (
        source: (typeof registered.sources)[number],
      ): Promise<void> => {
        const local = filesByName.get(source.filename);
        if (!local) return;
        if (rightsBlocked) {
          updateItem(source.filename, {
            status: 'rights_required',
            detail: 'Waiting for processing rights',
          });
          return;
        }
        updateItem(source.filename, {
          status: 'uploading',
          detail: 'Uploading and verifying…',
        });
        setMessage(
          `Preserving originals (${succeededNames.length} of ${registered.sources.length} verified)…`,
        );
        try {
          const { bytes, sha256 } = await hashFileSha256(
            local.file,
            control.signal,
          );
          session.assert(epoch);
          control.signal.throwIfAborted();
          if (rightsBlocked) {
            updateItem(source.filename, {
              status: 'rights_required',
              detail: 'Waiting for processing rights',
            });
            return;
          }
          if (sha256 !== source.sha256) {
            throw new IntakeValidationError(
              'Selected file changed during upload.',
              [
                {
                  filename: source.filename,
                  role: source.role,
                  code: 'DIGEST_MISMATCH',
                  message: 'File content changed after manifest registration.',
                },
              ],
              succeededNames,
            );
          }
          const uploadReceipt = parseSourceUploadReceipt(
            await api.uploadSourceBytes(
              `/v2/workspace/intake/matters/${caseId}/sources/${source.document_id}/${source.version_id}/bytes`,
              bytes,
              {
                sha256,
                mediaType: source.media_type,
                ...(source.role === 'exhibit' && pageProofs
                  ? { pageProofs }
                  : {}),
              },
              control.signal,
            ),
            caseId,
            source,
          );
          session.assert(epoch);
          updateItem(source.filename, {
            status: 'verified',
            sha256: uploadReceipt.source.sha256,
            detail:
              uploadReceipt.source.page_count != null
                ? `Verified (${uploadReceipt.source.page_count} p.)`
                : 'Verified readback',
          });
          succeededNames.push(source.filename);
          setMessage(
            `Preserving originals (${succeededNames.length} of ${registered.sources.length} verified)…`,
          );
        } catch (uploadError) {
          session.assert(epoch);
          if (
            uploadError instanceof ApiError &&
            (uploadError.status === 403 || uploadError.status === 404)
          ) {
            rightsBlocked = true;
            updateItem(source.filename, {
              status: 'rights_required',
              detail: 'Processing rights required',
            });
            return;
          }
          anyFailed = true;
          if (
            uploadError instanceof IntakeValidationError ||
            (uploadError instanceof ApiError &&
              uploadError.fileErrors.length > 0)
          ) {
            failedIssues.push(...uploadError.fileErrors);
            updateItem(source.filename, {
              status: 'failed',
              detail: uploadError.fileErrors[0]?.message ?? 'Validation failed',
            });
          } else {
            updateItem(source.filename, {
              status: 'failed',
              detail:
                uploadError instanceof ApiError && uploadError.status === 409
                  ? 'Re-register the same originals to refresh the manifest proof, then retry.'
                  : 'Upload interrupted or rejected; retry to reconcile',
            });
          }
        }
      };

      if (pendingSources.length > 0) {
        // Probe the first unverified original alone so rights-enforced Click #1
        // short-circuits after 1 request instead of issuing N 403/404 calls.
        await uploadOne(pendingSources[0]!);
        const remaining = pendingSources.slice(1);
        if (rightsBlocked) {
          for (const source of remaining) {
            updateItem(source.filename, {
              status: 'rights_required',
              detail: 'Waiting for processing rights',
            });
          }
        } else if (remaining.length > 0) {
          let nextIndex = 0;
          const workerCount = Math.min(UPLOAD_CONCURRENCY, remaining.length);
          const workers = Array.from({ length: workerCount }, async () => {
            while (nextIndex < remaining.length && !control.signal.aborted) {
              const source = remaining[nextIndex++]!;
              if (rightsBlocked) {
                updateItem(source.filename, {
                  status: 'rights_required',
                  detail: 'Waiting for processing rights',
                });
                continue;
              }
              await uploadOne(source);
            }
          });
          // Wait for *all* started work before unlocking the form, including on logout.
          const settled = await Promise.allSettled(workers);
          const failure = settled.find((r) => r.status === 'rejected');
          if (failure?.status === 'rejected') throw failure.reason;
          session.assert(epoch);
          control.signal.throwIfAborted();
        }
      }

      if (rightsBlocked) {
        setReceipt(registered);
        setFileIssues([]);
        setValidCheckedFiles(succeededNames);
        setMessage(
          'Originals are reserved. Record processing and export rights for each registered source below, then submit again to preserve bytes and verify signed readback.',
        );
        return;
      }
      if (anyFailed || failedIssues.length > 0) {
        setFileIssues(failedIssues);
        setValidCheckedFiles(succeededNames);
        setMessage(
          'No completed intake receipt was received. Verified files remain preserved; retry unverified uploads or replace rejected file(s).',
        );
        return;
      }

      const readFinal = async () => {
        session.assert(epoch);
        control.signal.throwIfAborted();
        return parseIntake(
          await api.get(
            `/v2/workspace/intake/matters/${caseId}`,
            control.signal,
          ),
          caseId,
          registered.sources,
        );
      };
      // Only the final signed GET is safe to repeat here. No registration,
      // upload, rights mutation or client-side receipt promotion on this path.
      let finalView: IntakeView;
      try {
        finalView = await readFinal();
      } catch (error) {
        if (!(error instanceof IntakeReadbackTransient)) throw error;
        setMessage(
          'Checking the saved originals again. No files are being uploaded.',
        );
        finalView = await readFinal();
      }
      session.assert(epoch);
      if (!finalView.readback_complete) {
        throw Error('No complete readback receipt');
      }
      setDirty(false);
      setReceipt(finalView);
      setFileIssues([]);
      setValidCheckedFiles([]);
      setMessage('Original preservation acknowledged by the backend.');
    } catch (error) {
      if (session.getSnapshot().epoch === epoch) {
        if (
          error instanceof IntakeValidationError ||
          (error instanceof ApiError && error.fileErrors.length > 0)
        ) {
          setFileIssues(error.fileErrors);
          setValidCheckedFiles(error.validFiles);
          setMessage(
            'No completed intake receipt was received. One or more files failed fail-closed intake validation; replace the rejected file(s) while keeping valid files selected.',
          );
        } else if (error instanceof IntakeReadbackTransient) {
          setMessage(
            'No completed intake receipt was received. All file receipts were received, but the final check is temporarily unavailable. The bundle is not verified.',
          );
        } else {
          setMessage(
            control.signal.aborted
              ? 'Transfer stopped. Already-verified files remain preserved. Refresh or resubmit to reconcile remaining originals.'
              : 'No completed intake receipt was received. Check file names, formats and limits. If transfer was interrupted, resubmit to reconcile remaining originals.',
          );
        }
      }
    } finally {
      lock.current = false;
      if (session.getSnapshot().epoch === epoch) setBusy(false);
    }
  }

  const activeRightsSource = data?.sources.find(
    (s) => s.version_id === activeRightsVersionId,
  );
  const sourceNeedle = sourceSearch.trim().toLocaleLowerCase();
  const visibleSources = data
    ? sourceNeedle
      ? data.sources.filter(
          (s) =>
            s.filename.toLocaleLowerCase().includes(sourceNeedle) ||
            s.role.toLocaleLowerCase().includes(sourceNeedle),
        )
      : data.sources
    : [];

  return (
    <section className="intake">
      <nav className="catalog-actions">
        <Link to="/">{t('intakeBackMatters')}</Link>
        <Link to={`/matters/${caseId}`}>{t('intakeBackReports')}</Link>
      </nav>
      <div className="intake-header-bar">
        <h1>{t('intakeHeading')}</h1>
        <Button
          className="button-secondary button-compact"
          disabled={busy || query.isFetching}
          onClick={() => {
            setReceipt(null);
            void query.refetch();
          }}
        >
          {t('intakeRefreshBtn')}
        </Button>
      </div>
      <Notice>
        Development mode sends original document bytes over HTTPS to configured
        Supabase services (not offline, not zero-egress). Do not upload
        confidential client files without approved processing rights.
      </Notice>
      <details className="intake-policy-disclosure small">
        <summary>Capacity &amp; processing details ({capacity.schema})</summary>
        <p>
          Accepts one DOCX draft, one UTF-8 text inventory and{' '}
          {capacity.min_exhibits}–{capacity.max_exhibits} PDF exhibits
          (including scans). Maximum{' '}
          {Math.floor(capacity.max_source_bytes / 1048576)} MiB per file,{' '}
          {capacity.max_intake_bytes.toLocaleString('en-GB')} bytes combined,{' '}
          {capacity.max_pdf_pages_per_source} physical pages per PDF and{' '}
          {capacity.max_total_dossier_pages} total dossier pages. Inventory:{' '}
          {Math.floor(capacity.max_inventory_bytes / 1048576)} MiB and{' '}
          {capacity.max_inventory_identities} distinct Stuk/Pièce identities.
          Preservation uploads each file individually with readback
          verification; it does not confirm inventory or verify claims. The
          isolated OCR worker does not restrict API or browser network paths.
        </p>
      </details>
      {query.isPending && <Notice>Reading current source state…</Notice>}
      {query.isError && receipt && (
        <Notice error>
          The previous receipt is historical. Current authorization and source
          availability could not be refreshed; do not treat it as current proof.
        </Notice>
      )}
      {query.isError && (
        <Notice error>
          Current intake could not be read. Reconnect if needed, then refresh.
          To recover an interrupted transfer, reselect the exact originals;
          registration and readback reconcile their immutable identity.
        </Notice>
      )}
      {duplicateContent.length > 0 && (
        <Notice error>
          Duplicate exhibit content detected (identical SHA-256 across multiple
          uploaded PDFs):{' '}
          {duplicateContent.map((g) => g.filenames.join(' = ')).join('; ')}.
        </Notice>
      )}
      {data && data.sources.length > 0 && (
        <section aria-label="Registered original status">
          <div className="intake-table-toolbar">
            <h2>
              {t('intakeRegisteredHeading')} ({data.sources.length})
            </h2>
            {data.sources.length > 6 && (
              <label className="matter-search-field">
                <span className="sr-only">Filter registered originals</span>
                <input
                  type="search"
                  value={sourceSearch}
                  placeholder="Filter originals…"
                  onChange={(e) => setSourceSearch(e.target.value)}
                  maxLength={120}
                />
              </label>
            )}
          </div>
          {activeRightsSource && (
            <div className="intake-rights-drawer">
              <SourceRightsPanel
                key={activeRightsSource.version_id}
                api={api}
                caseId={caseId}
                documentId={activeRightsSource.document_id}
                versionId={activeRightsSource.version_id}
                filename={activeRightsSource.filename}
                defaultOpen
                hideToggle
                onSavingChange={setRightsSaving}
                onClose={() => {
                  dirtyGuard.requestTransition(
                    () => {
                      setRightsSaving(false);
                      setActiveRightsVersionId(null);
                    },
                    { scope: 'finding' },
                  );
                }}
              />
            </div>
          )}
          <div className="intake-table-scroll">
            <table className="intake-table">
              <thead>
                <tr>
                  <th>Filename</th>
                  <th>Role</th>
                  <th>Pages</th>
                  <th>Readback</th>
                  <th>Processing</th>
                  <th>Provenance</th>
                  <th>Rights</th>
                </tr>
              </thead>
              <tbody>
                {visibleSources.map((s) => (
                  <tr key={s.version_id}>
                    <td>
                      <strong>{s.filename}</strong>
                      {s.processing === 'partial' && (
                        <div className="small">
                          Some pages still require OCR review.
                        </div>
                      )}
                      {s.processing === 'unavailable' && (
                        <div className="small">
                          Processing has not been established.
                        </div>
                      )}
                    </td>
                    <td>{s.role}</td>
                    <td className="tabular-nums">
                      {s.page_count != null ? s.page_count : '—'}
                    </td>
                    <td>{s.readback ?? 'unknown'}</td>
                    <td>{s.processing.replaceAll('_', ' ')}</td>
                    <td>
                      <details className="small">
                        <summary>SHA-256</summary>
                        <div>
                          Version <code>{s.version_id}</code>
                        </div>
                        <div>
                          SHA-256 <code>{s.sha256}</code>
                        </div>
                      </details>
                    </td>
                    <td>
                      <Button
                        className="button-secondary button-compact source-rights-toggle"
                        disabled={rightsSaving}
                        aria-expanded={activeRightsVersionId === s.version_id}
                        aria-label={`${t('rightsToggleOpen')}: ${s.filename}`}
                        onClick={(event) => {
                          const target = event.currentTarget;
                          if (activeRightsVersionId === s.version_id) {
                            dirtyGuard.requestTransition(
                              () => setActiveRightsVersionId(null),
                              { scope: 'finding', restoreFocus: target },
                            );
                            return;
                          }
                          dirtyGuard.requestTransition(
                            () => {
                              setRightsSaving(false);
                              setActiveRightsVersionId(s.version_id);
                            },
                            { scope: 'finding', restoreFocus: target },
                          );
                        }}
                      >
                        {t('rightsToggleOpen')}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {data?.readback_complete && !query.isError ? (
        <Notice>
          All originals passed fresh authorized hash readback. Processing and
          inventory confirmation remain separate.
        </Notice>
      ) : (
        <form
          id="intake-upload-form"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            void runStagedUpload();
          }}
        >
          <label>
            DOCX draft
            <input
              name="file-0"
              type="file"
              accept=".docx"
              disabled={busy}
              aria-describedby="intake-status"
              onChange={(event) => {
                setSelectedDraft(event.currentTarget.files?.[0] ?? null);
                setDirty(true);
              }}
            />
          </label>
          <label>
            UTF-8 inventory
            <input
              name="file-1"
              type="file"
              accept=".txt"
              disabled={busy}
              aria-describedby="intake-status"
              onChange={(event) => {
                setSelectedInventory(event.currentTarget.files?.[0] ?? null);
                setDirty(true);
              }}
            />
          </label>
          <label>
            PDF exhibits ({capacity.min_exhibits}–{capacity.max_exhibits} files)
            <input
              name="exhibits"
              type="file"
              accept=".pdf"
              multiple
              disabled={busy}
              aria-describedby="intake-status"
              onChange={(event) => {
                const incoming = Array.from(event.currentTarget.files ?? []);
                if (incoming.length === 0) return;
                setSelectedExhibits((current) => {
                  const byName = new Map(current.map((f) => [f.name, f]));
                  for (const file of incoming) {
                    byName.set(file.name, file);
                  }
                  return Array.from(byName.values());
                });
                event.currentTarget.value = '';
                setDirty(true);
              }}
            />
          </label>
          <p className="small tabular-nums">
            Selected: {selectedExhibits.length} / {capacity.max_exhibits} PDF
            exhibit(s) · {formatBytes(combinedBytes)} /{' '}
            {capacity.max_intake_bytes.toLocaleString('en-GB')} bytes combined
          </p>
          {selectedExhibits.length > 0 && (
            <div className="intake-table-scroll">
              <table className="intake-table" aria-label="Queued PDF exhibits">
                <thead>
                  <tr>
                    <th>Filename</th>
                    <th>Size</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {selectedExhibits.map((file, idx) => {
                    const prog = progressItems.find(
                      (p) => p.filename === file.name,
                    );
                    return (
                      <tr key={`${file.name}:${idx}`}>
                        <td>
                          <strong>{file.name}</strong>
                        </td>
                        <td className="tabular-nums">
                          {formatBytes(file.size)}
                        </td>
                        <td>
                          {prog ? (
                            <span>
                              <code>{prog.status}</code> — {prog.detail}
                            </span>
                          ) : (
                            'Queued'
                          )}
                        </td>
                        <td>
                          <Button
                            className="button-secondary button-compact"
                            disabled={busy}
                            onClick={() => {
                              setSelectedExhibits((current) =>
                                current.filter((_, i) => i !== idx),
                              );
                              setProgressItems((prev) =>
                                prev.filter(
                                  (item) => item.filename !== file.name,
                                ),
                              );
                              setFileIssues((prev) =>
                                prev.filter(
                                  (item) => item.filename !== file.name,
                                ),
                              );
                              setDirty(true);
                            }}
                          >
                            Remove {file.name}
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          {(selectedExhibits.length > 0 && !busy) || busy ? (
            <div className="catalog-actions">
              {selectedExhibits.length > 0 && !busy && (
                <Button
                  className="button-secondary button-compact"
                  onClick={() => {
                    setSelectedExhibits([]);
                    setDirty(true);
                  }}
                >
                  Clear PDF queue
                </Button>
              )}
              {busy && (
                <Button onClick={() => abort.current?.abort()}>
                  {t('intakeStopBtn')}
                </Button>
              )}
            </div>
          ) : null}
        </form>
      )}
      {progressItems.length > 0 && (
        <section aria-label="Upload progress">
          <h2 className="tabular-nums">
            Upload progress ({verifiedCount} / {progressItems.length})
          </h2>
          <progress
            className="intake-progress-bar"
            max={progressItems.length}
            value={verifiedCount}
          />
          <ul className="matter-list intake-progress-list">
            {progressItems.map((item) => (
              <li key={`${item.role}:${item.filename}`}>
                <strong>{item.filename}</strong> ({item.role}) ·{' '}
                <code>{item.status}</code> — {item.detail}
              </li>
            ))}
          </ul>
        </section>
      )}
      <div className="intake-sticky-bar" role="region" aria-label="Next action">
        {data?.readback_complete && !query.isError ? (
          <>
            <span className="small tabular-nums">
              {data.sources.length} originals preserved
              {data.total_pdf_pages != null && data.total_pdf_pages > 0
                ? ` · Total PDF pages: ${data.total_pdf_pages} / ${data.max_total_dossier_pages ?? capacity.max_total_dossier_pages}`
                : ''}
            </span>
            <Link
              className="button button-compact"
              to={`/matters/${caseId}/inventory`}
            >
              {t('intakeContinueInventory')}
            </Link>
          </>
        ) : (
          <>
            <span className="small tabular-nums">
              Selected: {selectedExhibits.length} / {capacity.max_exhibits} PDFs
              · {formatBytes(combinedBytes)}
            </span>
            <Button
              type="submit"
              form="intake-upload-form"
              className="button-compact"
              disabled={busy}
            >
              {busy ? t('intakePreservingBtn') : t('intakePreserveBtn')}
            </Button>
          </>
        )}
      </div>
      <div id="intake-status">
        {message && <Notice error={fileIssues.length > 0}>{message}</Notice>}
        {fileIssues.length > 0 && (
          <section className="draft-context" aria-label="Rejected intake files">
            <h2>Files rejected during preflight (no originals written)</h2>
            <ul className="matter-list">
              {fileIssues.map((issue) => (
                <li key={`${issue.role}:${issue.filename}:${issue.code}`}>
                  <strong>{issue.filename}</strong> ({issue.role}) ·{' '}
                  <code>{issue.code}</code> — {issue.message}
                </li>
              ))}
            </ul>
            {validCheckedFiles.length > 0 && (
              <p className="small">
                Valid files passed preflight and can be kept as selected:{' '}
                {validCheckedFiles.join(', ')}.
              </p>
            )}
          </section>
        )}
      </div>
    </section>
  );
}
