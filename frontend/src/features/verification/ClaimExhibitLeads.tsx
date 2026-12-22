import { useEffect, useId, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { ApiClient } from '../../shared/api';
import capacity from '../../shared/api/capacity-policy.json';
import { useLocale } from '../../shared/i18n';
import type { PdfInspection } from '../../shared/pdf/engine';
import { useSession } from '../../shared/session';
import { Button, Notice } from '../../shared/ui';
import type { ClaimCoverageScope } from './claimCoverageContract';

type PhraseSpan = readonly [number, number];

const SHA = /^[a-f0-9]{64}$/;
const milestoneLabels = {
  signature_not_shown: 'exhibitGapSignature',
  delivery_not_shown: 'exhibitGapDelivery',
  payment_not_shown: 'exhibitGapPayment',
} as const;
type MilestoneGap = keyof typeof milestoneLabels;
function readMilestone(value: unknown): MilestoneGap | null {
  if (value === undefined || value === null) return null;
  if (
    value === 'signature_not_shown' ||
    value === 'delivery_not_shown' ||
    value === 'payment_not_shown'
  )
    return value;
  throw new Error('Unrecognized exhibit cue');
}
type Lead = {
  version: string;
  hash: string;
  page: number;
  length: number;
  text: string;
  filename: string;
  pageTextHash: string;
  start: number;
  end: number;
  milestone: MilestoneGap | null;
};

function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new Error('Invalid exhibit result');
  return value as Record<string, unknown>;
}

function decode(
  value: unknown,
  snapshot: string,
  claim: string,
  phrase: PhraseSpan | null,
) {
  const row = object(value);
  if (
    row.schema !== 'caseproof-claim-exhibit-leads-v1' ||
    row.snapshot_hash !== snapshot ||
    row.claim_id !== claim ||
    JSON.stringify(row.claim_phrase ?? null) !== JSON.stringify(phrase) ||
    typeof row.partial !== 'boolean' ||
    !Array.isArray(row.leads) ||
    row.leads.length > 8 ||
    ![
      'candidates',
      'needs_search_identifier',
      'none_found',
      'incomplete',
    ].includes(String(row.status))
  )
    throw new Error('Wrong exhibit scope');
  const leads: Lead[] = row.leads.map((raw: unknown) => {
    const item = object(raw);
    if (
      typeof item.version_id !== 'string' ||
      !/^[a-zA-Z0-9_-]{1,128}$/.test(item.version_id) ||
      typeof item.original_sha256 !== 'string' ||
      !SHA.test(item.original_sha256) ||
      typeof item.pdf_page !== 'number' ||
      !Number.isInteger(item.pdf_page) ||
      item.pdf_page < 1 ||
      item.pdf_page > capacity.max_pdf_pages_per_source ||
      typeof item.page_text_sha256 !== 'string' ||
      !SHA.test(item.page_text_sha256) ||
      typeof item.start !== 'number' ||
      !Number.isInteger(item.start) ||
      item.start < 0 ||
      typeof item.end !== 'number' ||
      !Number.isInteger(item.end) ||
      item.end > 32_000 ||
      item.end <= item.start ||
      item.end - item.start > 600 ||
      typeof item.source_byte_length !== 'number' ||
      !Number.isInteger(item.source_byte_length) ||
      item.source_byte_length < 1 ||
      item.source_byte_length > capacity.max_source_bytes ||
      typeof item.source_filename !== 'string' ||
      !item.source_filename.trim() ||
      Array.from(item.source_filename).length > 128 ||
      typeof item.excerpt !== 'string' ||
      !item.excerpt.trim() ||
      Array.from(item.excerpt).length !== item.end - item.start
    )
      throw new Error('Invalid exhibit passage');
    return {
      version: item.version_id,
      hash: item.original_sha256,
      page: item.pdf_page,
      length: item.source_byte_length,
      text: item.excerpt,
      filename: item.source_filename,
      pageTextHash: item.page_text_sha256,
      start: item.start,
      end: item.end,
      milestone: readMilestone(item.milestone_gap),
    };
  });
  if ((row.status === 'candidates') !== leads.length > 0)
    throw new Error('Invalid result state');
  return { leads, partial: row.partial, status: row.status };
}

function checkPreview(
  value: unknown,
  scope: ClaimCoverageScope,
  claim: string,
  lead: Lead,
  phrase: PhraseSpan | null,
) {
  const row = object(value);
  if (
    row.schema !== 'caseproof-claim-exhibit-preview-v1' ||
    row.case_id !== scope.caseId ||
    row.brief_id !== scope.briefId ||
    row.snapshot_hash !== scope.snapshot ||
    row.draft_sha256 !== scope.draftHash ||
    row.claim_id !== claim ||
    JSON.stringify(row.claim_phrase ?? null) !== JSON.stringify(phrase) ||
    row.version_id !== lead.version ||
    row.original_sha256 !== lead.hash ||
    row.pdf_page !== lead.page ||
    row.page_text_sha256 !== lead.pageTextHash ||
    row.start !== lead.start ||
    row.end !== lead.end ||
    row.excerpt !== lead.text ||
    readMilestone(row.milestone_gap) !== lead.milestone ||
    row.review_recorded !== false ||
    typeof row.fingerprint !== 'string' ||
    !SHA.test(row.fingerprint)
  )
    throw new Error('Evidence preview no longer matches the selected lead');
}

function ExhibitOriginal({
  api,
  base,
  scope,
  claim,
  lead,
  phrase,
}: {
  api: ApiClient;
  base: string;
  scope: ClaimCoverageScope;
  claim: string;
  lead: Lead;
  phrase: PhraseSpan | null;
}) {
  const { t } = useLocale();
  const { snapshot, draftHash, caseId, briefId } = scope;
  const canvas = useRef<HTMLCanvasElement>(null);
  const [state, setState] = useState<'loading' | 'open' | 'error'>('loading');
  useEffect(() => {
    const controller = new AbortController();
    const target = canvas.current;
    let inspection: PdfInspection | undefined;
    void (async () => {
      try {
        if (!target) throw new Error('Missing canvas');
        const preview = await api.post(
          `${base}/claim-candidates/${encodeURIComponent(claim)}/exhibit-passages/preview`,
          {
            snapshot_hash: snapshot,
            version_id: lead.version,
            pdf_page: lead.page,
            page_text_sha256: lead.pageTextHash,
            start: lead.start,
            end: lead.end,
            ...(phrase ? { claim_phrase: phrase } : {}),
          },
          controller.signal,
          { snapshot },
        );
        if (controller.signal.aborted) return;
        checkPreview(
          preview,
          { snapshot, draftHash, caseId, briefId },
          claim,
          lead,
          phrase,
        );
        const bytes = await api.preservedOriginal(
          `${base}/sources/${encodeURIComponent(lead.version)}/original?snapshot_hash=${encodeURIComponent(snapshot)}`,
          { sha256: lead.hash, snapshot, length: lead.length },
          controller.signal,
        );
        const { PdfInspection } = await import('../../shared/pdf/engine');
        if (controller.signal.aborted) return;
        inspection = new PdfInspection();
        await inspection.open(bytes);
        if (controller.signal.aborted) return;
        await inspection.render(target, lead.page, 1, 0, 1, 650);
        if (!controller.signal.aborted) setState('open');
      } catch {
        if (!controller.signal.aborted) setState('error');
      }
    })();
    return () => {
      controller.abort();
      void inspection?.close();
    };
  }, [api, base, snapshot, draftHash, caseId, briefId, claim, lead, phrase]);
  return (
    <div className="viewer-page">
      {state === 'loading' && <p role="status">{t('claimCoverageLoading')}</p>}
      {state === 'error' && <Notice>{t('exhibitLeadError')}</Notice>}
      {state === 'open' && lead.milestone && (
        <Notice>{t(milestoneLabels[lead.milestone])}</Notice>
      )}
      <canvas
        ref={canvas}
        hidden={state !== 'open'}
        aria-label={t('exhibitLeadPage')}
      />
    </div>
  );
}

export function ClaimExhibitLeads({
  api,
  scope,
  claim,
  claimText,
}: {
  api: ApiClient;
  scope: ClaimCoverageScope;
  claim: string;
  claimText: string;
}) {
  const { t } = useLocale();
  const session = useSession();
  const [phrase, setPhrase] = useState<PhraseSpan | null>(null);
  const [phraseError, setPhraseError] = useState(false);
  const selection = useRef<HTMLTextAreaElement>(null);
  const [requested, setRequested] = useState(false);
  const [opened, setOpened] = useState<number | null>(null);
  const inspectionId = useId();
  const base = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}/dossier`;
  const query = useQuery({
    queryKey: [
      'claim-exhibit-leads',
      session.epoch,
      scope.caseId,
      scope.briefId,
      scope.snapshot,
      claim,
      phrase,
    ],
    enabled: requested && session.connected,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    queryFn: async ({ signal }) =>
      decode(
        await api.get(
          `${base}/claim-candidates/${encodeURIComponent(claim)}/exhibit-passages?snapshot_hash=${encodeURIComponent(scope.snapshot)}${phrase ? `&claim_phrase_start=${phrase[0]}&claim_phrase_end=${phrase[1]}` : ''}`,
          signal,
        ),
        scope.snapshot,
        claim,
        phrase,
      ),
  });
  if (!session.connected) return null;
  const displayed = requested && query.isSuccess ? query.data : null;
  return (
    <div>
      {!requested && (
        <Button onClick={() => setRequested(true)}>
          {t('exhibitLeadSearch')}
        </Button>
      )}
      {requested && query.isPending && (
        <p role="status">{t('claimCoverageLoading')}</p>
      )}
      {requested && query.isError && <Notice>{t('exhibitLeadError')}</Notice>}
      {phrase && (
        <Button
          onClick={() => {
            setOpened(null);
            setPhrase(null);
          }}
        >
          {t('exhibitLeadChangePhrase')}
        </Button>
      )}
      {displayed && (
        <>
          <p>{t('exhibitLeadScope')}</p>
          {displayed.status === 'needs_search_identifier' && (
            <div>
              <p>{t('exhibitLeadNoIdentifier')}</p>
              <label>
                {t('exhibitLeadSelectPhrase')}
                <textarea ref={selection} readOnly value={claimText} rows={3} />
              </label>
              <Button
                onClick={() => {
                  const input = selection.current;
                  if (!input) return;
                  const raw = input.value.slice(
                    input.selectionStart,
                    input.selectionEnd,
                  );
                  const text = raw.trim();
                  const start =
                    input.selectionStart + raw.length - raw.trimStart().length;
                  const end = start + text.length;
                  const span = [
                    Array.from(input.value.slice(0, start)).length,
                    Array.from(input.value.slice(0, end)).length,
                  ] as const;
                  const valid =
                    span[1] - span[0] >= 24 &&
                    span[1] - span[0] <= 200 &&
                    (text.match(/\p{L}+/gu)?.length ?? 0) >= 5 &&
                    !/[.!?;\r\n]/u.test(text.replace(/[.!?;]+$/u, '')) &&
                    !(
                      /\p{L}|\p{N}/u.test(
                        input.value.slice(start - 1, start),
                      ) && /^[\p{L}\p{N}]/u.test(text)
                    ) &&
                    !(
                      /\p{L}|\p{N}/u.test(input.value.slice(end, end + 1)) &&
                      /[\p{L}\p{N}]$/u.test(text)
                    );
                  setPhraseError(!valid);
                  if (valid) {
                    setOpened(null);
                    setPhrase(span);
                  }
                }}
              >
                {t('exhibitLeadSearchPhrase')}
              </Button>
              {phraseError && <Notice>{t('exhibitLeadPhraseInvalid')}</Notice>}
            </div>
          )}
          {displayed.status === 'none_found' && <p>{t('exhibitLeadNone')}</p>}
          {displayed.partial &&
            displayed.status !== 'needs_search_identifier' && (
              <Notice>{t('exhibitLeadPartial')}</Notice>
            )}
          {displayed.leads.map((lead, index) => (
            <div key={index}>
              <blockquote>{lead.text}</blockquote>
              {lead.milestone && opened !== index && (
                <Notice>{t(milestoneLabels[lead.milestone])}</Notice>
              )}
              <Button
                onClick={() => setOpened(opened === index ? null : index)}
                aria-expanded={opened === index}
                aria-controls={opened === index ? inspectionId : undefined}
              >
                {t('exhibitLeadPage')} {lead.page} · <bdi>{lead.filename}</bdi>
              </Button>
              {opened === index && (
                <section
                  id={inspectionId}
                  className="claim-exhibit-comparison"
                  aria-labelledby={inspectionId + '-title'}
                >
                  <h3 id={inspectionId + '-title'}>
                    {t('exhibitLeadCompare')}
                  </h3>
                  <div className="claim-exhibit-comparison-grid">
                    <div className="claim-exhibit-comparison-context">
                      <h4>{t('exhibitLeadClaim')}</h4>
                      <blockquote>{claimText}</blockquote>
                      <h4>{t('exhibitLeadExcerpt')}</h4>
                      <blockquote>{lead.text}</blockquote>
                      <p>{t('exhibitLeadNoDecision')}</p>
                    </div>
                    <div className="claim-exhibit-comparison-original">
                      <h4>
                        {t('exhibitLeadOriginalTitle')} {lead.page}
                      </h4>
                      <p>
                        <bdi>{lead.filename}</bdi>
                      </p>
                      <ExhibitOriginal
                        key={JSON.stringify([
                          scope.snapshot,
                          claim,
                          lead.version,
                          lead.hash,
                          lead.page,
                          lead.start,
                          lead.end,
                        ])}
                        api={api}
                        base={base}
                        scope={scope}
                        claim={claim}
                        lead={lead}
                        phrase={phrase}
                      />
                    </div>
                  </div>
                </section>
              )}
            </div>
          ))}
        </>
      )}
    </div>
  );
}
