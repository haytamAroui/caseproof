import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router';
import type { ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSession } from '../../shared/session';
import { Button, IconInbox, Notice, StateValue } from '../../shared/ui';
import { WordParagraphScope } from '../../shared/ui/WordParagraphScope';
import {
  checkFilingPdfParity,
  downloadArtifact,
  exportsPath,
  parseRelease,
  parseReleaseList,
  parseReleasePreview,
  parseReleaseStatus,
} from './api';
import { exportCopy, CopyableHash } from './exportPresentation';
import './ExportsScreen.css';
import type {
  ExportFormat,
  FilingPdfParityResult,
  ReleaseRecord,
  ReleaseScope,
} from './api';

const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const sha = /^[0-9a-f]{64}$/;
const formats: ExportFormat[] = ['json', 'markdown', 'docx'];

function formatBrusselsTimestamp(
  value: string,
  locale: 'fr' | 'nl' | 'en',
): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  const tag = locale === 'fr' ? 'fr-BE' : locale === 'nl' ? 'nl-BE' : 'en-GB';
  return `${new Intl.DateTimeFormat(tag, {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'Europe/Brussels',
  }).format(parsed)} (Europe/Brussels)`;
}

export function ExportsScreen({ api }: { api: ApiClient }) {
  const { caseId = '' } = useParams();
  const [params] = useSearchParams();
  const session = useSession();
  return (
    <ScopedExportsScreen
      key={[
        session.epoch,
        caseId,
        params.get('brief'),
        params.get('snapshot'),
      ].join(':')}
      api={api}
    />
  );
}

function ScopedExportsScreen({ api }: { api: ApiClient }) {
  const { caseId = '' } = useParams();
  const [params] = useSearchParams();
  const briefId = params.get('brief') ?? '';
  const snapshot = params.get('snapshot') ?? '';
  const scope: ReleaseScope = { caseId, briefId, snapshot };
  const valid = uuid.test(caseId) && uuid.test(briefId) && sha.test(snapshot);
  const { t, locale } = useLocale();
  const copy = exportCopy[locale];
  const session = useSession();
  const [selected, setSelected] = useState<ReleaseRecord | null>(null);
  const selectedSummary = useRef<HTMLElement | null>(null);
  const selectedHeading = useRef<HTMLHeadingElement | null>(null);
  const scrollSelection = useRef(false);
  const [historyPage, setHistoryPage] = useState(0);
  function selectRelease(release: ReleaseRecord) {
    scrollSelection.current = true;
    if (release.release_id === selected?.release_id) {
      selectedSummary.current?.scrollIntoView({ block: 'start' });
      selectedHeading.current?.focus({ preventScroll: true });
    }
    setSelected(release);
  }
  useEffect(() => {
    if (selected && scrollSelection.current) {
      scrollSelection.current = false;
      selectedSummary.current?.scrollIntoView({ block: 'start' });
      selectedHeading.current?.focus({ preventScroll: true });
    }
  }, [selected]);
  const [sourceSearchState, setSourceSearchState] = useState<{
    releaseId: string;
    text: string;
  }>({ releaseId: '', text: '' });
  const selectedReleaseId = selected?.release_id ?? '';
  const sourceSearch =
    sourceSearchState.releaseId === selectedReleaseId
      ? sourceSearchState.text
      : '';
  const [format, setFormat] = useState<ExportFormat>('docx');
  const [working, setWorking] = useState(false);
  const [message, setMessage] = useState('');
  const [unknown, setUnknown] = useState(false);
  const policyScope = `${session.epoch}:${caseId}:${briefId}:${snapshot}`;
  const [paritySelection, setParitySelection] = useState<{
    scope: string;
    file: File | null;
  }>({ scope: '', file: null });
  const [parityWorking, setParityWorking] = useState(false);
  const [parityOutcome, setParityOutcome] = useState<{
    scope: string;
    error: string;
    result: FilingPdfParityResult | null;
  }>({ scope: '', error: '', result: null });
  const parityFile =
    paritySelection.scope === policyScope ? paritySelection.file : null;
  const parityError =
    parityOutcome.scope === policyScope ? parityOutcome.error : '';
  const parityResult =
    parityOutcome.scope === policyScope ? parityOutcome.result : null;
  const [releaseIntent, setReleaseIntent] = useState('');
  const [partialConsent, setPartialConsent] = useState({
    scope: '',
    acknowledged: false,
  });
  const partialAcknowledged =
    partialConsent.scope === policyScope && partialConsent.acknowledged;
  // The same operation id survives a lost POST acknowledgement within this
  // screen. We never silently mint a new id and retry a consequential write.
  const releaseDialog = useRef<HTMLDialogElement>(null);
  const requestId = useRef<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const parityAbort = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      abort.current?.abort();
      parityAbort.current?.abort();
    },
    [],
  );
  const base = exportsPath(scope);
  const preview = useQuery({
    queryKey: ['release-preview', session.epoch, caseId, briefId, snapshot],
    queryFn: async ({ signal }) =>
      parseReleasePreview(
        await api.get(`${base}/preview?snapshot_hash=${snapshot}`, signal),
        scope,
      ),
    enabled: valid && session.connected,
    retry: false,
  });
  const history = useQuery({
    queryKey: ['release-history', session.epoch, caseId, briefId],
    queryFn: async ({ signal }) =>
      parseReleaseList(await api.get(base, signal), scope),
    enabled: uuid.test(caseId) && uuid.test(briefId) && session.connected,
    retry: false,
  });

  const intentionScope = [
    policyScope,
    preview.data?.review_completeness.reviewed_findings ?? -1,
    preview.data?.review_completeness.unreviewed_findings ?? -1,
    preview.data?.review_completeness.can_release_complete ?? false,
    preview.data?.release_actor.actor_id ?? '',
  ].join(':');

  // Native dialog owns focus and Escape behavior. Routine inspection stays inline.
  useEffect(() => {
    const dialog = releaseDialog.current;
    if (!dialog) return;
    if (releaseIntent === intentionScope && !unknown) {
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [releaseIntent, intentionScope, unknown]);

  async function commitRelease() {
    const review = preview.data?.review_completeness;
    const releaseType = review?.can_release_complete
      ? 'complete_review'
      : 'partial_review';
    if (
      !valid ||
      !review ||
      working ||
      releaseIntent !== intentionScope ||
      (!review.can_release_complete &&
        !(review.can_release_partial && partialAcknowledged))
    )
      return;
    const id = requestId.current ?? crypto.randomUUID();
    requestId.current = id;
    const controller = new AbortController();
    abort.current = controller;
    setWorking(true);
    setMessage('');
    try {
      // One exact snapshot command; POST is deliberately never retried.
      const response = await api.post(
        base,
        {
          release_id: id,
          snapshot_hash: snapshot,
          release_type: releaseType,
          partial_acknowledged:
            releaseType === 'partial_review' && partialAcknowledged,
          release_acknowledged: true,
          acknowledgement_version: 'caseproof-release-ack-v1',
        },
        controller.signal,
      );
      const parsed = parseRelease(response, scope);
      selectRelease(parsed);
      requestId.current = null;
      setUnknown(false);
      setPartialConsent({ scope: policyScope, acknowledged: false });
      setReleaseIntent('');
      setMessage(
        'Frozen reviewed release saved. Verify and download the selected artifact.',
      );
      void history.refetch();
    } catch {
      setReleaseIntent('');
      setUnknown(true);
      setMessage(
        'Release outcome unknown. Reconcile this operation before starting a new release.',
      );
    } finally {
      setWorking(false);
      abort.current = null;
    }
  }
  async function reconcile() {
    if (!requestId.current || working || !valid) return;
    const controller = new AbortController();
    abort.current = controller;
    setWorking(true);
    try {
      const result = parseReleaseStatus(
        await api.get(`${base}/${requestId.current}`, controller.signal),
        scope,
      );
      if (result) {
        selectRelease(result);
        requestId.current = null;
        setUnknown(false);
        setMessage('The previously submitted release was found and recovered.');
        void history.refetch();
      } else {
        setMessage(
          'No committed release was found yet. Do not assume an interrupted operation failed.',
        );
      }
    } catch {
      setMessage(
        'Could not reconcile this release. No new release was submitted.',
      );
    } finally {
      setWorking(false);
      abort.current = null;
    }
  }
  async function download() {
    if (!selected || working || !session.connected) return;
    const controller = new AbortController();
    abort.current = controller;
    setWorking(true);
    setMessage('');
    try {
      const bytes = await downloadArtifact(
        api,
        { ...scope, snapshot: selected.snapshot_hash },
        selected,
        format,
        controller.signal,
      );
      if (controller.signal.aborted) throw new Error('Cancelled');
      const mime = selected.manifest.artifacts[format].media_type;
      // The binary transport validates content-type, length, snapshot and
      // SHA-256 against the frozen server-signed manifest before any download.
      const url = URL.createObjectURL(
        new Blob([new Uint8Array(bytes)], { type: mime }),
      );
      const link = document.createElement('a');
      link.href = url;
      link.download = `caseproof-reviewed-${selected.release_id}.${format === 'markdown' ? 'md' : format}`;
      try {
        document.body.append(link);
        link.click();
        setMessage(
          'Verified bytes offered to your browser. The downloaded copy is outside session revocation control.',
        );
      } finally {
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch {
      setMessage(
        'Download failed integrity, access or transfer validation. No artifact was offered.',
      );
    } finally {
      setWorking(false);
      abort.current = null;
    }
  }
  async function runFilingPdfParity() {
    if (!valid || !parityFile || parityWorking || !session.connected) return;
    const runScope = policyScope;
    const controller = new AbortController();
    parityAbort.current?.abort();
    parityAbort.current = controller;
    setParityWorking(true);
    setParityOutcome({ scope: runScope, error: '', result: null });
    try {
      const bytes = new Uint8Array(await parityFile.arrayBuffer());
      if (controller.signal.aborted) return;
      const result = await checkFilingPdfParity(
        api,
        scope,
        bytes,
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setParityOutcome({ scope: runScope, error: '', result });
    } catch {
      if (!controller.signal.aborted) {
        setParityOutcome({
          scope: runScope,
          error: t('filingPdfParityError'),
          result: null,
        });
      }
    } finally {
      setParityWorking(false);
      parityAbort.current = null;
    }
  }
  return (
    <section className="export-workspace" aria-labelledby="exports-title">
      <Link to={uuid.test(caseId) ? `/matters/${caseId}` : '/'}>
        {t('exportsBackLink')}
      </Link>
      <header className="page-heading">
        <p className="eyebrow">{t('exportsEyebrow')}</p>
        <h1 id="exports-title">{t('exportsTitle')}</h1>
        <p>{t('exportsLead')}</p>
      </header>
      {selected && (
        <section
          className="draft-context selected-release-card"
          aria-label={copy.selected}
          ref={selectedSummary}
        >
          <h2 ref={selectedHeading} tabIndex={-1}>
            {t('exportsSelectedHeading')}
          </h2>
          <p className="small tabular-nums">
            {copy.frozenRevision}{' '}
            <code title={selected.snapshot_hash}>
              {selected.snapshot_hash.slice(0, 8)}…
              {selected.snapshot_hash.slice(-4)}
            </code>
          </p>
          {selected.manifest.release_acknowledgement ? (
            <p className="small">
              {t('exportsReleasedByPrefix')}{' '}
              <strong>
                {selected.manifest.release_acknowledgement.actor_label}
              </strong>{' '}
              (
              {formatBrusselsTimestamp(
                selected.manifest.release_acknowledgement.acknowledged_at,
                locale,
              )}
              ). {t('exportsReleaseIntentNote')}
            </p>
          ) : (
            <Notice>{copy.noAck}</Notice>
          )}
          {selected.manifest.review_completeness ? (
            <p className="small">
              <strong>
                {selected.manifest.review_completeness.release_type ===
                'partial_review'
                  ? copy.partial
                  : copy.complete}
              </strong>
              {' · '}
              {selected.manifest.review_completeness.reviewed_findings}{' '}
              {t('exportsReviewedOf')}{' '}
              {selected.manifest.review_completeness.required_reviews}{' '}
              {t('exportsDetectedReviewed')}{' '}
              {selected.manifest.review_completeness.unreviewed_findings}{' '}
              {t('exportsPendingSuffix')}
              {selected.manifest.review_completeness.release_type ===
                'partial_review' &&
                (selected.manifest.review_completeness.partial_acknowledged
                  ? ' · ' + copy.partialAck
                  : ' · ' + copy.noPartialAck)}
            </p>
          ) : (
            <Notice>{copy.legacy}</Notice>
          )}
          <div className="export-scope-warning" role="note">
            <p>{copy.noLegalSupport}</p>
            {selected.manifest.coverage.text_coverage_complete !== true && (
              <p>{copy.coverageUnknown}</p>
            )}
            {selected.manifest.coverage.reference_recall_measured !== true && (
              <p>{t('exportsRecallNotMeasured')}</p>
            )}
            <p>{copy.notQes}</p>
            <details>
              <summary>{copy.frozenLimits}</summary>
              {selected.manifest.limitations.map((text) => (
                <p className="small" key={text}>
                  {text}
                </p>
              ))}
            </details>
          </div>
          <div className="export-download-bar">
            <label>
              {t('exportsOutputFormatLabel')}
              <select
                disabled={working}
                value={format}
                onChange={(e) => setFormat(e.target.value as ExportFormat)}
              >
                {formats.map((kind) => (
                  <option value={kind} key={kind}>
                    {kind === 'docx'
                      ? copy.annotatedDocx
                      : kind === 'markdown'
                        ? 'Markdown'
                        : 'JSON'}
                  </option>
                ))}
              </select>
            </label>
            <Button disabled={working} onClick={() => void download()}>
              {t('exportsVerifyDownloadPrefix')} {format.toUpperCase()}
            </Button>
          </div>
          {message && <Notice>{message}</Notice>}
          <details className="export-integrity-disclosure">
            <summary>{copy.integrity}</summary>
            <Notice>
              <strong>{t('exportsHmacTerm')}</strong>
              {t('exportsHmacDesc')}
              <strong>{t('exportsDigestTerm')}</strong>
              {t('exportsDigestDesc')}
              {t('exportsNotQesPrefix')}
              <em>{t('exportsConstatTerm')}</em>.
            </Notice>

            <CopyableHash
              key={'snapshot:' + selected.snapshot_hash}
              label={copy.snapshotHash}
              value={selected.snapshot_hash}
              copyLabel={copy.copy}
              copiedLabel={copy.copied}
            />
            <CopyableHash
              key={'manifest:' + selected.manifest.manifest_sha256}
              label={copy.manifestHash}
              value={selected.manifest.manifest_sha256}
              copyLabel={copy.copy}
              copiedLabel={copy.copied}
            />
            <CopyableHash
              key={selected.manifest.artifacts[format].sha256 + format}
              label={format.toUpperCase() + ' SHA-256'}
              value={selected.manifest.artifacts[format].sha256}
              copyLabel={copy.copy}
              copiedLabel={copy.copied}
            />
            <CopyableHash
              key={'hmac:' + selected.manifest.server_receipt}
              label={t('exportsHmacTerm')}
              value={selected.manifest.server_receipt}
              copyLabel={copy.copy}
              copiedLabel={copy.copied}
            />
            <p className="small">
              {selected.manifest.artifacts[format].byte_length.toLocaleString(
                locale === 'en' ? 'en-GB' : locale + '-BE',
              )}{' '}
              {copy.bytes}
            </p>
          </details>
          <details className="export-manifest-disclosure">
            <summary>
              {t('exportsOriginalsLabel')} ({selected.manifest.sources.length})
            </summary>
            {selected.manifest.sources.length > 6 && (
              <label className="matter-search-field">
                <span className="sr-only">{copy.filterSources}</span>
                <input
                  type="search"
                  value={sourceSearch}
                  placeholder={copy.filterPlaceholder}
                  onChange={(e) =>
                    setSourceSearchState({
                      releaseId: selectedReleaseId,
                      text: e.target.value,
                    })
                  }
                  maxLength={120}
                />
              </label>
            )}
            <ul className="export-bounded-list">
              {selected.manifest.sources
                .filter((source) => {
                  const needle = sourceSearch.trim().toLocaleLowerCase();
                  if (!needle) return true;
                  return (
                    source.role.toLocaleLowerCase().includes(needle) ||
                    source.version_id.toLocaleLowerCase().includes(needle) ||
                    source.sha256.toLocaleLowerCase().includes(needle)
                  );
                })
                .map((source) => (
                  <li key={source.version_id}>
                    {source.role}: <code>{source.version_id}</code> — SHA-256{' '}
                    <code>{source.sha256}</code>
                  </li>
                ))}
            </ul>
          </details>
          <h3>{t('exportsDestinationsHeading')}</h3>
          {selected.manifest.reference_links.length === 0 ? (
            <Notice>
              No mapped source destinations were recorded for this release.
              Unknown page locations remain unassessed.
            </Notice>
          ) : (
            <ul
              className="export-bounded-list"
              aria-label={t('exportsDestinationsHeading')}
            >
              {selected.manifest.reference_links.map((target) => (
                <li key={target.reference_id}>
                  <Link to={target.viewer_path}>
                    Inspect preserved reference {target.reference_id}
                  </Link>
                  <span className="small">
                    {' '}
                    ·{' '}
                    {target.pdf_page === null
                      ? 'Physical PDF page not mapped'
                      : 'Physical PDF page ' + target.pdf_page}{' '}
                    · version <code>{target.source_version_id}</code>
                  </span>
                </li>
              ))}
            </ul>
          )}
          <Link
            to={`/matters/${caseId}/briefs/${briefId}?snapshot=${selected.snapshot_hash}`}
          >
            Inspect preserved findings and source navigation
          </Link>
          <p>
            <Button
              className="button-secondary"
              disabled={working}
              onClick={() =>
                document
                  .getElementById('release-history')
                  ?.scrollIntoView({ block: 'start' })
              }
            >
              {copy.otherRelease}
            </Button>
          </p>
        </section>
      )}
      {!valid && (
        <Notice error>
          Choose a preserved report with a valid brief version and snapshot
          before releasing an artifact.
        </Notice>
      )}
      {valid && (
        <>
          <p className="small">
            Snapshot{' '}
            <code className="hash-chip" tabIndex={0} title={snapshot}>
              {snapshot}
            </code>
          </p>
          {preview.isPending ? (
            <Notice>
              Checking current export authority and frozen review scope…
            </Notice>
          ) : preview.isError ? (
            <Notice error>
              Release preview unavailable. The draft may be historical, your
              export grant may be missing, or the source universe may have
              changed. Existing releases remain separately listed.
            </Notice>
          ) : (
            <section className="draft-context" aria-label="Release readiness">
              <h2>{t('exportsPreviewHeading')}</h2>
              <p>
                {preview.data.review_completeness.reviewed_findings}{' '}
                {t('exportsReviewedOf')}{' '}
                {preview.data.review_completeness.required_reviews}{' '}
                {t('exportsDetectedReviewed')}{' '}
                {preview.data.review_completeness.unreviewed_findings}{' '}
                {t('exportsPendingSuffix')}
              </p>
              <p className="small">
                {preview.data.review_completeness.review_complete
                  ? t('exportsReviewComplete')
                  : t('exportsReviewIncomplete')}
              </p>
              {preview.data.review_completeness.unreviewed_reference_ids
                .length > 0 && (
                <div aria-label="Unreviewed findings">
                  <p>{t('exportsPendingInspectLabel')}</p>
                  <ul className="exports-pending-list">
                    {preview.data.review_completeness.unreviewed_reference_ids
                      .slice(0, 12)
                      .map((reference) => (
                        <li key={reference}>
                          <Link
                            to={
                              '/matters/' +
                              caseId +
                              '/briefs/' +
                              briefId +
                              '?snapshot=' +
                              snapshot +
                              '&finding=' +
                              encodeURIComponent(reference)
                            }
                          >
                            {t('exportsReviewLinkPrefix')} {reference}
                          </Link>
                        </li>
                      ))}
                  </ul>
                  {preview.data.review_completeness.unreviewed_findings >
                    12 && (
                    <p className="small">
                      Additional findings are available in the reviewer
                      workspace.
                    </p>
                  )}
                </div>
              )}
              <WordParagraphScope
                value={preview.data.coverage.word_paragraph_scan}
              />
              {preview.data.coverage.text_coverage_complete !== true && (
                <Notice>
                  DOCX coverage is incomplete or unmeasured. Do not interpret a
                  clean list as full verification.
                </Notice>
              )}
              {preview.data.coverage.reference_recall_measured !== true && (
                <Notice>{t('exportsRecallNotMeasured')}</Notice>
              )}
              {preview.data.limitations.map((text) => (
                <p className="small" key={text}>
                  {text}
                </p>
              ))}
              {!preview.data.can_release && (
                <Notice error>{t('exportsNoEligibleError')}</Notice>
              )}
              {preview.data.review_completeness.can_release_partial && (
                <div>
                  <Notice>
                    A partial release includes unreviewed findings. It is not a
                    completed review or legal approval; the manifest and DOCX
                    will permanently disclose this limited scope.
                  </Notice>
                  <label className="partial-release-ack">
                    <input
                      type="checkbox"
                      checked={partialAcknowledged}
                      onChange={(event) =>
                        setPartialConsent({
                          scope: policyScope,
                          acknowledged: event.target.checked,
                        })
                      }
                    />
                    I acknowledge this release is partial and some detected
                    findings remain unreviewed.
                  </label>
                </div>
              )}
              <Button
                onClick={() => setReleaseIntent(intentionScope)}
                disabled={
                  working ||
                  unknown ||
                  (!preview.data.review_completeness.can_release_complete &&
                    !(
                      preview.data.review_completeness.can_release_partial &&
                      partialAcknowledged
                    ))
                }
              >
                {t('exportsReviewDetailsBtn')}
              </Button>
              {releaseIntent === intentionScope && (
                <dialog
                  ref={releaseDialog}
                  className="release-confirm-dialog"
                  aria-labelledby="release-confirm-title"
                  aria-describedby="release-confirm-note"
                  onCancel={(event) => {
                    if (working) event.preventDefault();
                    else setReleaseIntent('');
                  }}
                  onClose={() => setReleaseIntent('')}
                >
                  <h2 id="release-confirm-title">
                    Confirm this exact reviewed release
                  </h2>
                  <p>
                    Authenticated account:{' '}
                    <strong>{preview.data.release_actor.actor_label}</strong>
                  </p>
                  <p className="small">
                    Actor ID: <code>{preview.data.release_actor.actor_id}</code>
                  </p>
                  <p>
                    Snapshot <code>{snapshot}</code> ·{' '}
                    {preview.data.review_completeness.reviewed_findings} of{' '}
                    {preview.data.review_completeness.required_reviews} detected
                    findings reviewed ·{' '}
                    {preview.data.review_completeness.can_release_complete
                      ? 'Complete detected-findings review'
                      : 'Partial review with unresolved findings'}
                  </p>
                  <div id="release-confirm-note">
                    <Notice>{preview.data.acknowledgement_notice}</Notice>
                  </div>
                  <p className="small">
                    This account label does not assert professional status or
                    that you personally reviewed every finding.
                  </p>
                  <div className="catalog-actions">
                    <Button
                      autoFocus
                      onClick={() => setReleaseIntent('')}
                      disabled={working}
                    >
                      Cancel release
                    </Button>
                    <Button
                      onClick={() => void commitRelease()}
                      disabled={working || unknown}
                    >
                      {working
                        ? 'Processing…'
                        : 'Acknowledge and create release'}
                    </Button>
                  </div>
                </dialog>
              )}
            </section>
          )}
        </>
      )}
      {unknown && (
        <div className="draft-context">
          <Notice error>
            Unknown release outcome. Preserve the operation identifier and
            reconcile instead of retrying automatically.
          </Notice>
          <Button disabled={working} onClick={() => void reconcile()}>
            Reconcile previous release
          </Button>
        </div>
      )}
      {!selected && message && <Notice>{message}</Notice>}
      <section
        className="draft-context"
        id="release-history"
        aria-label="Export history"
      >
        <h2>{t('exportsHistoryHeading')}</h2>
        {history.isPending ? (
          <Notice>Loading authorized release history…</Notice>
        ) : history.isError ? (
          <Notice error>
            Release history is unavailable or access was revoked.
          </Notice>
        ) : history.data.length === 0 ? (
          <div className="empty-state-card" role="status">
            <IconInbox size={20} />
            <p>{t('exportsHistoryEmpty')}</p>
          </div>
        ) : (
          <>
            <ul className="export-history-list">
              {history.data
                .slice(historyPage * 8, (historyPage + 1) * 8)
                .map((release) => (
                  <li key={release.release_id}>
                    <Button
                      aria-pressed={selected?.release_id === release.release_id}
                      disabled={working}
                      onClick={() => {
                        selectRelease(release);
                        setMessage('');
                      }}
                    >
                      {t('exportsSelectReleasePrefix')}{' '}
                      {release.release_id.slice(0, 8)}
                    </Button>
                    <span className="small">
                      {' '}
                      Snapshot {release.snapshot_hash.slice(0, 12)}… ·{' '}
                      {release.manifest.review_count} decisions ·{' '}
                      {release.manifest.review_completeness
                        ? release.manifest.review_completeness.release_type ===
                          'partial_review'
                          ? 'partial review'
                          : 'all detected findings reviewed'
                        : 'legacy scope unclassified'}
                      {release.snapshot_hash === snapshot
                        ? ' · selected snapshot'
                        : ' · historical release'}
                    </span>
                  </li>
                ))}
            </ul>
            {history.data.length > 8 && (
              <div className="catalog-actions">
                <Button
                  className="button-secondary"
                  disabled={historyPage === 0 || working}
                  onClick={() => setHistoryPage((page) => page - 1)}
                >
                  {copy.previous}
                </Button>
                <span>
                  {historyPage + 1} / {Math.ceil(history.data.length / 8)}
                </span>
                <Button
                  className="button-secondary"
                  disabled={
                    (historyPage + 1) * 8 >= history.data.length || working
                  }
                  onClick={() => setHistoryPage((page) => page + 1)}
                >
                  {copy.next}
                </Button>
              </div>
            )}
          </>
        )}
      </section>
      {valid && (
        <section
          className="draft-context"
          aria-labelledby="filing-pdf-parity-title"
        >
          <h2 id="filing-pdf-parity-title">{t('filingPdfParityTitle')}</h2>
          <p className="small">{t('filingPdfParityLead')}</p>
          <label>
            {t('filingPdfParityFileLabel')}
            <input
              type="file"
              accept="application/pdf,.pdf"
              disabled={parityWorking}
              onChange={(event) => {
                setParitySelection({
                  scope: policyScope,
                  file: event.target.files?.[0] ?? null,
                });
                setParityOutcome({
                  scope: policyScope,
                  error: '',
                  result: null,
                });
              }}
            />
          </label>
          <div className="actions">
            <Button
              disabled={!parityFile || parityWorking || !session.connected}
              onClick={() => void runFilingPdfParity()}
            >
              {parityWorking
                ? t('filingPdfParityChecking')
                : t('filingPdfParityRunBtn')}
            </Button>
          </div>
          {parityError && <Notice error>{parityError}</Notice>}
          {parityResult && (
            <div className="draft-context" aria-live="polite">
              <StateValue
                label={t('filingPdfParityTitle')}
                value={parityResult.status}
              />
              <p className="small">
                {t('filingPdfParityCountsPrefix')}{' '}
                {parityResult.filing_pdf_page_count} ·{' '}
                {t('filingPdfParityTokensPrefix')}{' '}
                {parityResult.docx_token_count} / {parityResult.pdf_token_count}
              </p>
              <p className="small">
                {t('filingPdfParityVerifiedDocxLabel')}{' '}
                <code>{parityResult.verified_docx_sha256}</code>
              </p>
              <p className="small">
                {t('filingPdfParityPdfLabel')}{' '}
                <code>{parityResult.filing_pdf_sha256}</code>
              </p>
              <p className="small">
                {t('filingPdfParityReasonsLabel')}{' '}
                <code>{parityResult.reason_codes.join(', ')}</code>
              </p>
              {parityResult.pdf_pages_without_text.length > 0 && (
                <Notice error>
                  {t('filingPdfParityMissingTextPages')}{' '}
                  {parityResult.pdf_pages_without_text
                    .map((idx) => idx + 1)
                    .join(', ')}
                </Notice>
              )}
              {parityResult.diffs.length > 0 && (
                <div aria-label={t('filingPdfParityDiffsHeading')}>
                  <h3>
                    {t('filingPdfParityDiffsHeading')} (
                    {parityResult.diff_count}
                    {parityResult.diff_truncated ? '+' : ''})
                  </h3>
                  <ul>
                    {parityResult.diffs.map((hunk, index) => (
                      <li
                        key={`${hunk.op}-${hunk.docx_token_index}-${hunk.pdf_token_index}-${index}`}
                      >
                        <p className="small">
                          <strong>{hunk.op.toUpperCase()}</strong> @ token{' '}
                          {hunk.docx_token_index} → {hunk.pdf_token_index}
                        </p>
                        <p className="small">
                          {t('filingPdfParityDocxExcerpt')}{' '}
                          <code>{hunk.docx_excerpt || '—'}</code>
                        </p>
                        <p className="small">
                          {t('filingPdfParityPdfExcerpt')}{' '}
                          <code>{hunk.pdf_excerpt || '—'}</code>
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {parityResult.limitations.map((note) => (
                <p className="small" key={note}>
                  {note}
                </p>
              ))}
            </div>
          )}
        </section>
      )}
    </section>
  );
}
