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

export function SourceRightsPanel({
  api,
  caseId,
  documentId,
  versionId,
  filename,
}: SourceRightsPanelProps) {
  const { t } = useLocale();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [lastReceipt, setLastReceipt] = useState<LastReceipt | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const panelId = useId();
  const headingId = useId();
  const scope = { caseId, documentId, versionId };
  const queryKey = ['source-rights', caseId, documentId, versionId] as const;

  const query = useQuery({
    queryKey,
    enabled: open,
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

  return (
    <div className="source-rights-container">
      <div className="source-rights-trigger">
        <Button
          className="source-rights-toggle"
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
              disabled={query.isFetching}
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
              <dl className="source-rights-grid">
                <div
                  className="source-rights-cell"
                  data-tone={
                    current.policy_status === 'present'
                      ? 'success'
                      : 'impossible'
                  }
                >
                  <dt>{t('rightsStatusLabel')}</dt>
                  <dd className="tabular-nums">
                    <span className="source-rights-icon" aria-hidden="true">
                      <IconTone
                        tone={
                          current.policy_status === 'present'
                            ? 'success'
                            : 'impossible'
                        }
                        size={13}
                      />
                    </span>{' '}
                    {current.policy_status === 'present'
                      ? `${t('rightsStatusPresentPrefix')}${current.policy_version}`
                      : t('rightsStatusMissing')}
                  </dd>
                </div>

                <div className="source-rights-cell" data-tone="neutral">
                  <dt>{t('rightsClassificationLabel')}</dt>
                  <dd>
                    {current.origin && current.classification
                      ? `${current.origin} · ${current.classification}`
                      : t('rightsClassificationNone')}
                  </dd>
                </div>

                <div
                  className="source-rights-cell"
                  data-tone={
                    current.authorization_reference_present
                      ? 'success'
                      : 'impossible'
                  }
                >
                  <dt>{t('rightsAuthRefStatusLabel')}</dt>
                  <dd>
                    <span className="source-rights-icon" aria-hidden="true">
                      <IconTone
                        tone={
                          current.authorization_reference_present
                            ? 'success'
                            : 'impossible'
                        }
                        size={13}
                      />
                    </span>{' '}
                    {current.authorization_reference_present
                      ? t('rightsAuthRefPresent')
                      : t('rightsAuthRefAbsent')}
                  </dd>
                </div>

                <PermissionCell
                  label={t('rightsPermProcess')}
                  allowed={current.process}
                  allowedText={t('rightsAllowed')}
                  blockedText={t('rightsBlocked')}
                />
                <PermissionCell
                  label={t('rightsPermExport')}
                  allowed={current.export}
                  allowedText={t('rightsAllowed')}
                  blockedText={t('rightsBlocked')}
                />
                <PermissionCell
                  label={t('rightsPermIndex')}
                  allowed={current.indexForSearch}
                  allowedText={t('rightsAllowed')}
                  blockedText={t('rightsBlocked')}
                />
                <PermissionCell
                  label={t('rightsPermCrossMatter')}
                  allowed={current.useAcrossMatters}
                  allowedText={t('rightsAllowed')}
                  blockedText={t('rightsBlocked')}
                />
              </dl>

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
                key={`${versionId}:${current.policy_version}:${resetKey}`}
                api={api}
                caseId={caseId}
                documentId={documentId}
                versionId={versionId}
                current={current}
                refreshing={query.isFetching}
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

function PermissionCell({
  label,
  allowed,
  allowedText,
  blockedText,
}: {
  label: string;
  allowed: boolean;
  allowedText: string;
  blockedText: string;
}) {
  const tone = allowed ? 'success' : 'impossible';
  return (
    <div className="source-rights-cell" data-tone={tone}>
      <dt>{label}</dt>
      <dd>
        <span className="source-rights-icon" aria-hidden="true">
          <IconTone tone={tone} size={13} />
        </span>{' '}
        {allowed ? allowedText : blockedText}
      </dd>
    </div>
  );
}

function SourceRightsEditor({
  api,
  caseId,
  documentId,
  versionId,
  current,
  refreshing,
  onDraftEdit,
  onSaved,
}: {
  api: ApiClient;
  caseId: string;
  documentId: string;
  versionId: string;
  current: SourceRightsView;
  refreshing: boolean;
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
  const [allowProcess, setAllowProcess] = useState(current.process);
  const [allowExport, setAllowExport] = useState(current.export);
  const [allowIndex, setAllowIndex] = useState(current.indexForSearch);
  const [allowCrossMatter, setAllowCrossMatter] = useState(
    current.useAcrossMatters,
  );
  const [busy, setBusy] = useState(false);
  const [refError, setRefError] = useState('');
  const [writeError, setWriteError] = useState('');
  const [unknownOutcome, setUnknownOutcome] = useState(false);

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
    setUnknownOutcome(false);
    pendingRequestRef.current = null;
    onDraftEdit();
  };

  const submitRights = async () => {
    if (lockRef.current) return;
    const trimmedRef = authorizationReference.trim();
    if (allowProcess && !trimmedRef) {
      setRefError(t('rightsErrorRefRequired'));
      setWriteError('');
      setUnknownOutcome(false);
      refInput.current?.focus();
      return;
    }
    if (trimmedRef.length > 256 || hasControlChars(authorizationReference)) {
      setRefError(t('rightsErrorRefInvalid'));
      setWriteError('');
      setUnknownOutcome(false);
      refInput.current?.focus();
      return;
    }

    const normalizedRef = trimmedRef.length > 0 ? trimmedRef : null;
    const fingerprint = commandFingerprint({
      expectedVersion: current.policy_version,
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
      expected_version: current.policy_version,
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
    setBusy(true);
    setRefError('');
    setWriteError('');
    setUnknownOutcome(false);
    const epoch = session.getSnapshot().epoch;

    try {
      const raw = await api.post(
        sourceRightsPath(scope),
        command,
        control.signal,
        { idempotencyKey: requestId },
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
          } else {
            setUnknownOutcome(true);
          }
        } else {
          setUnknownOutcome(true);
        }
      }
    } finally {
      lockRef.current = false;
      if (session.getSnapshot().epoch === epoch) setBusy(false);
    }
  };

  const submitLabel = busy
    ? t('rightsSubmittingBtn')
    : current.policy_version === 0
      ? t('rightsSubmitCreateBtn')
      : `${t('rightsSubmitUpdatePrefix')}${current.policy_version + 1})`;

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
          {current.authorization_reference_present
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
