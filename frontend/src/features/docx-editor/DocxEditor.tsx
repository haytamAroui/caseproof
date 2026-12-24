import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import type { ApiClient } from '../../shared/api';
import { useSession } from '../../shared/session';
import { useLocale } from '../../shared/i18n';
import { editorText } from './editorText';
import { Notice, UnsavedChanges, useRegisterDirty } from '../../shared/ui';
import { NativeWordHandoff } from './NativeWordHandoff';
import './DocxEditor.css';

type Block = {
  part: string;
  paragraph_index: number;
  kind: 'body' | 'table' | 'textbox' | 'story' | 'unsupported';
  text: string;
  text_sha256: string;
  editable: boolean;
};
type Blocks = {
  original_sha256: string;
  original_byte_length: number;
  snapshot_hash: string;
  total: number;
  editable_count: number;
  blocks: Block[];
  has_more: boolean;
};
type Revision = {
  part: string;
  revision_id: number;
  kind: 'inserted' | 'deleted';
  author: string;
  timestamp: string;
  text_sha256: string;
};
type Edit = {
  part: string;
  paragraph_index: number;
  expected_text_sha256: string;
  before: string;
  after: string;
  track_changes: boolean;
};
type Decision = {
  part: string;
  revision_id: number;
  action: 'accept' | 'reject';
};
type Command = {
  snapshot_hash: string;
  original_sha256: string;
  timestamp: string;
  edits: Edit[];
  decisions: Decision[];
};
type Preview = {
  derivative_sha256: string;
  derivative_byte_length: number;
  operations_count: number;
};
const sha = /^[0-9a-f]{64}$/;
const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function object(x: unknown): Record<string, unknown> {
  if (!x || typeof x !== 'object' || Array.isArray(x))
    throw Error('The editor response is not a verified object.');
  return x as Record<string, unknown>;
}
function parseBlocks(
  x: unknown,
  scope: { briefId: string; snapshot: string },
): Blocks {
  const v = object(x);
  if (
    v.schema !== 'caseproof-docx-editor-blocks-v1' ||
    v.brief_version_id !== scope.briefId ||
    v.snapshot_hash !== scope.snapshot ||
    typeof v.original_sha256 !== 'string' ||
    !sha.test(v.original_sha256) ||
    typeof v.original_byte_length !== 'number' ||
    !Number.isInteger(v.original_byte_length) ||
    v.original_byte_length < 1 ||
    v.original_byte_length > 5_242_880 ||
    !Number.isInteger(v.total) ||
    !Number.isInteger(v.editable_count) ||
    typeof v.has_more !== 'boolean' ||
    !Array.isArray(v.blocks) ||
    v.blocks.length > 20
  )
    throw Error('The editor source version could not be validated.');
  const blocks = v.blocks.map((raw: unknown) => {
    const row = object(raw);
    if (
      typeof row.part !== 'string' ||
      !/^word\/(?:document|header[0-9]+|footer[0-9]+|footnotes|endnotes)\.xml$/.test(
        row.part,
      ) ||
      typeof row.paragraph_index !== 'number' ||
      !Number.isInteger(row.paragraph_index) ||
      row.paragraph_index < 0 ||
      row.paragraph_index > 2999 ||
      !['body', 'table', 'textbox', 'story', 'unsupported'].includes(
        String(row.kind),
      ) ||
      typeof row.text !== 'string' ||
      row.text.length > 20000 ||
      typeof row.text_sha256 !== 'string' ||
      !sha.test(row.text_sha256) ||
      typeof row.editable !== 'boolean'
    )
      throw Error('One or more editor blocks are invalid.');
    return row as unknown as Block;
  });
  return {
    original_sha256: v.original_sha256,
    original_byte_length: v.original_byte_length as number,
    snapshot_hash: v.snapshot_hash as string,
    total: v.total as number,
    editable_count: v.editable_count as number,
    blocks,
    has_more: v.has_more,
  };
}
function parseRevisions(
  x: unknown,
  briefId: string,
  snapshot: string,
  original: string,
): Revision[] {
  const v = object(x);
  if (
    v.schema !== 'caseproof-docx-editor-revisions-v1' ||
    v.brief_version_id !== briefId ||
    v.snapshot_hash !== snapshot ||
    v.original_sha256 !== original ||
    !Array.isArray(v.revisions) ||
    v.revisions.length > 3000
  )
    throw Error('Word revision data does not match the current draft.');
  return v.revisions.map((entry: unknown) => {
    const r = object(entry);
    if (
      typeof r.part !== 'string' ||
      !/^word\/(?:document|header[0-9]+|footer[0-9]+|footnotes|endnotes)\.xml$/.test(
        r.part,
      ) ||
      typeof r.revision_id !== 'number' ||
      !Number.isInteger(r.revision_id) ||
      r.revision_id < 0 ||
      !['inserted', 'deleted'].includes(String(r.kind)) ||
      typeof r.author !== 'string' ||
      typeof r.timestamp !== 'string' ||
      typeof r.text_sha256 !== 'string' ||
      !sha.test(r.text_sha256)
    )
      throw Error('Word revision identity is invalid.');
    return r as unknown as Revision;
  });
}
function parsePreview(x: unknown, command: Command, briefId: string): Preview {
  const v = object(x);
  if (
    v.schema !== 'caseproof-docx-editor-preview-v1' ||
    v.brief_version_id !== briefId ||
    v.snapshot_hash !== command.snapshot_hash ||
    v.original_sha256 !== command.original_sha256 ||
    typeof v.derivative_sha256 !== 'string' ||
    !sha.test(v.derivative_sha256) ||
    typeof v.derivative_byte_length !== 'number' ||
    !Number.isInteger(v.derivative_byte_length) ||
    v.derivative_byte_length < 1 ||
    v.derivative_byte_length > 5_242_880 ||
    v.operations_count !== command.edits.length + command.decisions.length ||
    v.committed !== false ||
    v.activated !== false ||
    v.requires_document_scoped_review_and_import !== true ||
    v.requires_recheck !== true
  )
    throw Error('The candidate receipt cannot be trusted.');
  return {
    derivative_sha256: v.derivative_sha256,
    derivative_byte_length: v.derivative_byte_length,
    operations_count: v.operations_count as number,
  };
}
const keyFor = (b: { part: string; paragraph_index: number }) =>
  `${b.part}#${b.paragraph_index}`;
const revisionKey = (r: { part: string; revision_id: number }) =>
  `${r.part}#revision-${r.revision_id}`;

export function DocxEditor({ api }: { api: ApiClient }) {
  const { caseId = '', briefId = '' } = useParams();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const snapshot = params.get('snapshot') ?? '';
  const session = useSession();
  const { locale } = useLocale();
  const copy = (key: string) => editorText(locale, key);
  const activeCopy = {
    en: {
      heading: 'New draft activated',
      version: 'Activated draft version',
      warning:
        'Mandatory recheck of this exact new revision. Prior decisions remain stale.',
      action: 'Recheck activated draft',
    },
    fr: {
      heading: 'Nouvelle version activée',
      version: 'Version activée',
      warning:
        'Revérification obligatoire de cette nouvelle version exacte. Les anciennes décisions restent périmées.',
      action: 'Revérifier la version activée',
    },
    nl: {
      heading: 'Nieuwe versie geactiveerd',
      version: 'Geactiveerde versie',
      warning:
        'Verplichte hercontrole van deze exacte nieuwe versie. Eerdere beslissingen blijven vervallen.',
      action: 'Geactiveerde versie hercontroleren',
    },
  }[locale];
  const valid = uuid.test(caseId) && uuid.test(briefId) && sha.test(snapshot);
  const root = `/v2/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(briefId)}/dossier/editor`;
  const [page, setPage] = useState(0);
  const [edits, setEdits] = useState<Record<string, Edit>>({});
  const [decisions, setDecisions] = useState<Record<string, Decision>>({});
  const [tracking, setTracking] = useState(true);
  const [prepared, setPrepared] = useState<{
    command: Command;
    receipt: Preview;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [rationale, setRationale] = useState('');
  const [reviewId, setReviewId] = useState<string | null>(null);
  const [reviewSaved, setReviewSaved] = useState(false);
  const [commitId, setCommitId] = useState<string | null>(null);
  const [commitUnknown, setCommitUnknown] = useState(false);
  const [committedVersion, setCommittedVersion] = useState<string | null>(null);
  const [nativeDirty, setNativeDirty] = useState(false);
  const request = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      request.current?.abort();
      request.current = null;
    },
    [],
  );

  const source = useQuery({
    queryKey: [
      'docx-editor-blocks',
      session.epoch,
      caseId,
      briefId,
      snapshot,
      page,
    ],
    queryFn: async ({ signal }) => {
      const response = await api.get(
        `${root}/blocks?snapshot_hash=${snapshot}&offset=${page * 20}&limit=20`,
        signal,
      );
      return parseBlocks(response, { briefId, snapshot });
    },
    enabled: valid && session.connected && !committedVersion,
  });

  const revisions = useQuery({
    queryKey: [
      'docx-editor-revisions',
      session.epoch,
      caseId,
      briefId,
      snapshot,
    ],
    queryFn: ({ signal }) =>
      api.get(`${root}/revisions?snapshot_hash=${snapshot}`, signal),
    enabled:
      valid && session.connected && source.isSuccess && !committedVersion,
  });
  const parsedRevisions = (() => {
    if (!source.data || !revisions.data) return [] as Revision[];
    try {
      return parseRevisions(
        revisions.data,
        briefId,
        snapshot,
        source.data.original_sha256,
      );
    } catch {
      return [] as Revision[];
    }
  })();
  const revisionMismatch =
    revisions.isSuccess &&
    source.data !== undefined &&
    (() => {
      try {
        parseRevisions(
          revisions.data,
          briefId,
          snapshot,
          source.data.original_sha256,
        );
        return false;
      } catch {
        return true;
      }
    })();

  const changed = Object.values(edits).filter(
    (edit) => edit.after !== edit.before,
  );
  const selectedRevisions = Object.values(decisions);
  const mixed = changed.length > 0 && selectedRevisions.length > 0;
  const dirty =
    !committedVersion &&
    (changed.length > 0 ||
      selectedRevisions.length > 0 ||
      rationale.trim().length > 0 ||
      commitUnknown);
  const registered = useRegisterDirty(
    'docx-editor:' + briefId + ':' + snapshot,
    dirty || nativeDirty,
    'page',
  );
  const ready =
    !busy &&
    !commitUnknown &&
    !nativeDirty &&
    !mixed &&
    !revisionMismatch &&
    source.isSuccess &&
    ((changed.length > 0 && changed.length <= 40) ||
      (selectedRevisions.length > 0 && selectedRevisions.length <= 40));

  function clearApproval() {
    setRationale('');
    setReviewId(null);
    setReviewSaved(false);
    setCommitId(null);
    setCommitUnknown(false);
    setCommittedVersion(null);
  }
  function setBlock(block: Block, after: string) {
    if (busy || commitUnknown || nativeDirty || committedVersion) return;
    clearApproval();
    setPrepared(null);
    setNotice('');
    setEdits((previous) => {
      const next = { ...previous };
      const key = keyFor(block);
      if (after === block.text) delete next[key];
      else
        next[key] = {
          part: block.part,
          paragraph_index: block.paragraph_index,
          expected_text_sha256: block.text_sha256,
          before: block.text,
          after,
          track_changes: tracking,
        };
      return next;
    });
  }
  function setRevision(revision: Revision, action: '' | 'accept' | 'reject') {
    if (busy || commitUnknown || nativeDirty || committedVersion) return;
    clearApproval();
    setPrepared(null);
    setDecisions((previous) => {
      const next = { ...previous };
      if (!action) delete next[revisionKey(revision)];
      else
        next[revisionKey(revision)] = {
          part: revision.part,
          revision_id: revision.revision_id,
          action,
        };
      return next;
    });
  }
  async function preview() {
    if (!ready || !source.data) return;
    setBusy(true);
    setPrepared(null);
    clearApproval();
    setNotice('');
    const command: Command = {
      snapshot_hash: snapshot,
      original_sha256: source.data.original_sha256,
      timestamp: new Date().toISOString().slice(0, 19) + '+00:00',
      edits: changed,
      decisions: selectedRevisions,
    };
    try {
      const received = await api.post(`${root}/preview`, command, undefined, {
        snapshot,
      });
      setPrepared({
        command,
        receipt: parsePreview(received, command, briefId),
      });
      setNotice(
        'Source-bound candidate prepared. No change has been committed.',
      );
    } catch (error) {
      setNotice(
        error instanceof Error
          ? error.message
          : 'The editor preview was refused.',
      );
    } finally {
      setBusy(false);
    }
  }
  async function download() {
    if (!prepared || busy) return;
    setBusy(true);
    setNotice('Checking and downloading the exact prepared candidate…');
    const controller = new AbortController();
    request.current = controller;
    let url: string | null = null;
    try {
      const bytes = await api.editorCandidate(
        `${root}/candidate`,
        prepared.command,
        {
          sha256: prepared.receipt.derivative_sha256,
          byte_length: prepared.receipt.derivative_byte_length,
        },
        controller.signal,
      );
      const file = new Blob([new Uint8Array(bytes)], {
        type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      });
      url = URL.createObjectURL(file);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'caseproof-uncommitted-edited-candidate.docx';
      link.click();
      setNotice(
        'Candidate downloaded and SHA-256 checked. It is NOT a reviewed or activated draft. Use a separately authorized import and recheck.',
      );
    } catch (error) {
      setNotice(
        error instanceof Error ? error.message : 'Candidate download failed.',
      );
    } finally {
      if (url) {
        const value = url;
        setTimeout(() => URL.revokeObjectURL(value), 1000);
      }
      request.current = null;
      setBusy(false);
    }
  }

  async function saveDocumentReview() {
    if (!prepared || busy || rationale.trim().length < 10 || committedVersion)
      return;
    const id = reviewId ?? crypto.randomUUID();
    setReviewId(id);
    setBusy(true);
    setNotice('Requesting a signed whole-document review receipt…');
    try {
      const reply = object(
        await api.post(
          `${root}/review`,
          {
            ...prepared.command,
            review_request_id: id,
            rationale: rationale.trim(),
          },
          undefined,
          { snapshot, idempotencyKey: id },
        ),
      );
      if (
        reply.schema !== 'caseproof-document-editor-review-v1' ||
        reply.review_request_id !== id ||
        reply.candidate_sha256 !== prepared.receipt.derivative_sha256 ||
        reply.persisted !== true ||
        reply.activated !== false ||
        reply.requires_separate_commit !== true ||
        typeof reply.command_sha256 !== 'string' ||
        !sha.test(reply.command_sha256)
      )
        throw Error('The document-review receipt could not be verified.');
      setReviewSaved(true);
      setNotice(
        'Human document review recorded. No new version is yet active.',
      );
    } catch (error) {
      setNotice(
        (error instanceof Error ? error.message : 'Review outcome unknown.') +
          ' Only the same review request ID can be reconciled.',
      );
    } finally {
      setBusy(false);
    }
  }

  function durableCommand(id: string) {
    if (!prepared || !reviewId) throw Error('Saved document review required.');
    return { ...prepared.command, review_request_id: reviewId, request_id: id };
  }
  function activateVersion(version: string) {
    if (!uuid.test(version) || version === briefId)
      throw Error('The activated draft receipt is not trustworthy.');
    setCommittedVersion(version);
    setCommitUnknown(false);
    setEdits({});
    setDecisions({});
    setPrepared(null);
    setRationale('');
    setReviewSaved(false);
    setReviewId(null);
    setCommitId(null);
    setNativeDirty(false);
    setNotice('');
  }
  function completeCommit(x: unknown) {
    const reply = object(x);
    if (
      reply.schema !== 'caseproof-document-editor-commit-v1' ||
      reply.state !== 'active' ||
      reply.committed !== true ||
      reply.requires_recheck !== true ||
      typeof reply.version_id !== 'string' ||
      !uuid.test(reply.version_id)
    )
      throw Error('The activated draft receipt is not trustworthy.');
    activateVersion(reply.version_id);
  }
  async function commitDocumentEdit() {
    if (!reviewSaved || !reviewId || !prepared || busy || committedVersion)
      return;
    const id = commitId ?? crypto.randomUUID();
    setCommitId(id);
    setCommitUnknown(true);
    setBusy(true);
    setNotice('Saving and readback-verifying the reviewed new DOCX version…');
    try {
      const result = await api.post(
        `${root}/commit`,
        durableCommand(id),
        undefined,
        { snapshot, idempotencyKey: id },
      );
      completeCommit(result);
    } catch (error) {
      setNotice(
        (error instanceof Error ? error.message : 'Commit not acknowledged.') +
          ' Operation outcome may be unknown. Reconcile the same request ID.',
      );
    } finally {
      setBusy(false);
    }
  }
  async function reconcileDocumentEdit() {
    if (!reviewSaved || !commitId || !prepared || busy || committedVersion)
      return;
    setBusy(true);
    setNotice('Reading durable status for the exact request ID…');
    try {
      const status = object(
        await api.post(`${root}/status`, durableCommand(commitId)),
      );
      if (status.schema !== 'caseproof-document-editor-status-v1')
        throw Error('The operation status is not a supported receipt.');
      if (status.state === 'active') {
        if (
          typeof status.version_id !== 'string' ||
          !uuid.test(status.version_id)
        )
          throw Error('Activated version ID is missing.');
        activateVersion(status.version_id);
      } else if (status.state === 'reserved') {
        setCommitUnknown(true);
        setNotice(
          'Reserved but not activated. Retry the identical commit, not a new edit.',
        );
      } else if (status.state === 'absent') {
        setCommitUnknown(false);
        setNotice(
          'No durable operation exists. The existing review may still be used.',
        );
      } else throw Error('Unknown document-edit status.');
    } catch (error) {
      setNotice(
        error instanceof Error
          ? error.message
          : 'Could not reconcile the operation.',
      );
    } finally {
      setBusy(false);
    }
  }
  async function recheckActivatedDraft() {
    if (!committedVersion || busy) return;
    setBusy(true);
    try {
      const report = object(
        await api.post(
          `/v2/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(committedVersion)}/dossier/recheck`,
          {},
        ),
      );
      if (
        report.case_id !== caseId ||
        report.brief_id !== committedVersion ||
        typeof report.snapshot_hash !== 'string' ||
        !sha.test(report.snapshot_hash)
      )
        throw Error('Recheck did not confirm the activated version.');
      void navigate(
        `/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(committedVersion)}?snapshot=${report.snapshot_hash}`,
      );
    } catch (error) {
      setNotice(
        error instanceof Error
          ? error.message
          : 'Recheck unavailable; previous decisions remain stale.',
      );
    } finally {
      setBusy(false);
    }
  }

  if (!valid)
    return (
      <Notice error>
        {copy('Provide a valid matter, draft version and snapshot.')}
      </Notice>
    );
  if (committedVersion)
    return (
      <section
        className="docx-editor docx-activated"
        aria-label={activeCopy.heading}
      >
        <h1>{activeCopy.heading}</h1>
        <p>
          {activeCopy.version}: <code>{committedVersion}</code>
        </p>
        <Notice>{activeCopy.warning}</Notice>
        <button
          className="button"
          disabled={busy}
          onClick={() => void recheckActivatedDraft()}
        >
          {activeCopy.action}
        </button>
        {notice && <Notice error>{copy(notice)}</Notice>}
      </section>
    );
  if (source.isPending)
    return <Notice>{copy('Opening source-bound document blocks…')}</Notice>;
  if (source.isError)
    return <Notice error>{copy(source.error.message)}</Notice>;

  return (
    <section
      className="docx-editor"
      aria-label={copy('Structured Word candidate editor')}
    >
      <header className="docx-editor-heading">
        <div>
          <p className="docx-eyebrow">
            {copy('CaseProof · DOCX candidate workspace')}
          </p>
          <h1>{copy('Edit the preserved draft')}</h1>
          <p>
            {copy(
              'Word paragraphs, ordinary tables, supported textboxes and textual tracked changes. No source document is overwritten.',
            )}
          </p>
          <Link
            to={`/matters/${caseId}/briefs/${briefId}?snapshot=${snapshot}`}
          >
            {copy('Return to evidence review')}
          </Link>
        </div>
      </header>
      <fieldset
        disabled={busy || commitUnknown || nativeDirty}
        className="docx-local-tools"
      >
        <div
          className="docx-ribbon"
          role="group"
          aria-label={copy('Candidate editing tools')}
        >
          <label>
            <input
              type="checkbox"
              checked={tracking}
              onChange={(event) => {
                setTracking(event.target.checked);
                clearApproval();
                setPrepared(null);
                setEdits((old) =>
                  Object.fromEntries(
                    Object.entries(old).map(([key, edit]) => [
                      key,
                      { ...edit, track_changes: event.target.checked },
                    ]),
                  ),
                );
              }}
            />
            {copy('Track changes in Word')}
          </label>
          <button disabled={!ready} onClick={() => void preview()}>
            {busy ? copy('Checking…') : copy('Preview edits')}
          </button>
          <button disabled={!prepared || busy} onClick={() => void download()}>
            {copy('Download DOCX candidate')}
          </button>
          <button
            disabled={busy || (!changed.length && !selectedRevisions.length)}
            onClick={() => {
              setEdits({});
              setDecisions({});
              setPrepared(null);
              clearApproval();
              setNotice('Unsaved local changes discarded.');
            }}
          >
            {copy('Discard local edits')}
          </button>
        </div>
      </fieldset>
      <div className="docx-scope-note" role="note">
        <strong>{copy('Candidate only.')}</strong>
        {copy(
          'This is a structured text editor, not a pixel-faithful Word renderer. Complex structures abstain. Download does not commit, approve, activate or recheck a legal document.',
        )}
      </div>
      {notice && (
        <p className="docx-editor-status" role="status">
          {copy(notice)}
        </p>
      )}
      <NativeWordHandoff
        api={api}
        caseId={caseId}
        briefId={briefId}
        snapshot={snapshot}
        originalSha256={source.data.original_sha256}
        originalByteLength={source.data.original_byte_length}
        disabled={dirty || busy}
        onDirtyChange={setNativeDirty}
        onActivated={(version) => {
          activateVersion(version);
        }}
      />
      {!registered && <UnsavedChanges dirty={dirty || nativeDirty} />}
      <fieldset
        disabled={busy || commitUnknown || nativeDirty}
        className="docx-local-tools"
      >
        <div className="docx-editor-layout">
          <aside
            className="docx-editor-sidebar"
            aria-label={copy('Document summary')}
          >
            <h2>{copy('Source identity')}</h2>
            <p>
              <strong>{source.data.total}</strong> {copy('blocks')} ·{' '}
              <strong>{source.data.editable_count}</strong>
              {copy('text-editable')}
            </p>
            <p className="docx-mono">SHA-256: {source.data.original_sha256}</p>
            <p className="docx-mono">Snapshot: {snapshot}</p>
            <p>
              {changed.length} {copy('staged replacements')} ·{' '}
              {selectedRevisions.length} revision decisions
            </p>
            {mixed && (
              <Notice error>
                {copy(
                  'Text replacements and revision decisions must be prepared separately.',
                )}
              </Notice>
            )}
            {changed.length > 40 && (
              <Notice error>{copy('At most 40 edits per candidate.')}</Notice>
            )}
            <h2>{copy('Review boundary')}</h2>
            <p>
              {copy(
                'A new document-wide authorization, durable import and independent recheck are required before this candidate becomes a CaseProof version.',
              )}
            </p>
          </aside>
          <section
            className="docx-editor-document"
            aria-label={copy('Editable DOCX text blocks')}
          >
            <div className="docx-editor-toolbar">
              <h2>{copy('Document text')}</h2>
              <span>
                Blocks {page * 20 + 1}–
                {Math.min((page + 1) * 20, source.data.total)}
              </span>
            </div>
            {source.data.blocks.map((block) => (
              <article key={keyFor(block)} className="docx-block">
                <header>
                  <span className="docx-kind">{block.kind}</span>
                  <small>
                    {block.part} · {copy('Paragraph')}{' '}
                    {block.paragraph_index + 1}
                  </small>
                  {!block.editable && (
                    <span className="docx-unsupported">
                      {copy('Unsupported for editing')}
                    </span>
                  )}
                </header>
                <label htmlFor={`edit-${keyFor(block)}`}>
                  {copy('Source-bound paragraph')}
                </label>
                <textarea
                  id={`edit-${keyFor(block)}`}
                  value={edits[keyFor(block)]?.after ?? block.text}
                  disabled={!block.editable || busy}
                  maxLength={20000}
                  rows={Math.min(
                    10,
                    Math.max(2, Math.ceil(block.text.length / 90)),
                  )}
                  onChange={(event) => setBlock(block, event.target.value)}
                />
                {edits[keyFor(block)] && (
                  <p className="docx-changed">
                    {copy('Locally modified')} ·{' '}
                    {tracking
                      ? copy('Tracked replacement')
                      : copy('Direct replacement')}
                  </p>
                )}
              </article>
            ))}
            <nav
              aria-label={copy('Document block pagination')}
              className="docx-page-nav"
            >
              <button
                disabled={page === 0 || busy}
                onClick={() => setPage((p) => p - 1)}
              >
                {copy('Previous blocks')}
              </button>
              <span>
                {copy('Page')} {page + 1} {copy('of')}{' '}
                {Math.max(1, Math.ceil(source.data.total / 20))}
              </span>
              <button
                disabled={!source.data.has_more || busy}
                onClick={() => setPage((p) => p + 1)}
              >
                {copy('Next blocks')}
              </button>
            </nav>
          </section>
          <aside
            className="docx-editor-revisions"
            aria-label={copy('Native Word revision review')}
          >
            <h2>{copy('Tracked changes')}</h2>
            {revisions.isPending && (
              <p>{copy('Reading revision identities…')}</p>
            )}
            {revisions.isError && (
              <Notice error>{copy('Revision inventory unavailable.')}</Notice>
            )}
            {revisionMismatch && (
              <Notice error>
                {copy('Revision receipt does not match this document.')}
              </Notice>
            )}
            {!revisions.isPending &&
              !revisions.isError &&
              !revisionMismatch &&
              parsedRevisions.length === 0 && (
                <p>{copy('No native textual revisions identified.')}</p>
              )}
            {!revisionMismatch &&
              parsedRevisions.map((row) => (
                <div key={revisionKey(row)} className="docx-revision">
                  <strong>
                    {row.kind === 'inserted'
                      ? copy('Insertion')
                      : copy('Deletion')}{' '}
                    #{row.revision_id}
                  </strong>
                  <small>{row.part}</small>
                  <small>
                    {row.author} · {row.timestamp}
                  </small>
                  <label>
                    {copy('Decision')}
                    <select
                      value={decisions[revisionKey(row)]?.action ?? ''}
                      disabled={busy}
                      onChange={(event) =>
                        setRevision(
                          row,
                          event.target.value as '' | 'accept' | 'reject',
                        )
                      }
                    >
                      <option value="">{copy('Keep unresolved')}</option>
                      <option value="accept">{copy('Accept')}</option>
                      <option value="reject">{copy('Reject')}</option>
                    </select>
                  </label>
                </div>
              ))}
          </aside>
        </div>
      </fieldset>
      {prepared && (
        <section
          className="docx-approval"
          aria-label={copy('Document-wide review and activation')}
        >
          <h2>{copy('Document-wide review and activation')}</h2>
          <p>
            {copy(
              'These consequential actions require an independently approved, actor-scoped document-review database contract. If it is unavailable, CaseProof refuses the request and preserves the original.',
            )}
          </p>
          <label htmlFor="docx-approval-rationale">
            {copy('Human review rationale (required)')}
          </label>
          <textarea
            id="docx-approval-rationale"
            rows={3}
            minLength={10}
            maxLength={2000}
            value={rationale}
            disabled={
              busy ||
              commitUnknown ||
              nativeDirty ||
              reviewSaved ||
              Boolean(committedVersion)
            }
            onChange={(event) => {
              setRationale(event.target.value);
              setReviewId(null);
              setReviewSaved(false);
              setCommitId(null);
              setCommitUnknown(false);
            }}
          />
          <div className="docx-approval-actions">
            <button
              disabled={
                busy ||
                commitUnknown ||
                nativeDirty ||
                reviewSaved ||
                rationale.trim().length < 10 ||
                Boolean(committedVersion)
              }
              onClick={() => void saveDocumentReview()}
            >
              {reviewId
                ? copy('Reconcile exact review request')
                : copy('Save document-wide human review')}
            </button>
            <button
              disabled={
                busy || nativeDirty || !reviewSaved || Boolean(committedVersion)
              }
              onClick={() => void commitDocumentEdit()}
            >
              {commitUnknown
                ? copy('Retry identical commit')
                : copy('Commit reviewed new draft')}
            </button>
            <button
              disabled={
                busy || !reviewSaved || !commitId || Boolean(committedVersion)
              }
              onClick={() => void reconcileDocumentEdit()}
            >
              {copy('Reconcile durable commit status')}
            </button>
          </div>
          {reviewSaved && (
            <p role="status">{copy('Saved document-wide review confirmed.')}</p>
          )}
        </section>
      )}
      {prepared && (
        <section
          className="docx-preview-receipt"
          aria-label={copy('Candidate preview receipt')}
        >
          <h2>{copy('Prepared derivative')}</h2>
          <p>
            {prepared.receipt.operations_count} {copy('operation(s)')},{' '}
            {prepared.receipt.derivative_byte_length.toLocaleString(
              locale === 'en' ? 'en-GB' : locale + '-BE',
            )}{' '}
            {copy('bytes')}
          </p>
          <p className="docx-mono">{prepared.receipt.derivative_sha256}</p>
          <p>
            <strong>{copy('Not committed.')}</strong>
            {copy('Source SHA-256 and frozen snapshot remain unchanged.')}
          </p>
        </section>
      )}
    </section>
  );
}

export function ScopedDocxEditor({ api }: { api: ApiClient }) {
  const { caseId = '', briefId = '' } = useParams();
  const [params] = useSearchParams();
  const session = useSession();
  const key = `${session.epoch}:${caseId}:${briefId}:${params.get('snapshot') ?? ''}`;
  return <DocxEditor key={key} api={api} />;
}
