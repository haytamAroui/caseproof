import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ApiClient,
  assertRecordRightsCommand,
  parseSourceRights,
} from '../../shared/api';
import { Button, Notice } from '../../shared/ui';

/**
 * The one rights step the intake can take: record the matter's authorization
 * reference for processing its preserved sources.
 *
 * It never blocks the check. A project without source-rights enforcement does
 * not need the record at all, so refusing to run a check until it exists would
 * break a flow that works today. On a project where enforcement is on, this is
 * the step that makes the check possible, and its absence is why a check can be
 * refused at the very end with an opaque message.
 */
export function SourceRightsPanel({
  api,
  caseId,
}: {
  api: ApiClient;
  caseId: string;
}) {
  const query = useQuery({
    queryKey: ['source-rights', caseId],
    queryFn: async ({ signal }) =>
      parseSourceRights(
        await api.get(`/v2/workspace/intake/matters/${caseId}/rights`, signal),
        caseId,
      ),
  });
  const [reference, setReference] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  async function record() {
    if (busy || reference.trim().length < 1) return;
    setBusy(true);
    setMessage('Recording the authorization reference…');
    try {
      const body = assertRecordRightsCommand({
        request_id: crypto.randomUUID(),
        authorization_reference: reference.trim(),
      });
      const view = parseSourceRights(
        await api.post(`/v2/workspace/intake/matters/${caseId}/rights`, body),
        caseId,
      );
      setMessage(
        view.rights_ready
          ? 'Authorization recorded for every preserved source of this matter.'
          : 'Some preserved sources still have no recorded authorization.',
      );
      setReference('');
      await query.refetch();
    } catch {
      setMessage(
        'The authorization was not recorded. Recording it needs the matter owner to hold the rights-manager grant, and the preserved source versions must not have changed.',
      );
    } finally {
      setBusy(false);
    }
  }
  if (query.isPending) return null;
  if (query.isError)
    return (
      <Notice error>
        Source processing authorization is unavailable. No check can rely on it
        until this reads again.
      </Notice>
    );
  return (
    <section>
      <h2>Source processing authorization</h2>
      {query.data.rights_ready ? (
        <Notice>
          Every preserved source of this matter carries a recorded authorization
          for processing. This records the firm reference; it is not a legal
          opinion, an exhibit identity or a review decision.
        </Notice>
      ) : (
        <Notice>
          {query.data.missing_count} preserved{' '}
          {query.data.missing_count === 1 ? 'source has' : 'sources have'} no
          recorded authorization to be processed. A check on a project that
          enforces source rights will be refused without it. Record the firm
          authorization reference you are relying on.
        </Notice>
      )}
      <label>
        Firm authorization reference
        <input
          value={reference}
          maxLength={256}
          onChange={(event) => setReference(event.target.value)}
          placeholder="Reference you rely on to process these sources"
        />
      </label>
      <Button
        disabled={busy || reference.trim().length < 1}
        onClick={() => {
          void record();
        }}
      >
        {busy ? 'Recording…' : 'Record source processing authorization'}
      </Button>
      {message && <Notice>{message}</Notice>}
    </section>
  );
}
