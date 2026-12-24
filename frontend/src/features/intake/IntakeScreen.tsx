import { useIntakeCopy } from './intakeCopy';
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
  const copy = useIntakeCopy();
  const { caseId = '' } = useParams();
  if (
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(
      caseId,
    )
  )
    return <Notice error>{copy('This matter link is invalid.')}</Notice>;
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
  const copy = useIntakeCopy();
  const { t, locale } = useLocale();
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
  const [rightsUncertain, setRightsUncertain] = useState(false);
  const [pickingFiles, setPickingFiles] = useState(false);
  const pickingLock = useRef(false);
  const drawer = useRef<HTMLDivElement>(null);
  const rightsOpener = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (activeRightsVersionId && drawer.current) {
      drawer.current.scrollIntoView({ block: 'start' });
      drawer.current.focus({ preventScroll: true });
    }
  }, [activeRightsVersionId]);
  function closeRights() {
    setRightsSaving(false);
    setRightsUncertain(false);
    setActiveRightsVersionId(null);
    rightsOpener.current?.focus();
  }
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

  function issueText(issue: IntakeFileIssue | undefined) {
    if (!issue) return copy('Validation failed');
    if (locale === 'en') return issue.message;
    const knownCodes = new Set([
      'CAPACITY_SOURCE_COUNT',
      'CAPACITY_INTAKE_BYTES',
      'DUPLICATE_FILENAME',
      'EMPTY_FILE',
      'OVERSIZED_FILE',
      'FILENAME_INVALID',
      'MEDIA_TYPE_MISMATCH',
      'CORRUPT_OR_UNREADABLE',
      'DIGEST_MISMATCH',
    ]);
    return copy(
      knownCodes.has(issue.code)
        ? issue.code
        : 'File validation or preservation failed.',
    );
  }

  function invalidateSelection(role: string, names: string[]) {
    for (const key of preflightCache.current.keys()) {
      if (names.some((name) => key.startsWith(role + ':' + name + ':')))
        preflightCache.current.delete(key);
    }
    setProgressItems((current) =>
      current.filter((p) => p.role !== role || !names.includes(p.filename)),
    );
    setFileIssues((current) =>
      current.filter((p) => p.role !== role || !names.includes(p.filename)),
    );
    setValidCheckedFiles((current) =>
      current.filter((name) => !names.includes(name)),
    );
  }

  async function appendExhibits(incoming: File[]) {
    if (!incoming.length || pickingLock.current || lock.current) return;
    pickingLock.current = true;
    setPickingFiles(true);
    const epoch = session.getSnapshot().epoch;
    try {
      const byName = new Map(selectedExhibits.map((f) => [f.name, f]));
      const collisions: string[] = [];
      for (const file of incoming) {
        const previous = byName.get(file.name);
        if (!previous) {
          byName.set(file.name, file);
        } else if (
          previous.size !== file.size ||
          file.size > capacity.max_source_bytes
        ) {
          collisions.push(file.name);
        } else {
          const controller = new AbortController();
          const before = await hashFileSha256(previous, controller.signal);
          session.assert(epoch);
          const after = await hashFileSha256(file, controller.signal);
          session.assert(epoch);
          if (before.sha256 !== after.sha256) collisions.push(file.name);
        }
      }
      session.assert(epoch);
      const next = Array.from(byName.values());
      if (next.length !== selectedExhibits.length) {
        setSelectedExhibits(next);
        setDirty(true);
      }
      if (collisions.length) {
        setMessage(
          copy(
            'Different contents use the same filename: {names}. The earlier selection was kept. Remove it explicitly before adding the replacement.',
            { names: Array.from(new Set(collisions)).join(', ') },
          ),
        );
      }
    } catch {
      if (session.getSnapshot().epoch === epoch)
        setMessage(
          copy(
            'Could not compare the selected files. The earlier selection was kept.',
          ),
        );
    } finally {
      pickingLock.current = false;
      if (session.getSnapshot().epoch === epoch) setPickingFiles(false);
    }
  }

  async function runStagedUpload() {
    if (lock.current || pickingLock.current || rightsSaving) return;
    if (rightsUncertain) {
      setMessage(
        copy('Reconcile the uncertain rights update before changing sources.'),
      );
      return;
    }
    const form = document.getElementById(
      'intake-upload-form',
    ) as HTMLFormElement | null;
    const draft = selectedDraft;
    const inventory = selectedInventory;
    if (!draft || draft.size < 1) {
      setMessage(copy('Choose a DOCX draft before preserving originals.'));
      (form?.elements.namedItem('file-0') as HTMLElement | null)?.focus();
      return;
    }
    if (!inventory || inventory.size < 1) {
      setMessage(copy('Choose a UTF-8 inventory before preserving originals.'));
      (form?.elements.namedItem('file-1') as HTMLElement | null)?.focus();
      return;
    }
    if (selectedExhibits.length < capacity.min_exhibits) {
      setMessage(
        copy(
          'Choose between {min} and {max} PDF exhibits before preserving originals.',
          { min: capacity.min_exhibits, max: capacity.max_exhibits },
        ),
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
        copy(
          'No completed intake receipt was received. One or more files failed fail-closed intake validation; replace the rejected file(s) while keeping valid files selected.',
        ),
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
        detail: copy('Queued'),
      })),
    );
    setMessage(
      copy('Hashing {count} selected original(s) for manifest registration…', {
        count: selection.length,
      }),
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
        updateItem(item.file.name, {
          status: 'hashing',
          detail: copy('Hashing…'),
        });
        const { bytes, sha256 } = await hashFileSha256(
          item.file,
          control.signal,
        );
        session.assert(epoch);
        setMessage(
          copy('Checking {filename} before registration…', {
            filename: item.file.name,
          }),
        );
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
                  message: copy(
                    'File failed content checks. Replace it and retry.',
                  ),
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
          detail: copy('Ready'),
        });
      }

      setMessage(
        copy('Registering source manifest and checking prior readback…'),
      );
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
            detail: copy('Verified readback'),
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
            detail: copy('Waiting for processing rights'),
          });
          return;
        }
        updateItem(source.filename, {
          status: 'uploading',
          detail: copy('Uploading and verifying…'),
        });
        setMessage(
          copy('Preserving originals ({done} of {total} verified)…', {
            done: succeededNames.length,
            total: registered.sources.length,
          }),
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
              detail: copy('Waiting for processing rights'),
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
                  message: copy(
                    'File content changed after manifest registration.',
                  ),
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
                ? copy('Verified ({count} p.)', {
                    count: uploadReceipt.source.page_count,
                  })
                : copy('Verified readback'),
          });
          succeededNames.push(source.filename);
          setMessage(
            copy('Preserving originals ({done} of {total} verified)…', {
              done: succeededNames.length,
              total: registered.sources.length,
            }),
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
              detail: copy('Processing rights required'),
            });
            return;
          }
          anyFailed = true;
          if (uploadError instanceof ApiError && uploadError.status === 409) {
            preflightCache.current.delete(
              `${source.role}:${source.filename}:${source.sha256}:${source.byte_length}`,
            );
          }
          if (
            uploadError instanceof IntakeValidationError ||
            (uploadError instanceof ApiError &&
              uploadError.fileErrors.length > 0)
          ) {
            failedIssues.push(...uploadError.fileErrors);
            updateItem(source.filename, {
              status: 'failed',
              detail: issueText(uploadError.fileErrors[0]),
            });
          } else {
            updateItem(source.filename, {
              status: 'failed',
              detail:
                uploadError instanceof ApiError && uploadError.status === 409
                  ? copy(
                      'Re-register the same originals to refresh the manifest proof, then retry.',
                    )
                  : copy('Upload interrupted or rejected; retry to reconcile'),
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
              detail: copy('Waiting for processing rights'),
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
                  detail: copy('Waiting for processing rights'),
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
          copy(
            'Originals are reserved. Record processing and export rights for each registered source below, then submit again to preserve bytes and verify signed readback.',
          ),
        );
        return;
      }
      if (anyFailed || failedIssues.length > 0) {
        setFileIssues(failedIssues);
        setValidCheckedFiles(succeededNames);
        setMessage(
          copy(
            'No completed intake receipt was received. Verified files remain preserved; retry unverified uploads or replace rejected file(s).',
          ),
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
          copy(
            'Checking the saved originals again. No files are being uploaded.',
          ),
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
      setMessage(copy('Original preservation acknowledged by the backend.'));
    } catch (error) {
      if (session.getSnapshot().epoch === epoch) {
        if (
          error instanceof IntakeValidationError ||
          (error instanceof ApiError && error.fileErrors.length > 0)
        ) {
          setFileIssues(error.fileErrors);
          setValidCheckedFiles(error.validFiles);
          setMessage(
            copy(
              'No completed intake receipt was received. One or more files failed fail-closed intake validation; replace the rejected file(s) while keeping valid files selected.',
            ),
          );
        } else if (error instanceof IntakeReadbackTransient) {
          setMessage(
            copy(
              'No completed intake receipt was received. All file receipts were received, but the final check is temporarily unavailable. The bundle is not verified.',
            ),
          );
        } else {
          setMessage(
            control.signal.aborted
              ? copy(
                  'Transfer stopped. Already-verified files remain preserved. Refresh or resubmit to reconcile remaining originals.',
                )
              : copy(
                  'No completed intake receipt was received. Check file names, formats and limits. If transfer was interrupted, resubmit to reconcile remaining originals.',
                ),
          );
        }
      }
    } finally {
      lock.current = false;
      if (session.getSnapshot().epoch === epoch) setBusy(false);
    }
  }

  const activeRightsSource = query.isError
    ? undefined
    : data?.sources.find((s) => s.version_id === activeRightsVersionId);
  const sourceNeedle = sourceSearch.trim().toLocaleLowerCase();
  type LocalSelection = { file: File; role: FileProgressItem['role'] };
  const selected: LocalSelection[] = [
    ...(selectedDraft ? [{ file: selectedDraft, role: 'draft' as const }] : []),
    ...(selectedInventory
      ? [{ file: selectedInventory, role: 'inventory' as const }]
      : []),
    ...selectedExhibits.map((file) => ({ file, role: 'exhibit' as const })),
  ];
  type SourceRow = {
    key: string;
    filename: string;
    role: FileProgressItem['role'];
    source?: IntakeView['sources'][number];
    local?: LocalSelection;
    progress?: FileProgressItem;
  };
  const rows: SourceRow[] = (data?.sources ?? []).map((source) => ({
    key: `source:${source.version_id}`,
    filename: source.filename,
    role: source.role,
    source,
  }));
  for (const local of selected) {
    const progress = progressItems.find(
      (item) =>
        item.filename === local.file.name &&
        item.role === local.role &&
        item.byteLength === local.file.size,
    );
    // A selected original is joined to a registered version only after an exact
    // digest match obtained while hashing this selection. Filename alone proves nothing.
    const matching = progress?.sha256
      ? rows.find(
          (row) =>
            row.source?.sha256 === progress.sha256 &&
            row.filename === local.file.name &&
            row.role === local.role &&
            row.source?.byte_length === local.file.size,
        )
      : undefined;
    if (matching) {
      matching.local = local;
      if (progress) matching.progress = progress;
    } else {
      rows.push({
        key: `local:${local.role}:${local.file.name}`,
        filename: local.file.name,
        role: local.role,
        local,
        ...(progress ? { progress } : {}),
      });
    }
  }
  const visibleRows = rows.filter(
    (row) =>
      !sourceNeedle ||
      row.filename.toLocaleLowerCase().includes(sourceNeedle) ||
      row.role.toLocaleLowerCase().includes(sourceNeedle) ||
      copy(row.role).toLocaleLowerCase().includes(sourceNeedle),
  );
  function removeLocal(local: LocalSelection) {
    setMessage('');
    invalidateSelection(local.role, [local.file.name]);
    if (local.role === 'exhibit') {
      setSelectedExhibits((current) =>
        current.filter((file) => file !== local.file),
      );
    } else if (local.role === 'draft') {
      setSelectedDraft(null);
    } else {
      setSelectedInventory(null);
    }
    setDirty(true);
  }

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
          disabled={busy || pickingFiles || rightsSaving || query.isFetching}
          onClick={(event) => {
            if (rightsUncertain) {
              setMessage(
                copy(
                  'Reconcile the uncertain rights update before changing sources.',
                ),
              );
              return;
            }
            dirtyGuard.requestTransition(
              () => {
                closeRights();
                setReceipt(null);
                void query.refetch();
              },
              { scope: 'finding', restoreFocus: event.currentTarget },
            );
          }}
        >
          {t('intakeRefreshBtn')}
        </Button>
      </div>
      <Notice>
        {copy(
          'Development mode sends original document bytes over HTTPS to configured Supabase services (not offline, not zero-egress). Do not upload confidential client files without approved processing rights.',
        )}
      </Notice>
      <details className="intake-policy-disclosure small">
        <summary>
          {copy('Capacity & processing details')} ({capacity.schema})
        </summary>
        <p>
          {copy(
            'Accepts one DOCX draft, one UTF-8 text inventory and {min}–{max} PDF exhibits (including scans). Maximum {file} MiB per file, {bytes} bytes combined, {pages} physical pages per PDF and {total} total dossier pages. Inventory: {inventory} MiB and {identities} distinct Stuk/Pièce identities. Preservation uploads each file individually with readback verification; it does not confirm inventory or verify claims. The isolated OCR worker does not restrict API or browser network paths.',
            {
              min: capacity.min_exhibits,
              max: capacity.max_exhibits,
              file: Math.floor(capacity.max_source_bytes / 1048576),
              bytes: capacity.max_intake_bytes.toLocaleString(
                locale === 'fr' ? 'fr-BE' : locale === 'nl' ? 'nl-BE' : 'en-GB',
              ),
              pages: capacity.max_pdf_pages_per_source,
              total: capacity.max_total_dossier_pages,
              inventory: Math.floor(capacity.max_inventory_bytes / 1048576),
              identities: capacity.max_inventory_identities,
            },
          )}
        </p>
      </details>
      {query.isPending && (
        <Notice>{copy('Reading current source state…')}</Notice>
      )}
      {query.isError && receipt && (
        <Notice error>
          {copy(
            'The previous receipt is historical. Current authorization and source availability could not be refreshed; do not treat it as current proof.',
          )}
        </Notice>
      )}
      {query.isError && (
        <Notice error>
          {copy(
            'Current intake could not be read. Reconnect if needed, then refresh. To recover an interrupted transfer, reselect the exact originals; registration and readback reconcile their immutable identity.',
          )}
        </Notice>
      )}
      {duplicateContent.length > 0 && (
        <Notice error>
          {copy(
            'Duplicate exhibit content detected (identical SHA-256 across multiple uploaded PDFs):',
          )}{' '}
          {duplicateContent.map((g) => g.filenames.join(' = ')).join('; ')}.
        </Notice>
      )}
      {data?.readback_complete && !query.isError ? (
        <Notice>
          {copy(
            'All originals passed fresh authorized hash readback. Processing and inventory confirmation remain separate.',
          )}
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
            {copy('DOCX draft')}
            <input
              name="file-0"
              type="file"
              accept=".docx"
              disabled={busy || pickingFiles || rightsSaving}
              aria-describedby="intake-status"
              onChange={(event) => {
                if (selectedDraft)
                  invalidateSelection('draft', [selectedDraft.name]);
                setSelectedDraft(event.currentTarget.files?.[0] ?? null);
                setDirty(true);
              }}
            />
          </label>
          <label>
            {copy('UTF-8 inventory')}
            <input
              name="file-1"
              type="file"
              accept=".txt"
              disabled={busy || pickingFiles || rightsSaving}
              aria-describedby="intake-status"
              onChange={(event) => {
                if (selectedInventory)
                  invalidateSelection('inventory', [selectedInventory.name]);
                setSelectedInventory(event.currentTarget.files?.[0] ?? null);
                setDirty(true);
              }}
            />
          </label>
          <label>
            {copy('PDF exhibits ({min}–{max} files)', {
              min: capacity.min_exhibits,
              max: capacity.max_exhibits,
            })}
            <input
              name="exhibits"
              type="file"
              accept=".pdf"
              multiple
              disabled={busy || pickingFiles || rightsSaving}
              aria-describedby="intake-status"
              onChange={(event) => {
                const incoming = Array.from(event.currentTarget.files ?? []);
                event.currentTarget.value = '';
                void appendExhibits(incoming);
              }}
            />
          </label>
          <p className="small tabular-nums">
            {copy(
              'Selected: {count} / {max} PDF exhibit(s) · {bytes} / {limit} bytes combined',
              {
                count: selectedExhibits.length,
                max: capacity.max_exhibits,
                bytes: formatBytes(combinedBytes),
                limit: capacity.max_intake_bytes.toLocaleString(
                  locale === 'fr'
                    ? 'fr-BE'
                    : locale === 'nl'
                      ? 'nl-BE'
                      : 'en-GB',
                ),
              },
            )}
          </p>
          {(selectedExhibits.length > 0 && !busy) || busy ? (
            <div className="catalog-actions">
              {selectedExhibits.length > 0 && !busy && (
                <Button
                  className="button-secondary button-compact"
                  disabled={pickingFiles || rightsSaving}
                  onClick={() => {
                    invalidateSelection(
                      'exhibit',
                      selectedExhibits.map((file) => file.name),
                    );
                    setSelectedExhibits([]);
                    setDirty(true);
                  }}
                >
                  {copy('Clear PDF queue')}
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
      {rows.length > 0 && (
        <section
          aria-label={
            data?.sources.length
              ? copy('Registered original status')
              : copy('Selected originals')
          }
        >
          <div className="intake-table-toolbar">
            <h2>
              {data?.sources.length
                ? `${t('intakeRegisteredHeading')} (${data.sources.length})`
                : copy('Selected originals')}
            </h2>
            {rows.length > 6 && (
              <label className="matter-search-field">
                <span className="sr-only">
                  {copy('Filter registered originals')}
                </span>
                <input
                  type="search"
                  value={sourceSearch}
                  placeholder={copy('Filter originals…')}
                  onChange={(e) => setSourceSearch(e.target.value)}
                  maxLength={120}
                />
              </label>
            )}
          </div>
          {progressItems.length > 0 && (
            <section aria-label={copy('Upload progress')}>
              <h3 className="tabular-nums">
                {copy('Upload progress ({done} / {total})', {
                  done: verifiedCount,
                  total: progressItems.length,
                })}
              </h3>
              <progress
                className="intake-progress-bar"
                max={progressItems.length}
                value={verifiedCount}
              />
            </section>
          )}
          {activeRightsSource && (
            <div
              className="intake-rights-drawer"
              id="active-source-rights"
              ref={drawer}
              tabIndex={-1}
              role="region"
              aria-label={`${t('rightsToggleOpen')}: ${activeRightsSource.filename}`}
            >
              {rightsUncertain && (
                <Notice error>
                  {copy(
                    'Reconcile the uncertain rights update before changing sources.',
                  )}
                </Notice>
              )}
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
                onUncertainChange={setRightsUncertain}
                onClose={() => {
                  if (rightsUncertain) {
                    setMessage(
                      copy(
                        'Reconcile the uncertain rights update before changing sources.',
                      ),
                    );
                    return;
                  }
                  dirtyGuard.requestTransition(closeRights, {
                    scope: 'finding',
                    restoreFocus: rightsOpener.current,
                  });
                }}
              />
            </div>
          )}
          <div
            className="intake-table-scroll source-ledger-scroll"
            role="region"
            aria-label={copy('Source status list')}
            tabIndex={0}
          >
            <table className="intake-table source-unified-table">
              <thead>
                <tr>
                  <th>{copy('Filename')}</th>
                  <th>{copy('Role')}</th>
                  <th>{copy('Pages')}</th>
                  <th>{copy('Readback')}</th>
                  <th>{copy('Processing')}</th>
                  <th>{copy('Transfer')}</th>
                  <th>{copy('Provenance')}</th>
                  <th>{copy('Rights')}</th>
                </tr>
              </thead>
              <tbody>
                {visibleRows.map((row) => {
                  const source = row.source;
                  const isSelected =
                    source && activeRightsVersionId === source.version_id;
                  const currentProof = source && !query.isError;
                  return (
                    <tr
                      key={row.key}
                      data-selected={isSelected ? 'true' : undefined}
                    >
                      <td data-label={copy('Filename')}>
                        <strong>{row.filename}</strong>
                        {row.local && (
                          <div className="small">
                            {formatBytes(row.local.file.size)} ·{' '}
                            {source
                              ? copy('Selected original')
                              : copy('Local selection (unregistered)')}
                          </div>
                        )}
                        {source?.processing === 'partial' && (
                          <div className="small">
                            {copy('Some pages still require OCR review.')}
                          </div>
                        )}
                        {source?.processing === 'unavailable' && (
                          <div className="small">
                            {copy('Processing has not been established.')}
                          </div>
                        )}
                      </td>
                      <td data-label={copy('Role')}>{copy(row.role)}</td>
                      <td data-label={copy('Pages')} className="tabular-nums">
                        {source?.page_count ?? '—'}
                      </td>
                      <td data-label={copy('Readback')}>
                        {currentProof
                          ? copy(source.readback ?? 'unknown')
                          : source
                            ? copy('Historical only')
                            : copy('Not registered')}
                      </td>
                      <td data-label={copy('Processing')}>
                        {currentProof
                          ? copy(source.processing)
                          : copy('Not established')}
                      </td>
                      <td data-label={copy('Transfer')}>
                        {row.progress ? (
                          <span>
                            <span>{copy(row.progress.status)}</span> —{' '}
                            {row.progress.detail}
                          </span>
                        ) : row.local ? (
                          copy('Queued')
                        ) : (
                          '—'
                        )}
                        {row.local && !data?.readback_complete && (
                          <Button
                            className="button-secondary button-compact"
                            disabled={busy || pickingFiles || rightsSaving}
                            onClick={() => removeLocal(row.local!)}
                          >
                            {copy('Remove')} {row.filename}
                          </Button>
                        )}
                      </td>
                      <td data-label={copy('Provenance')}>
                        {source ? (
                          <details className="small">
                            <summary>SHA-256</summary>
                            <div>
                              {copy('Version')} <code>{source.version_id}</code>
                            </div>
                            <div>
                              SHA-256 <code>{source.sha256}</code>
                            </div>
                          </details>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td data-label={copy('Rights')}>
                        {source ? (
                          <Button
                            className="button-secondary button-compact source-rights-toggle"
                            disabled={rightsSaving || busy || query.isError}
                            aria-expanded={Boolean(isSelected)}
                            aria-controls={
                              isSelected ? 'active-source-rights' : undefined
                            }
                            aria-label={`${t('rightsToggleOpen')}: ${source.filename}`}
                            onClick={(event) => {
                              const target = event.currentTarget;
                              if (rightsUncertain) {
                                setMessage(
                                  copy(
                                    'Reconcile the uncertain rights update before changing sources.',
                                  ),
                                );
                                return;
                              }
                              dirtyGuard.requestTransition(
                                () => {
                                  if (isSelected) closeRights();
                                  else {
                                    rightsOpener.current = target;
                                    setRightsSaving(false);
                                    setActiveRightsVersionId(source.version_id);
                                  }
                                },
                                { scope: 'finding', restoreFocus: target },
                              );
                            }}
                          >
                            {t('rightsToggleOpen')}
                          </Button>
                        ) : (
                          copy('Not registered')
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <div
        className="intake-sticky-bar"
        role="region"
        aria-label={copy('Next action')}
      >
        {data?.readback_complete && !query.isError ? (
          <>
            <span className="small tabular-nums">
              {copy('{count} originals preserved', {
                count: data.sources.length,
              })}
              {data.total_pdf_pages != null && data.total_pdf_pages > 0
                ? ' · ' +
                  copy('Total PDF pages: {count} / {max}', {
                    count: data.total_pdf_pages,
                    max:
                      data.max_total_dossier_pages ??
                      capacity.max_total_dossier_pages,
                  })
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
              {copy('Selected: {count} / {max} PDFs · {bytes}', {
                count: selectedExhibits.length,
                max: capacity.max_exhibits,
                bytes: formatBytes(combinedBytes),
              })}
            </span>
            <Button
              type="submit"
              form="intake-upload-form"
              className="button-compact"
              disabled={busy || pickingFiles || rightsSaving}
            >
              {busy ? t('intakePreservingBtn') : t('intakePreserveBtn')}
            </Button>
          </>
        )}
      </div>
      <div id="intake-status">
        {message && <Notice error={fileIssues.length > 0}>{message}</Notice>}
        {fileIssues.length > 0 && (
          <section
            className="draft-context"
            aria-label={copy('Rejected intake files')}
          >
            <h2>
              {copy(
                progressItems.some((item) => item.status === 'verified') ||
                  data?.sources.some((source) => source.readback === 'verified')
                  ? 'Rejected files (already preserved originals remain separate)'
                  : 'Files rejected during preflight (no originals written)',
              )}
            </h2>
            <ul className="matter-list">
              {fileIssues.map((issue) => (
                <li key={`${issue.role}:${issue.filename}:${issue.code}`}>
                  <strong>{issue.filename}</strong> ({copy(issue.role)}) ·{' '}
                  <details className="small">
                    <summary>{copy('Technical details')}</summary>
                    <code>{issue.code}</code>
                  </details>{' '}
                  — {issue.message}
                </li>
              ))}
            </ul>
            {validCheckedFiles.length > 0 && (
              <p className="small">
                {copy(
                  'Valid files passed preflight and can be kept as selected:',
                )}{' '}
                {validCheckedFiles.join(', ')}.
              </p>
            )}
          </section>
        )}
      </div>
    </section>
  );
}
