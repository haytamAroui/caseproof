import { useEffect, useId, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ApiClient,
  ApiError,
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
import { useLocale } from '../../shared/i18n';
import { useSessionController } from '../../shared/session';
import { Button, IconTone, Notice } from '../../shared/ui';

type SourceRightsPanelProps = {
  api: ApiClient;
  caseId: string;
  documentId: string;
  versionId: string;
  filename: string;
};

type WritePhase = 'idle' | 'saving' | 'unknown';

type LastReceipt = {
  policyVersion: number;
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

function hasControlChars(value: string): boolean {
  for (const ch of value) {
    if (ch.charCodeAt(0) < 32) return true;
  }
  return false;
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
}: SourceRightsPanelProps) {
  const { t, locale } = useLocale();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [lastReceipt, setLastReceipt] = useState<LastReceipt | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const [phase, setPhase] = useState<WritePhase>('idle');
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

  const handleRefresh = () => {
    setLastReceipt(null);
    setResetKey((n) => n + 1);
    void query.refetch();
  };

  const handleSaved = (receipt: SourceRightsWriteReceipt) => {
    queryClient.setQueryData<SourceRightsView>(queryKey, receipt.current);
    setLastReceipt({
      policyVersion: receipt.policy_version,
      replay: receipt.replay,
    });
    setResetKey((n) => n + 1);
  };

  const loadDenied =
    query.isError &&
    query.error instanceof ApiError &&
    (query.error.status === 403 || query.error.status === 404);

  const parentMissingBlock =
    current !== undefined &&
    current.recorded.policy_status === 'present' &&
    current.effective.policy_status === 'missing';

  const hasParentContext =
    current !== undefined &&
    (current.effective_parent_policy_versions.length > 0 || parentMissingBlock);

  return (
    <div className="source-rights-container">
      <div className="source-rights-trigger">
        <Button
          className="source-rights-toggle"
          disabled={phase !== 'idle'}
          aria-expanded={open}
          aria-controls={panelId}
          aria-label={`${toggleText}: ${filename}`}
          onClick={() => setOpen((prev) => !prev)}
        >
          {toggleText}
        </Button>
      </div>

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
            <Button
              disabled={query.isFetching || phase !== 'idle'}
              onClick={handleRefresh}
              className="source-rights-refresh"
            >
              {query.isFetching
                ? t('rightsRefreshingBtn')
                : t('rightsRefreshBtn')}
            </Button>
          </div>

          <p className="source-rights-scope-note">{t('rightsScopeNote')}</p>

          {query.isPending && <Notice>{t('rightsLoading')}</Notice>}

          {query.isError && (
            <Notice error>
              {loadDenied ? t('rightsLoadDenied') : t('rightsLoadFailed')}
            </Notice>
          )}

          {lastReceipt && (
            <Notice>
              {lastReceipt.replay
                ? `${t('rightsReplayedNoticePrefix')}${lastReceipt.policyVersion}.`
                : `${t('rightsSavedNoticePrefix')}${lastReceipt.policyVersion}.`}
            </Notice>
          )}

          {current && (
            <>
              {parentMissingBlock && (
                <Notice error>{t('rightsParentMissingNotice')}</Notice>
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
                {current.recorded.policy_status === 'present' &&
                  current.recorded_by_user_id &&
                  current.recorded_at && (
                    <p className="source-rights-meta tabular-nums">
                      {t('rightsRecordedByPrefix')}
                      <code>{current.recorded_by_user_id}</code> ·{' '}
                      {formatRecordedAt(current.recorded_at, locale)} (
                      {t('rightsTimezoneBrussels')})
                    </p>
                  )}
                <ProjectionGrid projection={current.recorded} />
              </section>

              {current.effective_parent_policy_versions.length > 0 && (
                <div className="source-rights-inherited">
                  <h4>{t('rightsInheritedHeading')}</h4>
                  <p>{t('rightsInheritedNote')}</p>
                  <ul>
                    {current.effective_parent_policy_versions.map((parent) => (
                      <li key={parent.version_id} className="tabular-nums">
                        <code>{parent.version_id}</code> · v
                        {parent.policy_version}
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <SourceRightsEditor
                key={`${versionId}:${current.recorded.policy_version}:${resetKey}`}
                api={api}
                caseId={caseId}
                documentId={documentId}
                versionId={versionId}
                recorded={current.recorded}
                hasParentContext={hasParentContext}
                refreshing={query.isFetching}
                phase={phase}
                setPhase={setPhase}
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
          projection.policy_status === 'present' ? 'success' : 'impossible'
        }
      >
        <dt>{t('rightsStatusLabel')}</dt>
        <dd className="tabular-nums">
          <span className="source-rights-icon" aria-hidden="true">
            <IconTone
              tone={
                projection.policy_status === 'present'
                  ? 'success'
                  : 'impossible'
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
          projection.authorization_reference_present ? 'success' : 'impossible'
        }
      >
        <dt>{t('rightsAuthRefStatusLabel')}</dt>
        <dd>
          <span className="source-rights-icon" aria-hidden="true">
            <IconTone
              tone={
                projection.authorization_reference_present
                  ? 'success'
                  : 'impossible'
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
  const tone = restrictedNote ? 'warning' : allowed ? 'success' : 'impossible';
  return (
    <div className="source-rights-cell" data-tone={tone}>
      <dt>{label}</dt>
      <dd>
        <span className="source-rights-icon" aria-hidden="true">
          <IconTone tone={tone} size={13} />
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
  onDraftEdit: () => void;
  onSaved: (receipt: SourceRightsWriteReceipt) => void;
}) {
  const { t } = useLocale();
  const session = useSessionController();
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

  const abortRef = useRef<AbortController | null>(null);
  const lockRef = useRef(false);
  const pendingRequestRef = useRef<{
    requestId: string;
    fingerprint: string;
  } | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  const markEdited = () => {
    setRefError('');
    setWriteError('');
    pendingRequestRef.current = null;
    setPhase('idle');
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
    if (trimmedRef.length > 256 || hasControlChars(authorizationReference)) {
      setRefError(t('rightsErrorRefInvalid'));
      setWriteError('');
      refInput.current?.focus();
      return;
    }

    const normalizedRef = trimmedRef.length > 0 ? trimmedRef : null;
    const fingerprint = commandFingerprint({
      expectedVersion: recorded.policy_version,
      authorizationReference: normalizedRef,
      process: allowProcess,
      allowExport,
      indexForSearch: allowIndex,
      useAcrossMatters: allowCrossMatter,
    });

    let requestId: string;
    if (
      pendingRequestRef.current &&
      pendingRequestRef.current.fingerprint === fingerprint
    ) {
      requestId = pendingRequestRef.current.requestId;
    } else {
      requestId = crypto.randomUUID();
      pendingRequestRef.current = { requestId, fingerprint };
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

    const control = new AbortController();
    abortRef.current = control;
    lockRef.current = true;
    setPhase('saving');
    setRefError('');
    setWriteError('');
    const epoch = session.getSnapshot().epoch;

    try {
      const raw = await api.postSourceRights(
        sourceRightsPath(scope),
        command,
        requestId,
        control.signal,
      );
      session.assert(epoch);
      const receipt = parseSourceRightsReceipt(raw, scope, requestId);
      pendingRequestRef.current = null;
      setAuthorizationReference('');
      onSaved(receipt);
    } catch (error) {
      if (session.getSnapshot().epoch === epoch) {
        if (error instanceof ApiError) {
          if (error.status === 403) {
            pendingRequestRef.current = null;
            setWriteError(t('rightsWriteForbidden'));
          } else if (error.status === 404) {
            pendingRequestRef.current = null;
            setWriteError(t('rightsWriteUnavailable'));
          } else if (error.status === 409) {
            pendingRequestRef.current = null;
            setWriteError(t('rightsWriteConflict'));
          } else if (error.status === 422) {
            pendingRequestRef.current = null;
            setWriteError(t('rightsWriteValidation'));
          }
        }
      }
    } finally {
      lockRef.current = false;
      if (session.getSnapshot().epoch === epoch) {
        setPhase(pendingRequestRef.current ? 'unknown' : 'idle');
      }
    }
  };

  const submitLabel = busy
    ? t('rightsSubmittingBtn')
    : recorded.policy_version === 0
      ? t('rightsSubmitCreateBtn')
      : `${t('rightsSubmitUpdatePrefix')}${recorded.policy_version + 1})`;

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
            setAuthorizationReference(event.target.value);
            markEdited();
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
              setAllowProcess(event.target.checked);
              markEdited();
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
              setAllowExport(event.target.checked);
              markEdited();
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
              setAllowIndex(event.target.checked);
              markEdited();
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
              setAllowCrossMatter(event.target.checked);
              markEdited();
            }}
          />
          <span>{t('rightsPermCrossMatter')}</span>
        </label>
      </fieldset>

      {writeError && <Notice error>{writeError}</Notice>}

      {unknownOutcome && (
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
        <Button type="submit" disabled={busy || refreshing}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
