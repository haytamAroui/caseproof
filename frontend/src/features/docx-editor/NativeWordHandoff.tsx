import { useEffect, useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import { useNavigate } from 'react-router';
import type { ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { editorText } from './editorText';

const SHA = /^[0-9a-f]{64}$/;
const UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const DOCX_LIMIT = 5_242_880;

type Binding = {
  snapshot_hash: string;
  original_sha256: string;
  candidate_sha256: string;
  byte_length: number;
};
type Preview = Binding & {
  schema: string;
  brief_version_id: string;
  changed_package_parts: number;
  removed_package_parts: number;
  command_sha256: string;
  activated: false;
  evidence_status: 'unverified';
};
type Props = {
  api: ApiClient;
  caseId: string;
  briefId: string;
  snapshot: string;
  originalSha256: string;
  originalByteLength: number;
  onActivated: (versionId: string) => void;
  disabled: boolean;
  onDirtyChange: (dirty: boolean) => void;
};
function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw Error('Unexpected Word candidate response.');
  return value as Record<string, unknown>;
}
const hex = (data: Uint8Array) =>
  Array.from(data, (b) => b.toString(16).padStart(2, '0')).join('');
async function sha256(bytes: Uint8Array) {
  return hex(
    new Uint8Array(
      await crypto.subtle.digest('SHA-256', new Uint8Array(bytes)),
    ),
  );
}
function saveLocal(bytes: Uint8Array, name: string) {
  const url = URL.createObjectURL(
    new Blob([new Uint8Array(bytes)], {
      type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    }),
  );
  try {
    const link = document.createElement('a');
    link.href = url;
    link.download = name;
    link.click();
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export function NativeWordHandoff({
  api,
  caseId,
  briefId,
  snapshot,
  originalSha256,
  originalByteLength,
  onActivated,
  disabled,
  onDirtyChange,
}: Props) {
  const navigate = useNavigate();
  const { t, locale } = useLocale();
  const copy = (key: string) => editorText(locale, key);
  const discardLabel = {
    en: 'Discard staged Word candidate',
    fr: 'Abandonner la version Word préparée',
    nl: 'Voorbereide Word-versie verwijderen',
  }[locale];
  const modeNotice = {
    en: 'Finish or discard local edits before using the Word handoff.',
    fr: 'Terminez ou abandonnez les modifications locales avant d’utiliser Word.',
    nl: 'Voltooi of verwerp lokale wijzigingen voordat u Word gebruikt.',
  }[locale];
  const [selectedName, setSelectedName] = useState('');
  const [bytes, setBytes] = useState<Uint8Array | null>(null);
  const [binding, setBinding] = useState<Binding | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [rationale, setRationale] = useState('');
  const [reviewRequestId, setReviewRequestId] = useState<string | null>(null);
  const [reviewSaved, setReviewSaved] = useState(false);
  const [commitRequestId, setCommitRequestId] = useState<string | null>(null);
  const [activeVersion, setActiveVersion] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const controller = useRef<AbortController | null>(null);
  const fileInput = useRef<HTMLInputElement | null>(null);
  const fileGeneration = useRef(0);
  const dirty =
    !activeVersion &&
    Boolean(selectedName || rationale.trim() || commitRequestId);
  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(
    () => () => {
      onDirtyChange(false);
    },
    [onDirtyChange],
  );
  const root = `/v2/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(briefId)}/dossier/editor/native`;

  useEffect(
    () => () => {
      controller.current?.abort();
      controller.current = null;
      fileGeneration.current += 1;
    },
    [],
  );

  function clearCandidate() {
    fileGeneration.current += 1;
    if (fileInput.current) fileInput.current.value = '';
    controller.current?.abort();
    setBytes(null);
    setBinding(null);
    setPreview(null);
    setReviewRequestId(null);
    setReviewSaved(false);
    setCommitRequestId(null);
    setActiveVersion(null);
    setSelectedName('');
    setRationale('');
    setStatus('');
  }
  function changeFile(event: ChangeEvent<HTMLInputElement>) {
    if (disabled || busy || commitRequestId || activeVersion) return;
    // Capture File before resetting the prior input; the selected bytes stay in memory.
    const file = event.target.files?.item(0);
    clearCandidate();
    if (!file) return;
    const generation = fileGeneration.current;
    if (
      !file.name.toLocaleLowerCase().endsWith('.docx') ||
      file.size < 1 ||
      file.size > DOCX_LIMIT
    ) {
      setStatus(
        'Choose one nonempty DOCX up to 5 MiB; unsupported files are refused.',
      );
      return;
    }
    setSelectedName(file.name);
    void (async () => {
      try {
        const data = new Uint8Array(await file.arrayBuffer());
        if (data.length !== file.size)
          throw Error('File changed during selection.');
        const digest = await sha256(data);
        if (generation !== fileGeneration.current) return;
        if (digest === originalSha256)
          throw Error('The original has not been edited.');
        if (!SHA.test(digest)) throw Error('Could not verify DOCX digest.');
        setBytes(data);
        setBinding({
          snapshot_hash: snapshot,
          original_sha256: originalSha256,
          candidate_sha256: digest,
          byte_length: data.byteLength,
        });
        setStatus(
          'DOCX staged in browser memory. Verify changes before review.',
        );
      } catch (error) {
        if (generation !== fileGeneration.current) return;
        setBytes(null);
        setStatus(
          error instanceof Error ? error.message : 'Could not read DOCX.',
        );
      }
    })();
  }

  async function originalDownload() {
    if (busy) return;
    const abort = new AbortController();
    controller.current = abort;
    setBusy(true);
    setStatus('Verifying the preserved original draft…');
    try {
      const source = await api.preservedOriginal(
        `/v2/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(briefId)}/dossier/sources/${encodeURIComponent(briefId)}/original?snapshot_hash=${snapshot}`,
        { sha256: originalSha256, snapshot, length: originalByteLength },
        abort.signal,
      );
      saveLocal(source, 'caseproof-preserved-source-for-word.docx');
      setStatus(
        'Original downloaded. Open it in Microsoft Word and use its full editing and Track Changes interface.',
      );
    } catch (error) {
      setStatus(
        error instanceof Error ? error.message : 'Original unavailable.',
      );
    } finally {
      controller.current = null;
      setBusy(false);
    }
  }

  async function checkCandidate() {
    if (
      !bytes ||
      !binding ||
      busy ||
      commitRequestId ||
      activeVersion ||
      disabled
    )
      return;
    const abort = new AbortController();
    controller.current = abort;
    setBusy(true);
    setPreview(null);
    setReviewSaved(false);
    setReviewRequestId(null);
    setCommitRequestId(null);
    setStatus(
      'Inspecting the Word-authored DOCX against the immutable source…',
    );
    try {
      const result = record(
        await api.nativeWordUpload(
          `${root}/preview`,
          binding,
          bytes,
          abort.signal,
        ),
      );
      if (
        result.schema !== 'caseproof-native-docx-preview-v1' ||
        result.brief_version_id !== briefId ||
        result.snapshot_hash !== snapshot ||
        result.original_sha256 !== originalSha256 ||
        result.candidate_sha256 !== binding.candidate_sha256 ||
        result.byte_length !== binding.byte_length ||
        result.activated !== false ||
        result.evidence_status !== 'unverified' ||
        typeof result.command_sha256 !== 'string' ||
        !SHA.test(result.command_sha256) ||
        !Number.isSafeInteger(result.changed_package_parts) ||
        Number(result.changed_package_parts) < 1 ||
        !Number.isSafeInteger(result.removed_package_parts)
      ) {
        throw Error('Native Word preview is not bound to the current source.');
      }
      setPreview(result as unknown as Preview);
      setStatus(
        'Word-native candidate validated. Compare it with the original before accepting legal responsibility for all changes.',
      );
    } catch (error) {
      setStatus(
        error instanceof Error ? error.message : 'Word candidate rejected.',
      );
    } finally {
      controller.current = null;
      setBusy(false);
    }
  }

  async function saveReview() {
    if (
      !binding ||
      !preview ||
      busy ||
      rationale.trim().length < 10 ||
      activeVersion
    )
      return;
    const id = reviewRequestId ?? crypto.randomUUID();
    setReviewRequestId(id); // Same durable request ID on lost acknowledgement.
    setBusy(true);
    setStatus('Saving the exact human document-wide approval…');
    try {
      const reply = record(
        await api.post(
          `${root}/review`,
          { ...binding, review_request_id: id, rationale: rationale.trim() },
          undefined,
          { snapshot, idempotencyKey: id },
        ),
      );
      if (
        reply.schema !== 'caseproof-native-docx-review-v1' ||
        reply.review_request_id !== id ||
        reply.candidate_sha256 !== preview.candidate_sha256 ||
        reply.command_sha256 !== preview.command_sha256 ||
        reply.saved !== true ||
        reply.activated !== false
      ) {
        throw Error('Document-wide review receipt could not be verified.');
      }
      setReviewSaved(true);
      setStatus(
        'Signed whole-document review saved. No edited draft is active.',
      );
    } catch (error) {
      setStatus(
        (error instanceof Error ? error.message : 'Review unavailable.') +
          ' Retry the same review request ID; do not create a new approval.',
      );
    } finally {
      setBusy(false);
    }
  }

  function finishVersion(reply: unknown) {
    const value = record(reply);
    if (
      value.schema !== 'caseproof-native-docx-commit-v1' ||
      value.state !== 'active' ||
      value.requires_recheck !== true ||
      typeof value.version_id !== 'string' ||
      !UUID.test(value.version_id)
    ) {
      throw Error('DOCX version activation receipt was not verified.');
    }
    setActiveVersion(value.version_id);
    onActivated(value.version_id);
    setStatus(
      'Word-authored version activated after trusted storage readback. Recheck is mandatory.',
    );
  }

  async function commit() {
    if (
      !bytes ||
      !binding ||
      !reviewSaved ||
      !reviewRequestId ||
      busy ||
      activeVersion
    )
      return;
    const id = commitRequestId ?? crypto.randomUUID();
    setCommitRequestId(id); // Never replace after a lost response.
    const abort = new AbortController();
    controller.current = abort;
    setBusy(true);
    setStatus('Reserving and verifying the approved Word DOCX version…');
    try {
      finishVersion(
        await api.nativeWordUpload(
          `${root}/commit`,
          binding,
          bytes,
          abort.signal,
          { requestId: id, reviewId: reviewRequestId },
        ),
      );
    } catch (error) {
      setStatus(
        (error instanceof Error ? error.message : 'Commit outcome unknown.') +
          ' Reconcile the same request ID before any new operation.',
      );
    } finally {
      controller.current = null;
      setBusy(false);
    }
  }

  async function reconcile() {
    if (
      !binding ||
      !commitRequestId ||
      !reviewRequestId ||
      busy ||
      activeVersion
    )
      return;
    setBusy(true);
    setStatus('Reading the exact durable DOCX edit status…');
    try {
      const value = record(
        await api.post(`${root}/status`, {
          ...binding,
          review_request_id: reviewRequestId,
          request_id: commitRequestId,
        }),
      );
      if (value.schema !== 'caseproof-native-docx-status-v1')
        throw Error('Unexpected Word edit recovery response.');
      if (
        value.state === 'active' &&
        typeof value.version_id === 'string' &&
        UUID.test(value.version_id)
      ) {
        setActiveVersion(value.version_id);
        onActivated(value.version_id);
        setStatus('Activation reconciled. Recheck the new draft.');
      } else if (value.state === 'reserved') {
        setStatus(
          'DOCX is reserved. Retry the identical commit to finish storage readback.',
        );
      } else if (value.state === 'absent') {
        setStatus(
          'No commit exists yet. The saved review can be submitted using the same request ID.',
        );
      } else throw Error('Unknown edit status; do not alter the file.');
    } catch (error) {
      setStatus(
        error instanceof Error
          ? error.message
          : 'Could not verify Word commit status.',
      );
    } finally {
      setBusy(false);
    }
  }

  async function recheckActivatedWordDraft() {
    if (!activeVersion || busy) return;
    setBusy(true);
    setStatus('Rechecking the activated DOCX; prior decisions remain stale…');
    try {
      const report = record(
        await api.post(
          `/v2/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(activeVersion)}/dossier/recheck`,
          {},
        ),
      );
      if (
        report.case_id !== caseId ||
        report.brief_id !== activeVersion ||
        typeof report.snapshot_hash !== 'string' ||
        !SHA.test(report.snapshot_hash)
      )
        throw Error('Recheck did not bind to the activated draft.');
      void navigate(
        `/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(activeVersion)}?snapshot=${report.snapshot_hash}`,
      );
    } catch (error) {
      setStatus(
        error instanceof Error ? error.message : 'Recheck unavailable.',
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="docx-word-handoff" aria-label={t('ariaWordHandoff')}>
      <div className="docx-word-heading">
        <div>
          <p className="docx-eyebrow">
            {copy('Full Word interface · native Office')}
          </p>
          <h2>{copy('Author in Microsoft Word, verify in CaseProof')}</h2>
          <p>
            {copy(
              'Use real Word typography, tables, textboxes, comments, images and Track Changes. CaseProof never rewrites the selected DOCX or treats the document as evidence until a separate signed review.',
            )}
          </p>
        </div>
      </div>
      {disabled && <p role="note">{modeNotice}</p>}
      <fieldset disabled={disabled} className="docx-local-tools">
        <div className="docx-word-actions">
          <button disabled={busy} onClick={() => void originalDownload()}>
            {copy('1. Download preserved DOCX for Word')}
          </button>
          <label htmlFor="word-edited-docx">
            {copy('2. Choose Word-edited DOCX')}
          </label>
          <input
            id="word-edited-docx"
            ref={fileInput}
            type="file"
            accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            disabled={
              busy || Boolean(commitRequestId) || Boolean(activeVersion)
            }
            onChange={changeFile}
          />
          <button
            disabled={
              !bytes ||
              !binding ||
              busy ||
              Boolean(commitRequestId) ||
              Boolean(activeVersion)
            }
            onClick={() => void checkCandidate()}
          >
            {copy('3. Inspect imported Word document')}
          </button>
        </div>
        {selectedName && (
          <p>
            {copy('Selected file:')}
            <strong>{selectedName}</strong>
            <button
              type="button"
              disabled={busy || Boolean(commitRequestId)}
              onClick={clearCandidate}
            >
              {discardLabel}
            </button>
          </p>
        )}
        {status && (
          <p role="status" className="docx-editor-status">
            {copy(status)}
          </p>
        )}
        {preview && (
          <div className="docx-word-review">
            <p>
              <strong>{preview.changed_package_parts}</strong>
              {copy('modified DOCX package parts;')}
              <strong>{preview.removed_package_parts}</strong> removed. All
              changes require human review.
            </p>
            <p className="docx-mono">
              {copy('Candidate SHA-256:')} {preview.candidate_sha256}
            </p>
            <label htmlFor="native-word-rationale">
              {copy('Human full-document review rationale')}
            </label>
            <textarea
              id="native-word-rationale"
              rows={3}
              maxLength={2000}
              value={rationale}
              disabled={busy || reviewSaved || Boolean(activeVersion)}
              onChange={(event) => {
                setRationale(event.target.value);
                setReviewRequestId(null);
                setReviewSaved(false);
                setCommitRequestId(null);
              }}
            />
            <div className="docx-word-actions">
              <button
                disabled={
                  busy ||
                  reviewSaved ||
                  Boolean(activeVersion) ||
                  rationale.trim().length < 10
                }
                onClick={() => void saveReview()}
              >
                {reviewRequestId
                  ? copy('Retry exact approval')
                  : copy('4. Save whole-document review')}
              </button>
              <button
                disabled={busy || !reviewSaved || Boolean(activeVersion)}
                onClick={() => void commit()}
              >
                {commitRequestId
                  ? copy('Retry identical commit')
                  : copy('5. Commit reviewed Word DOCX')}
              </button>
              <button
                disabled={busy || !commitRequestId || Boolean(activeVersion)}
                onClick={() => void reconcile()}
              >
                {copy('Reconcile signed commit')}
              </button>
            </div>
            {reviewSaved && !activeVersion && (
              <p role="status">
                {copy(
                  'Document-wide approval saved. The candidate has not been activated until the commit succeeds.',
                )}
              </p>
            )}
            {activeVersion && (
              <button
                disabled={busy}
                onClick={() => void recheckActivatedWordDraft()}
              >
                {copy('6. Recheck activated draft')}
              </button>
            )}
            {activeVersion && (
              <div
                className="docx-word-recheck-parity"
                aria-label={t('ariaWordRoundtripParity')}
              >
                <p className="docx-mono">
                  Activated DOCX version: {activeVersion}. Run the mandatory
                  recheck.
                </p>
                <p className="small">
                  <span className="pill" data-tone="info">
                    ↻ {t('wordRoundtripNoTransfer')}
                  </span>
                </p>
              </div>
            )}
          </div>
        )}
      </fieldset>
      <p className="docx-word-note">
        {copy(
          'No browser Word-like renderer or external office service is implied. This is the real Microsoft Word authoring experience with a signed CaseProof import. Microsoft Word and LibreOffice fidelity must be accepted by practitioners before legal production release.',
        )}
      </p>
    </section>
  );
}
