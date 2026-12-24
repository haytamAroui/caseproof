import { useIntakeCopy } from './intakeCopy';
import { useEffect, useId, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ApiClient,
  ApiError,
  ContractError,
  assertSourceRightsCommand,
  parseSourceRights,
  parseSourceRightsReceipt,
  sourceRightsPath,
} from '../../shared/api';
import type {
  SourceRightsProjection,
  SourceRightsView,
  SourceRightsWriteReceipt,
} from '../../shared/api';
import { hasForbiddenReferenceChar } from '../../shared/api/sourceRights';
import { useLocale } from '../../shared/i18n';
import { useSessionController } from '../../shared/session';
import {
  Button,
  IconTone,
  Notice,
  UnsavedChanges,
  useRegisterDirty,
  useDirtyGuard,
} from '../../shared/ui';

type SourceRightsPanelProps = {
  api: ApiClient;
  caseId: string;
  documentId: string;
  versionId: string;
  filename: string;
  /** Controlled mode used by the single-drawer Intake table (M2.1). */
  defaultOpen?: boolean;
  hideToggle?: boolean;
  onClose?: () => void;
  onDirtyStateChange?: (dirty: boolean) => void;
  onSavingChange?: (saving: boolean) => void;
  onUncertainChange?: (uncertain: boolean) => void;
};

type WritePhase = 'idle' | 'saving' | 'unknown';

type PendingRequest = {
  requestId: string;
  fingerprint: string;
};

type LastReceipt = {
  policyVersion: number;
  currentVersion: number;
  replay: boolean;
};

function commandFingerprint(params: {
  expectedVersion: number;
  authorizationReference: string | null;
  process: boolean;
  allowExport: boolean;
  indexForSearch: boolean;
  useAcrossMatters: boolean;
}): string {
  return JSON.stringify([
    params.expectedVersion,
    params.authorizationReference,
    params.process,
    params.allowExport,
    params.indexForSearch,
    params.useAcrossMatters,
  ]);
}

function formatRecordedAt(iso: string, locale: 'fr' | 'nl' | 'en'): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  const tag = locale === 'fr' ? 'fr-BE' : locale === 'nl' ? 'nl-BE' : 'en-GB';
  return new Intl.DateTimeFormat(tag, {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'Europe/Brussels',
  }).format(parsed);
}

export function SourceRightsPanel({
  api,
  caseId,
  documentId,
  versionId,
  filename,
  defaultOpen = false,
  hideToggle = false,
  onClose,
  onDirtyStateChange,
  onSavingChange,
  onUncertainChange,
}: SourceRightsPanelProps) {
  const { t, locale } = useLocale();
  const guard = useDirtyGuard();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(defaultOpen);
  const [lastReceipt, setLastReceipt] = useState<LastReceipt | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const [phase, setPhase] = useState<WritePhase>('idle');
  const [editorDirty, setEditorDirty] = useState(false);
  const [frozenEditorVersion, setFrozenEditorVersion] = useState<number | null>(
    null,
  );
  const [pendingFingerprint, setPendingFingerprint] = useState<string | null>(
    null,
  );

  // Owned by the panel so background query refreshes or collapse/reopen never
  // destroy an in-flight/unknown submission's idempotency key.
  const pendingRequestRef = useRef<PendingRequest | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    const holder = abortRef;
    return () => {
      mountedRef.current = false;
      holder.current?.abort();
    };
  }, []);

  const isDirty = editorDirty || phase !== 'idle';
  const registeredInGuard = useRegisterDirty(
    `source-rights:${versionId}`,
    isDirty,
    'finding',
  );

  useEffect(() => {
    onDirtyStateChange?.(isDirty);
  }, [isDirty, onDirtyStateChange]);

  useEffect(() => {
    onSavingChange?.(phase === 'saving');
  }, [phase, onSavingChange]);
  useEffect(() => {
    onUncertainChange?.(phase === 'unknown');
  }, [phase, onUncertainChange]);

  const panelId = useId();
  const headingId = useId();
  const effectiveHeadingId = useId();
  const recordedHeadingId = useId();
  const scope = { caseId, documentId, versionId };
  const queryKey = ['source-rights', caseId, documentId, versionId] as const;

  const query = useQuery({
    queryKey,
    enabled: open,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
    queryFn: async ({ signal }) =>
      parseSourceRights(await api.get(sourceRightsPath(scope), signal), scope),
  });

  const current = query.isError ? undefined : query.data;
  const toggleText = open ? t('rightsToggleClose') : t('rightsToggleOpen');

  const handleRefresh = async () => {
    if (phase === 'saving') return;
    setLastReceipt(null);
    const result = await query.refetch();
    if (!mountedRef.current) return;
    if (!result.isError && result.data) {
      pendingRequestRef.current = null;
      setPendingFingerprint(null);
      setPhase('idle');
      setFrozenEditorVersion(null);
      setEditorDirty(false);
      setResetKey((n) => n + 1);
    }
  };

  const handleSaved = (receipt: SourceRightsWriteReceipt) => {
    queryClient.setQueryData<SourceRightsView>(queryKey, receipt.current);
    pendingRequestRef.current = null;
    setPendingFingerprint(null);
    setFrozenEditorVersion(null);
    setEditorDirty(false);
    setLastReceipt({
      policyVersion: receipt.policy_version,
      currentVersion: receipt.current.recorded.policy_version,
      replay: receipt.replay,
    });
    setResetKey((n) => n + 1);
  };

  const loadDenied =
    query.isError &&
    query.error instanceof ApiError &&
    (query.error.status === 403 || query.error.status === 404);

  const blockReason = current?.effective_block_reason ?? null;
  const isInheritedRow = Boolean(current?.inherited_from_version_id);

  const hasParentContext =
    current !== undefined &&
    (current.effective_parent_policy_versions.length > 0 ||
      blockReason === 'parent_missing' ||
      blockReason === 'parent_classification_mismatch');

  const editorVersion =
    (phase !== 'idle' || editorDirty) && frozenEditorVersion !== null
      ? frozenEditorVersion
      : (current?.recorded.policy_version ?? 0);

  return (
    <div className="source-rights-container">
      {!registeredInGuard && <UnsavedChanges dirty={isDirty} />}
      {!hideToggle && (
        <div className="source-rights-trigger">
          <Button
            className="source-rights-toggle"
            disabled={phase === 'saving'}
            aria-expanded={open}
            aria-controls={panelId}
            aria-label={`${toggleText}: ${filename}`}
            onClick={() => setOpen((prev) => !prev)}
          >
            {toggleText}
          </Button>
        </div>
      )}

      {open && (
        <section
          id={panelId}
          className="source-rights-panel"
          aria-labelledby={headingId}
        >
          <div className="source-rights-header">
            <h3 id={headingId}>
              {t('rightsPanelHeading')} — <span>{filename}</span>
            </h3>
            <div className="catalog-actions">
              <Button
                disabled={query.isFetching || phase === 'saving'}
                onClick={(event) => {
                  if (phase === 'unknown') void handleRefresh();
                  else
                    guard.requestTransition(() => void handleRefresh(), {
                      scope: 'finding',
                      restoreFocus: event.currentTarget,
                    });
                }}
                className="source-rights-refresh button-secondary button-compact"
              >
                {query.isFetching
                  ? t('rightsRefreshingBtn')
                  : t('rightsRefreshBtn')}
              </Button>
              {onClose && (
                <Button
                  disabled={phase === 'saving'}
                  className="button-secondary button-compact"
                  onClick={onClose}
                >
                  {t('rightsToggleClose')}
                </Button>
              )}
            </div>
          </div>

          <p className="source-rights-scope-note">{t('rightsScopeNote')}</p>

          {query.isPending && <Notice>{t('rightsLoading')}</Notice>}

          {query.isError && (
            <Notice error>
              {loadDenied ? t('rightsLoadDenied') : t('rightsLoadFailed')}
            </Notice>
          )}

          {lastReceipt && (
            <div
              className={
                lastReceipt.currentVersion > lastReceipt.policyVersion
                  ? 'report-failure-banner'
                  : undefined
              }
              data-tone={
                lastReceipt.currentVersion > lastReceipt.policyVersion
                  ? 'warning'
                  : undefined
              }
            >
              <Notice>
                {lastReceipt.currentVersion > lastReceipt.policyVersion
                  ? `${t('rightsSupersededNoticePrefix')}${lastReceipt.policyVersion}${t('rightsSupersededNoticeMid')}${lastReceipt.currentVersion}.`
                  : lastReceipt.replay
                    ? `${t('rightsReplayedNoticePrefix')}${lastReceipt.policyVersion}.`
                    : `${t('rightsSavedNoticePrefix')}${lastReceipt.policyVersion}.`}
              </Notice>
            </div>
          )}

          {current && (
            <>
              {blockReason === 'parent_missing' && (
                <div className="report-failure-banner" data-tone="warning">
                  <Notice>{t('rightsParentMissingNotice')}</Notice>
                </div>
              )}
              {blockReason === 'parent_classification_mismatch' && (
                <div className="report-failure-banner" data-tone="warning">
                  <Notice>{t('rightsParentMismatchNotice')}</Notice>
                </div>
              )}

              <section
                className="source-rights-section"
                aria-labelledby={effectiveHeadingId}
              >
                <h4 id={effectiveHeadingId}>{t('rightsEffectiveHeading')}</h4>
                <p className="source-rights-hint">{t('rightsEffectiveNote')}</p>
                <ProjectionGrid
                  projection={current.effective}
                  compareWith={current.recorded}
                />
              </section>

              <section
                className="source-rights-section"
                aria-labelledby={recordedHeadingId}
              >
                <h4 id={recordedHeadingId}>{t('rightsRecordedHeading')}</h4>
                <p className="source-rights-hint">{t('rightsRecordedNote')}</p>
                {isInheritedRow && (
                  <p className="source-rights-hint source-rights-inherited-note">
                    {t('rightsInheritedRowNotice')}
                  </p>
                )}
                {!isInheritedRow &&
                  current.recorded.policy_status === 'present' &&
                  current.recorded_by_user_id &&
                  current.recorded_at && (
                    <div className="source-rights-meta tabular-nums">
                      <p>
                        {formatRecordedAt(current.recorded_at, locale)} (
                        {t('rightsTimezoneBrussels')})
                      </p>
                      <details className="small">
                        <summary>{t('rightsIdentifiersSummary')}</summary>
                        <p>
                          {t('rightsRecordedByPrefix')}
                          <code>{current.recorded_by_user_id}</code>
                        </p>
                      </details>
                    </div>
                  )}
                <ProjectionGrid projection={current.recorded} />
              </section>

              {current.effective_parent_policy_versions.length > 0 && (
                <div className="source-rights-inherited">
                  <h4>{t('rightsInheritedHeading')}</h4>
                  <p>{t('rightsInheritedNote')}</p>
                  <details className="small">
                    <summary>{t('rightsIdentifiersSummary')}</summary>
                    <ul>
                      {current.effective_parent_policy_versions.map(
                        (parent) => (
                          <li key={parent.version_id} className="tabular-nums">
                            <code>{parent.version_id}</code> ·{' '}
                            {t('rightsVersionWord')} {parent.policy_version}
                          </li>
                        ),
                      )}
                    </ul>
                  </details>
                </div>
              )}

              <SourceRightsEditor
                key={`${versionId}:${editorVersion}:${resetKey}`}
                api={api}
                caseId={caseId}
                documentId={documentId}
                versionId={versionId}
                recorded={current.recorded}
                hasParentContext={hasParentContext}
                refreshing={query.isFetching}
                phase={phase}
                setPhase={(next) => {
                  if (mountedRef.current) {
                    setPhase(next);
                    if (next === 'idle') setFrozenEditorVersion(null);
                  }
                }}
                onLockEditorVersion={() =>
                  setFrozenEditorVersion(current.recorded.policy_version)
                }
                pendingFingerprint={pendingFingerprint}
                setPendingFingerprint={(fp) => {
                  if (mountedRef.current) setPendingFingerprint(fp);
                }}
                pendingRequestRef={pendingRequestRef}
                abortRef={abortRef}
                mountedRef={mountedRef}
                onDirtyChange={(nextDirty) => {
                  setEditorDirty(nextDirty);
                  if (nextDirty && frozenEditorVersion === null) {
                    setFrozenEditorVersion(
                      current.recorded.policy_version ?? 0,
                    );
                  } else if (!nextDirty && phase === 'idle') {
                    setFrozenEditorVersion(null);
                  }
                }}
                onDraftEdit={() => setLastReceipt(null)}
                onSaved={handleSaved}
              />
            </>
          )}
        </section>
      )}
    </div>
  );
}

function ProjectionGrid({
  projection,
  compareWith,
}: {
  projection: SourceRightsProjection;
  compareWith?: SourceRightsProjection;
}) {
  const { t } = useLocale();
  const restrictedNote = t('rightsRestrictedByParent');
  const isRestricted = (
    flag:
      | 'process'
      | 'export'
      | 'indexForSearch'
      | 'useAcrossMatters'
      | 'authorization_reference_present',
  ) =>
    compareWith !== undefined &&
    compareWith.policy_status === 'present' &&
    projection.policy_status === 'present' &&
    compareWith[flag] &&
    !projection[flag];

  return (
    <dl className="source-rights-grid">
      <div
        className="source-rights-cell"
        data-tone={
          projection.policy_status === 'present' ? 'neutral' : 'warning'
        }
      >
        <dt>{t('rightsStatusLabel')}</dt>
        <dd className="tabular-nums">
          <span className="source-rights-icon" aria-hidden="true">
            <IconTone
              tone={
                projection.policy_status === 'present' ? 'neutral' : 'warning'
              }
              size={13}
            />
          </span>{' '}
          {projection.policy_status === 'present'
            ? `${t('rightsStatusPresentPrefix')}${projection.policy_version}`
            : t('rightsStatusMissing')}
        </dd>
      </div>

      <div
        className="source-rights-cell"
        data-tone={
          projection.authorization_reference_present ||
          (projection.policy_status === 'present' && !projection.process)
            ? 'neutral'
            : 'warning'
        }
      >
        <dt>{t('rightsAuthRefStatusLabel')}</dt>
        <dd>
          <span className="source-rights-icon" aria-hidden="true">
            <IconTone
              tone={
                projection.authorization_reference_present ||
                (projection.policy_status === 'present' && !projection.process)
                  ? 'neutral'
                  : 'warning'
              }
              size={13}
            />
          </span>{' '}
          {projection.authorization_reference_present
            ? t('rightsAuthRefPresent')
            : t('rightsAuthRefAbsent')}
          {isRestricted('authorization_reference_present') && (
            <span className="source-rights-restriction-note">
              {restrictedNote}
            </span>
          )}
        </dd>
      </div>

      <PermissionCell
        label={t('rightsPermProcess')}
        allowed={projection.process}
        allowedText={t('rightsAllowed')}
        blockedText={t('rightsBlocked')}
        restrictedNote={isRestricted('process') ? restrictedNote : undefined}
      />
      <PermissionCell
        label={t('rightsPermExport')}
        allowed={projection.export}
        allowedText={t('rightsAllowed')}
        blockedText={t('rightsBlocked')}
        restrictedNote={isRestricted('export') ? restrictedNote : undefined}
      />
      <PermissionCell
        label={t('rightsPermIndex')}
        allowed={projection.indexForSearch}
        allowedText={t('rightsAllowed')}
        blockedText={t('rightsBlocked')}
        restrictedNote={
          isRestricted('indexForSearch') ? restrictedNote : undefined
        }
      />
      <PermissionCell
        label={t('rightsPermCrossMatter')}
        allowed={projection.useAcrossMatters}
        allowedText={t('rightsAllowed')}
        blockedText={t('rightsBlocked')}
        restrictedNote={
          isRestricted('useAcrossMatters') ? restrictedNote : undefined
        }
      />
    </dl>
  );
}

function PermissionCell({
  label,
  allowed,
  allowedText,
  blockedText,
  restrictedNote,
}: {
  label: string;
  allowed: boolean;
  allowedText: string;
  blockedText: string;
  restrictedNote?: string | undefined;
}) {
  const tone = restrictedNote ? 'warning' : allowed ? 'success' : 'neutral';
  return (
    <div className="source-rights-cell" data-tone={tone}>
      <dt>{label}</dt>
      <dd>
        <span className="source-rights-icon" aria-hidden="true">
          <IconTone
            tone={
              restrictedNote ? 'warning' : allowed ? 'success' : 'impossible'
            }
            size={13}
          />
        </span>{' '}
        {allowed ? allowedText : blockedText}
        {restrictedNote && (
          <span className="source-rights-restriction-note">
            {restrictedNote}
          </span>
        )}
      </dd>
    </div>
  );
}

function SourceRightsEditor({
  api,
  caseId,
  documentId,
  versionId,
  recorded,
  hasParentContext,
  refreshing,
  phase,
  setPhase,
  onLockEditorVersion,
  pendingFingerprint,
  setPendingFingerprint,
  pendingRequestRef,
  abortRef,
  mountedRef,
  onDirtyChange,
  onDraftEdit,
  onSaved,
}: {
  api: ApiClient;
  caseId: string;
  documentId: string;
  versionId: string;
  recorded: SourceRightsProjection;
  hasParentContext: boolean;
  refreshing: boolean;
  phase: WritePhase;
  setPhase: (phase: WritePhase) => void;
  onLockEditorVersion: () => void;
  pendingFingerprint: string | null;
  setPendingFingerprint: (fingerprint: string | null) => void;
  pendingRequestRef: React.MutableRefObject<PendingRequest | null>;
  abortRef: React.MutableRefObject<AbortController | null>;
  mountedRef: React.MutableRefObject<boolean>;
  onDirtyChange: (dirty: boolean) => void;
  onDraftEdit: () => void;
  onSaved: (receipt: SourceRightsWriteReceipt) => void;
}) {
  const { t } = useLocale();
  const session = useSessionController();
  const copy = useIntakeCopy();
  const refInputId = useId();
  const refHintId = useId();
  const refErrorId = useId();
  const refInput = useRef<HTMLInputElement | null>(null);

  const [authorizationReference, setAuthorizationReference] = useState('');
  const [allowProcess, setAllowProcess] = useState(recorded.process);
  const [allowExport, setAllowExport] = useState(recorded.export);
  const [allowIndex, setAllowIndex] = useState(recorded.indexForSearch);
  const [allowCrossMatter, setAllowCrossMatter] = useState(
    recorded.useAcrossMatters,
  );
  const busy = phase === 'saving';
  const [refError, setRefError] = useState('');
  const [writeError, setWriteError] = useState('');
  const unknownOutcome = phase === 'unknown';

  const lockRef = useRef(false);

  const currentFingerprint = (refVal: string) => {
    const trimmed = refVal.trim();
    return commandFingerprint({
      expectedVersion: recorded.policy_version,
      authorizationReference: trimmed.length > 0 ? trimmed : null,
      process: allowProcess,
      allowExport,
      indexForSearch: allowIndex,
      useAcrossMatters: allowCrossMatter,
    });
  };

  const markEdited = (
    nextRef: string,
    nextProcess: boolean,
    nextExport: boolean,
    nextIndex: boolean,
    nextCrossMatter: boolean,
  ) => {
    setRefError('');
    setWriteError('');
    const dirty =
      nextRef.length > 0 ||
      nextProcess !== recorded.process ||
      nextExport !== recorded.export ||
      nextIndex !== recorded.indexForSearch ||
      nextCrossMatter !== recorded.useAcrossMatters;
    onDirtyChange(dirty);
    onDraftEdit();
  };

  const submitRights = async () => {
    if (lockRef.current) return;
    const trimmedRef = authorizationReference.trim();
    if (allowProcess && !trimmedRef) {
      setRefError(t('rightsErrorRefRequired'));
      setWriteError('');
      refInput.current?.focus();
      return;
    }
    if (
      trimmedRef.length > 256 ||
      hasForbiddenReferenceChar(authorizationReference)
    ) {
      setRefError(t('rightsErrorRefInvalid'));
      setWriteError('');
      refInput.current?.focus();
      return;
    }

    const normalizedRef = trimmedRef.length > 0 ? trimmedRef : null;
    const fingerprint = currentFingerprint(authorizationReference);
    if (
      pendingRequestRef.current &&
      pendingRequestRef.current.fingerprint !== fingerprint
    ) {
      setWriteError(
        copy(
          'Reconcile the uncertain rights update before submitting different contents.',
        ),
      );
      return;
    }

    const control = new AbortController();
    abortRef.current = control;
    lockRef.current = true;
    onLockEditorVersion();
    setPhase('saving');
    setRefError('');
    setWriteError('');
    const epoch = session.getSnapshot().epoch;

    let dispatched = false;
    try {
      let requestId: string;
      if (
        pendingRequestRef.current &&
        pendingRequestRef.current.fingerprint === fingerprint
      ) {
        requestId = pendingRequestRef.current.requestId;
      } else {
        requestId = crypto.randomUUID();
        pendingRequestRef.current = { requestId, fingerprint };
        setPendingFingerprint(fingerprint);
      }

      const scope = { caseId, documentId, versionId };
      const command = assertSourceRightsCommand({
        request_id: requestId,
        expected_version: recorded.policy_version,
        origin: 'CLIENT_UPLOAD',
        classification: 'CLIENT_CONFIDENTIAL',
        authorization_reference: normalizedRef,
        process: allowProcess,
        export: allowExport,
        indexForSearch: allowIndex,
        useAcrossMatters: allowCrossMatter,
      });

      dispatched = true;
      const raw = await api.postSourceRights(
        sourceRightsPath(scope),
        command,
        requestId,
        control.signal,
      );
      session.assert(epoch);
      const receipt = parseSourceRightsReceipt(raw, scope, requestId);
      pendingRequestRef.current = null;
      if (mountedRef.current) {
        setAuthorizationReference('');
        onDirtyChange(false);
        onSaved(receipt);
      }
    } catch (error) {
      if (session.getSnapshot().epoch === epoch && mountedRef.current) {
        if (error instanceof ContractError && !dispatched) {
          pendingRequestRef.current = null;
          setPendingFingerprint(null);
          setWriteError(t('rightsErrorInvalidCommand'));
        } else if (error instanceof ApiError) {
          if (error.status === 403) {
            pendingRequestRef.current = null;
            setPendingFingerprint(null);
            setWriteError(t('rightsWriteForbidden'));
          } else if (error.status === 404) {
            pendingRequestRef.current = null;
            setPendingFingerprint(null);
            setWriteError(t('rightsWriteUnavailable'));
          } else if (error.status === 409) {
            pendingRequestRef.current = null;
            setPendingFingerprint(null);
            setWriteError(t('rightsWriteConflict'));
          } else if (error.status === 422) {
            pendingRequestRef.current = null;
            setPendingFingerprint(null);
            setWriteError(t('rightsWriteValidation'));
          }
        }
      }
    } finally {
      lockRef.current = false;
      if (session.getSnapshot().epoch === epoch && mountedRef.current) {
        setPhase(pendingRequestRef.current ? 'unknown' : 'idle');
      }
    }
  };

  const submitLabel = busy
    ? t('rightsSubmittingBtn')
    : recorded.policy_version === 0
      ? t('rightsSubmitCreateBtn')
      : `${t('rightsSubmitUpdatePrefix')}${recorded.policy_version + 1})`;

  const pendingMatchesDraft =
    pendingFingerprint !== null &&
    pendingFingerprint === currentFingerprint(authorizationReference);

  return (
    <form
      className="source-rights-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void submitRights();
      }}
    >
      <h4>{t('rightsFormLegend')}</h4>
      {hasParentContext && (
        <p className="source-rights-hint source-rights-derived-note">
          {t('rightsDerivedFormNote')}
        </p>
      )}

      <div className="source-rights-field">
        <label htmlFor={refInputId}>{t('rightsRefInputLabel')}</label>
        <input
          ref={refInput}
          id={refInputId}
          name="authorization_reference"
          type="text"
          value={authorizationReference}
          placeholder={t('rightsRefInputPlaceholder')}
          maxLength={256}
          autoComplete="off"
          spellCheck={false}
          disabled={busy || refreshing}
          aria-invalid={Boolean(refError)}
          aria-describedby={refError ? `${refHintId} ${refErrorId}` : refHintId}
          onChange={(event) => {
            const next = event.target.value;
            setAuthorizationReference(next);
            markEdited(
              next,
              allowProcess,
              allowExport,
              allowIndex,
              allowCrossMatter,
            );
          }}
        />
        <p id={refHintId} className="source-rights-hint">
          {recorded.authorization_reference_present
            ? t('rightsRefReenterHint')
            : t('rightsRefInputHint')}
        </p>
        {refError && (
          <div id={refErrorId}>
            <Notice error>{refError}</Notice>
          </div>
        )}
      </div>

      <fieldset className="source-rights-fieldset">
        <legend>{t('rightsPermissionsLegend')}</legend>
        <label className="source-rights-checkbox">
          <input
            type="checkbox"
            checked={allowProcess}
            disabled={busy || refreshing}
            onChange={(event) => {
              const next = event.target.checked;
              setAllowProcess(next);
              markEdited(
                authorizationReference,
                next,
                allowExport,
                allowIndex,
                allowCrossMatter,
              );
            }}
          />
          <span>{t('rightsPermProcess')}</span>
        </label>
        <label className="source-rights-checkbox">
          <input
            type="checkbox"
            checked={allowExport}
            disabled={busy || refreshing}
            onChange={(event) => {
              const next = event.target.checked;
              setAllowExport(next);
              markEdited(
                authorizationReference,
                allowProcess,
                next,
                allowIndex,
                allowCrossMatter,
              );
            }}
          />
          <span>{t('rightsPermExport')}</span>
        </label>
        <label className="source-rights-checkbox">
          <input
            type="checkbox"
            checked={allowIndex}
            disabled={busy || refreshing}
            onChange={(event) => {
              const next = event.target.checked;
              setAllowIndex(next);
              markEdited(
                authorizationReference,
                allowProcess,
                allowExport,
                next,
                allowCrossMatter,
              );
            }}
          />
          <span>{t('rightsPermIndex')}</span>
        </label>
        <label className="source-rights-checkbox">
          <input
            type="checkbox"
            checked={allowCrossMatter}
            disabled={busy || refreshing}
            onChange={(event) => {
              const next = event.target.checked;
              setAllowCrossMatter(next);
              markEdited(
                authorizationReference,
                allowProcess,
                allowExport,
                allowIndex,
                next,
              );
            }}
          />
          <span>{t('rightsPermCrossMatter')}</span>
        </label>
      </fieldset>

      {writeError && <Notice error>{writeError}</Notice>}

      {unknownOutcome && pendingMatchesDraft && (
        <div className="source-rights-unknown">
          <Notice error>{t('rightsWriteUnknown')}</Notice>
          <Button
            disabled={busy || refreshing}
            onClick={() => void submitRights()}
          >
            {t('rightsRetryUnchangedBtn')}
          </Button>
        </div>
      )}

      <div className="source-rights-actions">
        <Button type="submit" disabled={busy || refreshing || unknownOutcome}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
