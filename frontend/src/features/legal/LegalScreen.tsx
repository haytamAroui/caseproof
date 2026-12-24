import { useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router';
import type { ApiClient } from '../../shared/api';
import {
  parseReservationCues,
  parseLegalPassage,
  parseLegalReferences,
  type LegalPassageView,
} from '../../shared/api/legal';
import { useSession } from '../../shared/session';
import { useLocale } from '../../shared/i18n';
import { Button, Notice, UnverifiedBadge } from '../../shared/ui';
import { ConditionsSection } from './ConditionsSection';
import { ExhibitsSection } from './ExhibitsSection';
import { PackDownload } from './PackDownload';
import { ReviewBox } from './ReviewBox';

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const STATUS_ORDER: Record<string, number> = {
  FAIL: 0,
  UNVERIFIED: 1,
  UNDETERMINED: 2,
  PASS: 3,
};
const STATUS_TONE: Record<string, string> = {
  FAIL: 'error',
  UNVERIFIED: 'unverified',
  UNDETERMINED: 'warning',
  PASS: 'neutral',
};
const STATUS_ICON: Record<string, string> = {
  FAIL: '✕',
  UNVERIFIED: '◇',
  UNDETERMINED: '!',
  PASS: '=',
};

export function LegalScreen({ api }: { api: ApiClient }) {
  const { caseId = '', briefId = '' } = useParams();
  const session = useSession();
  const { t, legalStatusLabel } = useLocale();
  const [open, setOpen] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [activeTab, setActiveTab] = useState<
    'citations' | 'exhibits' | 'conditions' | 'rules'
  >('citations');
  const valid = uuid.test(caseId) && uuid.test(briefId);
  const base = `/v2/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(briefId)}/legal-references`;
  const refs = useQuery({
    queryKey: ['legal-references', session.epoch, caseId, briefId],
    enabled: valid && session.connected,
    queryFn: async ({ signal }) =>
      parseLegalReferences(await api.get(base, signal), { briefId }),
  });
  const snapshot = refs.data?.snapshot_hash ?? '';
  const cues = useQuery({
    queryKey: ['reservation-cues', session.epoch, caseId, briefId, snapshot],
    enabled: valid && session.connected && snapshot !== '',
    queryFn: async ({ signal }) =>
      parseReservationCues(
        await api.get(
          base.replace(/legal-references$/, 'reservation-cues'),
          signal,
        ),
        { briefId },
      ),
  });
  const cueRows =
    cues.data && cues.data.snapshot_hash === snapshot ? cues.data.rows : [];
  const passage = useQuery({
    queryKey: ['legal-passage', session.epoch, caseId, briefId, snapshot, open],
    enabled: valid && session.connected && open !== null && snapshot !== '',
    queryFn: async ({ signal }) =>
      parseLegalPassage(
        await api.get(
          `${base}/${encodeURIComponent(open ?? '')}/passage`,
          signal,
        ),
        { snapshot, referenceId: open ?? '' },
      ),
  });
  return (
    <section className="legal-workspace" aria-labelledby="legal-title">
      <Link className="legal-back-link" to={`/matters/${caseId}`}>
        {t('legalBack')}
      </Link>
      <h1 id="legal-title">{t('legalTitle')}</h1>
      {!valid ? (
        <Notice error>This link is invalid.</Notice>
      ) : refs.isPending ? (
        <Notice>Loading cited articles…</Notice>
      ) : refs.isError ? (
        <>
          <Notice error>
            Cited articles are unavailable. No cached result is shown.
          </Notice>
          <Button
            onClick={() => {
              void refs.refetch();
            }}
            disabled={refs.isFetching}
          >
            Reload
          </Button>
        </>
      ) : (
        <>
          <Notice>{refs.data.note}</Notice>
          <p>
            {refs.data.corpus === 'configured' ? (
              <>
                {t('legalCorpusPrefix')} {refs.data.corpus_articles}{' '}
                {t('legalCorpusArticles')}{' '}
                <code className="hash-chip">
                  {refs.data.corpus_pack_sha256}
                </code>
                . {t('legalCorpusDisclaimer')}
              </>
            ) : (
              t('legalNoCorpus')
            )}
          </p>
          {refs.data.corpus_failures.length > 0 && (
            <Notice error>
              Corpus entries refused: {refs.data.corpus_failures.join(', ')}
            </Notice>
          )}
          <div
            className="workspace-tabs"
            role="tablist"
            aria-label={t('legalTitle')}
            onKeyDown={(event) => {
              if (
                !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)
              ) {
                return;
              }
              const tabs = Array.from(
                event.currentTarget.querySelectorAll<HTMLButtonElement>(
                  '[role="tab"]',
                ),
              );
              const idx = tabs.indexOf(event.target as HTMLButtonElement);
              if (idx === -1 || tabs.length === 0) return;
              event.preventDefault();
              const nextIdx =
                event.key === 'Home'
                  ? 0
                  : event.key === 'End'
                    ? tabs.length - 1
                    : (idx +
                        (event.key === 'ArrowRight' ? 1 : -1) +
                        tabs.length) %
                      tabs.length;
              const nextTab = tabs[nextIdx];
              if (!nextTab) return;
              nextTab.focus();
              nextTab.click();
            }}
          >
            {(
              [
                [
                  'citations',
                  t('legalTabCitations'),
                  refs.data.references.length,
                ],
                ['exhibits', t('legalTabExhibits'), null],
                ['conditions', t('legalTabConditions'), null],
                ['rules', t('legalTabRules'), refs.data.suitability.length],
              ] as const
            ).map(([key, label, count]) => (
              <button
                key={key}
                id={`legal-tab-${key}`}
                type="button"
                role="tab"
                aria-controls={`legal-panel-${key}`}
                tabIndex={activeTab === key ? 0 : -1}
                className="workspace-tab"
                aria-selected={activeTab === key}
                onClick={() => setActiveTab(key)}
              >
                {label}
                {count !== null ? ` (${count})` : ''}
              </button>
            ))}
          </div>
          {activeTab === 'citations' && (
            <div
              id="legal-panel-citations"
              role="tabpanel"
              aria-labelledby="legal-tab-citations"
            >
              <div
                className="legal-kpi-strip"
                role="group"
                aria-label="Filter by status"
              >
                {(
                  [
                    [
                      'ALL',
                      t('legalAll'),
                      refs.data.coverage.detected,
                      'neutral',
                    ],
                    [
                      'FAIL',
                      legalStatusLabel('FAIL'),
                      refs.data.coverage.by_status.FAIL,
                      'error',
                    ],
                    [
                      'UNVERIFIED',
                      legalStatusLabel('UNVERIFIED'),
                      refs.data.coverage.by_status.UNVERIFIED,
                      'unverified',
                    ],
                    [
                      'UNDETERMINED',
                      legalStatusLabel('UNDETERMINED'),
                      refs.data.coverage.by_status.UNDETERMINED,
                      'warning',
                    ],
                    [
                      'PASS',
                      legalStatusLabel('PASS'),
                      refs.data.coverage.by_status.PASS,
                      'neutral',
                    ],
                  ] as const
                ).map(([key, title, count, tone]) => (
                  <button
                    key={key}
                    type="button"
                    className="legal-kpi"
                    data-tone={tone}
                    aria-pressed={statusFilter === key}
                    onClick={() => setStatusFilter(key)}
                  >
                    <span className="legal-kpi-count">{count}</span>
                    <span className="legal-kpi-label">{title}</span>
                  </button>
                ))}
              </div>
              <details className="legal-coverage-disclosure">
                <summary>
                  {t('legalCoverage')} ({refs.data.coverage.detected} ·{' '}
                  {refs.data.coverage.analysed})
                </summary>
                <p className="small">
                  {t('legalDetectedPrefix')} {refs.data.coverage.detected} (
                  {(['PASS', 'FAIL', 'UNVERIFIED', 'UNDETERMINED'] as const)
                    .map((s) => `${s} ${refs.data.coverage.by_status[s]}`)
                    .join(', ')}
                  ). {t('legalLookedAtPrefix')} {refs.data.coverage.analysed}.
                </p>
                <p className="small">
                  {t('legalNotLookedAtPrefix')}{' '}
                  {refs.data.coverage.not_analysed.join('; ')}.{' '}
                  {t('legalNotDetectedDisclaimer')}
                </p>
              </details>
              {(() => {
                const filteredCitations = [...refs.data.references]
                  .filter(
                    (r) => statusFilter === 'ALL' || r.status === statusFilter,
                  )
                  .sort(
                    (a, b) =>
                      (STATUS_ORDER[a.status] ?? 9) -
                      (STATUS_ORDER[b.status] ?? 9),
                  );
                if (refs.data.references.length === 0) {
                  return (
                    <Notice>No explicit article citation was detected.</Notice>
                  );
                }
                if (filteredCitations.length === 0) {
                  return <Notice>{t('recheckEmptyFilter')}</Notice>;
                }
                return (
                  <ul
                    className="matter-list legal-list"
                    aria-label="Detected citations"
                  >
                    {filteredCitations.map((r) => (
                      <li
                        key={r.reference_id}
                        className="legal-card"
                        data-tone={STATUS_TONE[r.status] ?? 'neutral'}
                      >
                        <div className="legal-card-head">
                          {r.status === 'UNVERIFIED' ? (
                            <UnverifiedBadge>
                              <strong>{legalStatusLabel(r.status)}</strong>{' '}
                              <code>{r.status}</code>
                            </UnverifiedBadge>
                          ) : (
                            <span
                              className="legal-badge"
                              data-tone={STATUS_TONE[r.status] ?? 'neutral'}
                            >
                              <span aria-hidden="true">
                                {STATUS_ICON[r.status] ?? '·'}
                              </span>{' '}
                              <strong>
                                {r.status === 'PASS' &&
                                r.reason ===
                                  'quotation_found_verbatim_in_corpus_article'
                                  ? t('legalPassReference')
                                  : legalStatusLabel(r.status)}
                              </strong>{' '}
                              <code>{r.status}</code>
                              {r.claim_support === 'not_assessed'
                                ? ` · ${t('legalArgumentNotChecked')}`
                                : ''}
                            </span>
                          )}
                          <span className="legal-ref-title">
                            {r.act_code ?? 'unknown act'} art.{' '}
                            {r.article ?? '?'}
                            {r.language ? ` (${r.language})` : ''}: {r.raw_text}
                          </span>
                        </div>
                        <span className="small">
                          {t('legalReasonLabelPrefix')} <code>{r.reason}</code>.{' '}
                          {t('legalClaimSupportUnassessed')}
                        </span>
                        {cueRows
                          .filter((c) => c.reference_id === r.reference_id)
                          .map((c) => (
                            <Notice key={c.reference_id}>
                              <strong>{t('reservationCueAdvisory')}</strong>{' '}
                              {cues.data?.note}
                              <ul>
                                {c.cues.map((q) => (
                                  <li key={q.kind + q.cue}>
                                    {q.kind === 'reservation'
                                      ? t('reservationCueOutside')
                                      : t('reservationCueNegation')}
                                    : “{q.cue}”. {t('reservationCueAround')} “…
                                    {q.article_context}…”
                                  </li>
                                ))}
                              </ul>
                            </Notice>
                          ))}
                        <Button
                          className="button-secondary button-compact"
                          aria-expanded={open === r.reference_id}
                          onClick={() =>
                            setOpen(
                              open === r.reference_id ? null : r.reference_id,
                            )
                          }
                        >
                          {open === r.reference_id
                            ? t('legalHide')
                            : t('legalCompare')}
                        </Button>
                        {open === r.reference_id && (
                          <div
                            aria-live="polite"
                            className="legal-detail-panel"
                          >
                            {passage.isPending ? (
                              <Notice>Loading passage…</Notice>
                            ) : passage.isError ? (
                              <Notice error>
                                The stored article cannot be shown. The corpus
                                may have changed since this run; run the check
                                again.
                              </Notice>
                            ) : (
                              <div className="legal-compare">
                                <div className="legal-compare-pane">
                                  <h3>{t('legalDraft')}</h3>
                                  <DraftExcerpt p={passage.data} />
                                </div>
                                <div className="legal-compare-pane">
                                  <h3>{t('legalStored')}</h3>
                                  <p className="legal-prose">
                                    {passage.data.article_text ??
                                      t('legalNoArticleStored')}
                                  </p>
                                  <p className="small legal-provenance">
                                    {t('legalSourcePrefix')}{' '}
                                    {passage.data.corpus_source_uri ?? 'n/a'};
                                    version{' '}
                                    {passage.data.corpus_version ?? 'n/a'}; text
                                    SHA-256{' '}
                                    <code>
                                      {passage.data.corpus_text_sha256 ?? 'n/a'}
                                    </code>
                                  </p>
                                </div>
                              </div>
                            )}
                            <ReviewBox
                              api={api}
                              caseId={caseId}
                              briefId={briefId}
                              snapshot={snapshot}
                              observationId={`legal:${r.reference_id}`}
                            />
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                );
              })()}
              {refs.data.corpus === 'configured' && (
                <PackDownload
                  api={api}
                  caseId={caseId}
                  briefId={briefId}
                  snapshot={refs.data.snapshot_hash}
                />
              )}
            </div>
          )}
          {activeTab === 'exhibits' && (
            <div
              id="legal-panel-exhibits"
              role="tabpanel"
              aria-labelledby="legal-tab-exhibits"
            >
              <ExhibitsSection
                api={api}
                caseId={caseId}
                briefId={briefId}
                snapshot={refs.data.snapshot_hash}
              />
            </div>
          )}
          {activeTab === 'conditions' && (
            <div
              id="legal-panel-conditions"
              role="tabpanel"
              aria-labelledby="legal-tab-conditions"
            >
              <ConditionsSection api={api} caseId={caseId} briefId={briefId} />
            </div>
          )}
          {activeTab === 'rules' && (
            <div
              id="legal-panel-rules"
              role="tabpanel"
              aria-labelledby="legal-tab-rules"
            >
              <h2>{t('legalRulesHeading')}</h2>
              {refs.data.suitability.length === 0 ? (
                <Notice>{t('legalNoRulesEvaluated')}</Notice>
              ) : (
                <ul className="matter-list legal-list" aria-label="Rules">
                  {refs.data.suitability.map((x) => (
                    <li key={x.observation_id}>
                      <strong>{legalStatusLabel(x.status)}</strong>{' '}
                      <code>{x.status}</code>
                      <span className="small">
                        Rule {x.rule_id} v{x.rule_version}: {x.reference}
                      </span>
                      <span className="small">
                        Reason: <code>{x.reason}</code>
                      </span>
                      {x.missing.length > 0 && (
                        <span className="small">
                          Missing inputs: {x.missing.join(', ')}
                        </span>
                      )}
                      <span className="small">
                        Facts used (declared by a person, never confirmed by the
                        system unless marked):{' '}
                        {x.facts
                          .map((f) => `${String(f[0])}=${String(f[1])}`)
                          .join('; ') || 'none'}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

type Mark = { a: number; b: number; kind: 'checked' | 'cite' | 'other' };
function DraftExcerpt({ p }: { p: LegalPassageView }) {
  const { t } = useLocale();
  const chars = Array.from(p.brief_excerpt);
  const marks: Mark[] = [
    { a: p.citation_span[0] ?? 0, b: p.citation_span[1] ?? 0, kind: 'cite' },
  ];
  if (p.quote_span)
    marks.push({
      a: p.quote_span[0] ?? 0,
      b: p.quote_span[1] ?? 0,
      kind: 'checked',
    });
  for (const o of p.other_findings) {
    marks.push({ a: o.span[0] ?? 0, b: o.span[1] ?? 0, kind: 'other' });
    if (o.quote_span)
      marks.push({
        a: o.quote_span[0] ?? 0,
        b: o.quote_span[1] ?? 0,
        kind: 'other',
      });
  }
  marks.sort((x, y) => x.a - y.a);
  const overlap = marks.some((m, i) => i > 0 && m.a < (marks[i - 1]?.b ?? 0));
  const parts: ReactNode[] = [];
  let at = 0;
  if (!overlap)
    marks.forEach((m, i) => {
      parts.push(chars.slice(at, m.a).join(''));
      parts.push(
        <mark key={i} className={`legal-mark legal-mark-${m.kind}`}>
          {chars.slice(m.a, m.b).join('')}
        </mark>,
      );
      at = m.b;
    });
  parts.push(chars.slice(at).join(''));
  return (
    <>
      <p className="small">
        {t('legalRowCheckedPrefix')}{' '}
        {p.quote ? <q>{p.quote}</q> : t('legalNoQuotationOnly')}
        {p.quote && !p.quote_span && t('legalQuoteNotLocated')}.{' '}
        {t('legalHighlightLegend')}
        {p.other_findings.length > 0 &&
          ` (${p.other_findings.map((o) => o.status).join(', ')})`}
        . {p.status} {t('legalHighlightDisclaimerSuffix')}
      </p>
      <p>{overlap ? p.brief_excerpt : parts}</p>
    </>
  );
}
