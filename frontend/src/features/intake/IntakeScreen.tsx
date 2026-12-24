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
import { Button, Notice, UnsavedChanges } from '../../shared/ui';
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
  const { t } = useLocale();
  const session = useSessionController();
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [fileIssues, setFileIssues] = useState<IntakeFileIssue[]>([]);
  const [validCheckedFiles, setValidCheckedFiles] = useState<string[]>([]);
  const [selectedDraft, setSelectedDraft] = useState<File | null>(null);
  const [selectedInventory, setSelectedInventory] = useState<File | null>(null);
  const [selectedExhibits, setSelectedExhibits] = useState<File[]>([]);
  const [progressItems, setProgressItems] = useState<FileProgressItem[]>([]);
  const [receipt, setReceipt] = useState<IntakeView | null>(null);
  const abort = useRef<AbortController | null>(null);
  const lock = useRef(false);
  const preflightCache = useRef<Map<string, unknown>>(new Map());
  useEffect(() => () => abort.current?.abort(), []);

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

  return (
    <section className="intake">
      <UnsavedChanges dirty={dirty} />
      <nav className="catalog-actions">
        <Link to="/">{t('intakeBackMatters')}</Link>
        <Link to={`/matters/${caseId}`}>{t('intakeBackReports')}</Link>
      </nav>
      <h1>{t('intakeHeading')}</h1>
      <Notice>
        Development intake accepts one DOCX draft, one UTF-8 text inventory and{' '}
        {capacity.min_exhibits}–{capacity.max_exhibits} PDF exhibits (including
        scans). Policy {capacity.schema}: maximum{' '}
        {Math.floor(capacity.max_source_bytes / 1048576)} MiB per file,{' '}
        {capacity.max_intake_bytes.toLocaleString('en-GB')} bytes combined,{' '}
        {capacity.max_pdf_pages_per_source} physical pages per PDF and{' '}
        {capacity.max_total_dossier_pages} total dossier pages. Inventory:{' '}
        {Math.floor(capacity.max_inventory_bytes / 1048576)} MiB and{' '}
        {capacity.max_inventory_identities} distinct Stuk/Pièce identities.
        Preservation uploads each file individually with readback verification;
        it does not confirm inventory or verify claims.
      </Notice>
      <Notice>
        Signed development mode sends original document bytes and review/source
        metadata over HTTPS from this local application to configured Supabase
        Auth, private Storage and database services. This is not offline or
        zero-egress. The isolated OCR worker does not restrict the API or
        browser network paths. Do not upload confidential client files before
        the data owner has approved processing rights, location, retention,
        backups, access and contractual terms.
      </Notice>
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
      <Button
        disabled={busy || query.isFetching}
        onClick={() => {
          setReceipt(null);
          void query.refetch();
        }}
      >
        {t('intakeRefreshBtn')}
      </Button>
      {duplicateContent.length > 0 && (
        <Notice error>
          Duplicate exhibit content detected (identical SHA-256 across multiple
          uploaded PDFs):{' '}
          {duplicateContent.map((g) => g.filenames.join(' = ')).join('; ')}.
        </Notice>
      )}
      {data && data.sources.length > 0 && (
        <section aria-label="Registered original status">
          <h2>{t('intakeRegisteredHeading')}</h2>
          <Notice>
            Each original is registered, but registration alone does not prove
            that its bytes are preserved. Unknown includes missing or masked
            storage. A mismatch cannot be considered preserved. Processing is
            separate from source identity and may need OCR review.
            {data.total_pdf_pages != null && data.total_pdf_pages > 0
              ? ` Total PDF pages: ${data.total_pdf_pages} / ${data.max_total_dossier_pages ?? capacity.max_total_dossier_pages}.`
              : ''}
          </Notice>
          <ul className="matter-list">
            {data.sources.map((s) => (
              <li key={s.version_id}>
                <strong>{s.filename}</strong>
                <p>
                  {s.role} · registered · readback {s.readback ?? 'unknown'}
                  {' · '}processing {s.processing.replaceAll('_', ' ')}
                  {s.page_count != null ? ` · ${s.page_count} PDF pages` : ''}
                </p>
                {s.processing === 'partial' && (
                  <p>Some pages still require OCR or processing review.</p>
                )}
                {s.processing === 'unavailable' && (
                  <p>
                    Processing has not been established. Do not assume OCR
                    completed.
                  </p>
                )}
                <details>
                  <summary>Registered original provenance</summary>
                  <p>
                    Version <code>{s.version_id}</code>
                  </p>
                  <p>
                    SHA-256 <code>{s.sha256}</code>
                  </p>
                </details>
                <SourceRightsPanel
                  api={api}
                  caseId={caseId}
                  documentId={s.document_id}
                  versionId={s.version_id}
                  filename={s.filename}
                />
              </li>
            ))}
          </ul>
        </section>
      )}
      {data?.readback_complete && !query.isError ? (
        <>
          <Notice>
            All originals passed fresh authorized hash readback. Processing and
            inventory confirmation remain separate.
          </Notice>
          <Link to={`/matters/${caseId}/inventory`}>
            {t('intakeContinueInventory')}
          </Link>
        </>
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
                setSelectedExhibits(
                  Array.from(event.currentTarget.files ?? []),
                );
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
            <ul
              className="intake-progress-list"
              aria-label="Queued PDF exhibits"
            >
              {selectedExhibits.map((file, idx) => (
                <li key={`${file.name}:${idx}`} className="intake-progress-row">
                  <span>
                    <strong>{file.name}</strong> ({formatBytes(file.size)})
                  </span>
                  <Button
                    disabled={busy}
                    onClick={() => {
                      setSelectedExhibits((current) =>
                        current.filter((_, i) => i !== idx),
                      );
                      setDirty(true);
                    }}
                  >
                    Remove {file.name}
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <div className="catalog-actions">
            <Button type="submit" disabled={busy}>
              {busy ? t('intakePreservingBtn') : t('intakePreserveBtn')}
            </Button>
            {busy && (
              <Button onClick={() => abort.current?.abort()}>
                {t('intakeStopBtn')}
              </Button>
            )}
          </div>
        </form>
      )}
      {progressItems.length > 0 && (
        <section aria-label="Upload progress">
          <h2>
            Upload progress ({verifiedCount} / {progressItems.length})
          </h2>
          <progress
            className="intake-progress-bar"
            max={progressItems.length}
            value={verifiedCount}
          />
          <ul className="intake-progress-list">
            {progressItems.map((item) => (
              <li key={item.filename} className="intake-progress-row">
                <span>
                  <strong>{item.filename}</strong> ({item.role},{' '}
                  {formatBytes(item.byteLength)})
                </span>
                <span>
                  <code>{item.status}</code> — {item.detail}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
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
