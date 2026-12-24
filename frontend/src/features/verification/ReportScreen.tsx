import { useQuery } from '@tanstack/react-query';
import { motion, useReducedMotion } from 'motion/react';
import { useEffect, useId, useRef, useState } from 'react';
import { Link, useLocation, useParams, useSearchParams } from 'react-router';
import {
  readDeepReviewChoice,
  parseMatters,
  type ApiClient,
  type FindingView,
} from '../../shared/api';
import capacity from '../../shared/api/capacity-policy.json';
import { SplitHandle } from '../../shared/ui/SplitHandle';
import { useSession, useSessionController } from '../../shared/session';
import { useLocale, type ResultCategory } from '../../shared/i18n';
import { CrossExhibitReconciliation } from './CrossExhibitReconciliation';
import { ExhibitReconciliation } from './ExhibitReconciliation';
import {
  DirtyGuardProvider,
  IconFileDocx,
  IconFilePdf,
  IconFlag,
  IconMoreHorizontal,
  IconScale,
  IconTone,
  Notice,
  StateValue,
  useDirtyGuard,
} from '../../shared/ui';
import { readReport } from './api';
import {
  coveragePages,
  coverageRegions,
  processingProgress,
} from './coverageRegions';
import { detectLexicalCue } from './lexicalCue';
import { WordParagraphScope } from '../../shared/ui/WordParagraphScope';
import { quoteMatches } from './quoteComparison';
import {
  collectReportFailureBanners,
  countByTriageCategory,
  TRIAGE_TONE,
  triageCategoryOf,
  type FilterableFailureBannerKind,
} from './triageCategory';
import { buildQueueProjection, findingNeedsAttention } from './queueProjection';
import { ExhibitSelector } from './ExhibitSelector';
import { ClaimCoverage } from './ClaimCoverage';
import { JudgmentEvidencePanel } from './JudgmentEvidencePanel';
import { DossierLegalCheck } from './DossierLegalCheck';
import { ReviewedEuCheck } from './ReviewedEuCheck';
import { LunaDeepReview } from './LunaDeepReview';
import { useLunaDeepReview } from './useLunaDeepReview';
import { ReportOverviewBar } from './ReportOverviewBar';
import { RegionalClause } from './RegionalClause';
import { CoverageSource } from './CoverageSource';
import { OriginalDraftDownload } from './OriginalDraftDownload';
import type { ReactNode } from 'react';
const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
function secondaryDimensionCue(
  f: FindingView,
  locale: 'fr' | 'nl' | 'en',
  dimensionLabel: (label: string) => string,
  stateLabel: (value: string, dimension?: string) => string,
): string {
  const sep = locale === 'fr' ? '\u00A0: ' : ': ';
  // Always pair the status with its explicit dimension name so contradictory
  // shorthand like "Contrôle impossible · Résolue" cannot occur (UX-15).
  if (f.identity !== 'resolved') {
    return `${dimensionLabel('Identity')}${sep}${stateLabel(f.identity, 'identity')}`;
  }
  if (f.page_mapping !== 'mapped') {
    return `${dimensionLabel('Page mapping')}${sep}${stateLabel(f.page_mapping, 'page_mapping')}`;
  }
  if (f.fidelity !== 'exact_match') {
    return `${dimensionLabel('Fidelity')}${sep}${stateLabel(f.fidelity, 'fidelity')}`;
  }
  return `${dimensionLabel('Human support')}${sep}${stateLabel(f.support, 'support')}`;
}

export function ReportScreen(props: {
  api: ApiClient;
  renderSource?: (
    finding: FindingView,
    historical: boolean,
    onInspected: () => void,
  ) => ReactNode;
  renderDraft?: (finding: FindingView, historical: boolean) => ReactNode;
  renderReview?: (
    finding: FindingView,
    historical: boolean,
    inspected: boolean,
    onNext: (() => void) | undefined,
  ) => ReactNode;
}) {
  return (
    <DirtyGuardProvider>
      <ReportScreenContent {...props} />
    </DirtyGuardProvider>
  );
}

function ReportScreenContent({
  api,
  renderSource,
  renderDraft,
  renderReview,
}: {
  api: ApiClient;
  renderSource?: (
    finding: FindingView,
    historical: boolean,
    onInspected: () => void,
  ) => ReactNode;
  renderDraft?: (finding: FindingView, historical: boolean) => ReactNode;
  renderReview?: (
    finding: FindingView,
    historical: boolean,
    inspected: boolean,
    onNext: (() => void) | undefined,
  ) => ReactNode;
}) {
  const dirtyGuard = useDirtyGuard();
  const { caseId = '', briefId = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const snapshot = params.get('snapshot') ?? '';
  const session = useSession();
  const { locale, t, dimensionLabel, stateLabel, categoryLabel } = useLocale();
  const valid =
    uuid.test(caseId) && uuid.test(briefId) && /^[0-9a-f]{64}$/.test(snapshot);
  const queueRef = useRef<HTMLElement>(null);
  const inspectionRef = useRef<HTMLElement>(null);
  const layoutRef = useRef<HTMLDivElement>(null);
  const [queueWidth, setQueueWidth] = useState(300);
  // Presentation preferences survive reference changes; source inspection does not.
  const [sourceWidth, setSourceWidth] = useState(400);
  const reduceMotion = useReducedMotion();
  const [readingMode, setReadingMode] = useState<'split' | 'draft' | 'source'>(
    'split',
  );
  const [mobilePane, setMobilePane] = useState<'queue' | 'draft' | 'source'>(
    'draft',
  );
  const focusReference = useRef<string | null>(null);
  const focusExhibitKey = useRef<string | null>(null);
  const [filter, setFilter] = useState<
    'attention' | 'all' | ResultCategory | FilterableFailureBannerKind
  >('attention');
  const [showInlineInventory, setShowInlineInventory] = useState(false);
  const [showOmissionShortcut, setShowOmissionShortcut] = useState(false);
  const [search, setSearch] = useState('');
  const sessionController = useSessionController();
  const choice = readDeepReviewChoice(sessionController, session.epoch, {
    caseId,
    briefId,
    snapshot,
  });
  // Browser history is only a fallback hint, never a grant. The newest explicit,
  // receipt-validated choice supersedes old navigation state for this revision.
  const skipAdditionalReview = choice
    ? choice.kind === 'engine_only' || choice.kind === 'unconfirmed'
    : location.state?.skipAdditionalReview === true;
  const query = useQuery({
    queryKey: ['report', session.epoch, caseId, briefId, snapshot],
    queryFn: ({ signal }) =>
      readReport(api, { caseId, briefId, snapshot }, signal),
    enabled: valid && session.connected,
  });
  const matterQuery = useQuery({
    queryKey: ['matters', session.epoch],
    queryFn: async ({ signal }) =>
      parseMatters(await api.get('/v2/workspace/matters', signal)),
    // The title supplements the exact report if a signed matter catalogue
    // has already been read in this session. A bare report link need not
    // perform another private catalogue operation just to show a title.
    enabled: false,
    retry: false,
  });
  const loadedReport = query.data?.report;
  const loadedHistorical = query.data?.mode === 'historical_read_only';
  const luna = useLunaDeepReview({
    api,
    scope: { caseId, briefId, snapshot },
    enabled:
      valid &&
      Boolean(loadedReport) &&
      !loadedHistorical &&
      !skipAdditionalReview,
    legalCheck: loadedReport?.legal_check,
  });
  useEffect(() => {
    if (focusReference.current) {
      const target = focusReference.current;
      focusReference.current = null;
      const buttons =
        queueRef.current?.querySelectorAll<HTMLButtonElement>('button.finding');
      const targetButton = Array.from(buttons ?? []).find(
        (button) => button.dataset.referenceId === target,
      );
      if (targetButton && targetButton.getClientRects().length > 0)
        targetButton.focus();
      else inspectionRef.current?.focus();
    }
    if (focusExhibitKey.current) {
      const targetKey = focusExhibitKey.current;
      focusExhibitKey.current = null;
      const tabs =
        inspectionRef.current?.querySelectorAll<HTMLButtonElement>(
          'button.exhibit-tab',
        );
      Array.from(tabs ?? [])
        .find((tab) => tab.dataset.exhibitKey === targetKey)
        ?.focus();
    }
  }, [params, query.data]);
  if (!valid)
    return (
      <Notice error>
        The report link needs valid matter, brief and snapshot identifiers.
      </Notice>
    );
  if (query.isPending) return <Notice>Opening the preserved report…</Notice>;
  if (query.isError) return <Notice error>{query.error.message}</Notice>;
  const { report, mode } = query.data;
  const historical = mode === 'historical_read_only';
  const rawView = params.get('view');
  const activeView: 'review' | 'coverage' | 'legal' | 'ai' =
    rawView === 'coverage'
      ? 'coverage'
      : rawView === 'legal'
        ? 'legal'
        : rawView === 'ai' && luna.showAiTab
          ? 'ai'
          : 'review';
  function switchView(
    nextView: 'review' | 'coverage' | 'legal' | 'ai',
    restoreFocus?: HTMLElement | null,
    onApproved?: () => void,
  ) {
    if (nextView === activeView) {
      onApproved?.();
      return;
    }
    dirtyGuard.requestTransition(
      () => {
        onApproved?.();
        setParams(
          (p) => {
            if (nextView === 'review') p.delete('view');
            else p.set('view', nextView);
            return p;
          },
          { replace: true, state: location.state },
        );
      },
      {
        scope: activeView === 'legal' ? 'page' : 'finding',
        restoreFocus,
      },
    );
  }
  const exhibitFindings = report.findings.filter(
    (finding) => finding.finding_kind !== 'legal',
  );
  const needsAttention = findingNeedsAttention;
  const triageCounts = countByTriageCategory(exhibitFindings);
  const failureBanners = collectReportFailureBanners(report);
  const pageSize = 50;
  const rawPage = Number(params.get('page') ?? 0);
  let projection = buildQueueProjection(exhibitFindings, {
    filter,
    search,
    rawPage,
    pageSize,
  });
  // Old deep links may name a finding without a page. Resolve it with the
  // same queue order, while preserving intentional page/filter selections.
  const deepLinkFinding = params.get('finding');
  if (!params.has('page') && deepLinkFinding) {
    const target = projection.resolveTarget(deepLinkFinding);
    if (target && !target.resetFilters)
      projection = buildQueueProjection(exhibitFindings, {
        filter,
        search,
        rawPage: target.page,
        pageSize,
      });
  }
  const { filtered, page, visible } = projection;
  // Default selection follows the canonical queue order (never raw unsorted index 0)
  // so the initially inspected finding matches the top visible queue row (UX-02).
  const selected =
    exhibitFindings.find((f) => f.reference_id === params.get('finding')) ??
    visible[0] ??
    filtered[0] ??
    projection.orderedAll[0];
  function selectReference(
    referenceId: string,
    options?: {
      restoreFocus?: HTMLElement | null;
      focusExhibitKey?: string | null;
    },
  ) {
    const target = projection.resolveTarget(referenceId);
    if (!target) return;
    const sameFinding = referenceId === selected?.reference_id;
    if (
      sameFinding &&
      activeView === 'review' &&
      !target.resetFilters &&
      target.page === page
    )
      return;
    const apply = () => {
      if (options?.focusExhibitKey) {
        focusExhibitKey.current = options.focusExhibitKey;
      }
      if (target.resetFilters) {
        setFilter('all');
        setSearch('');
      }
      setParams(
        (p) => {
          p.delete('view');
          p.set('finding', referenceId);
          p.set('page', String(target.page));
          return p;
        },
        { replace: true, state: location.state },
      );
    };
    // Revealing the already-selected finding inside the review tab never unmounts its form.
    if (sameFinding && activeView === 'review') {
      dirtyGuard.preserveDraftDuringDisplayChange(apply);
      return;
    }
    dirtyGuard.requestTransition(apply, {
      scope: activeView === 'legal' ? 'page' : 'finding',
      restoreFocus: options?.restoreFocus,
    });
  }
  const selectedQueueIndex = selected
    ? filtered.findIndex((f) => f.reference_id === selected.reference_id)
    : -1;
  const nextFinding =
    selectedQueueIndex >= 0 ? filtered[selectedQueueIndex + 1] : undefined;
  function movePage(next: number, restoreFocus?: HTMLElement | null) {
    const first = filtered[next * pageSize];
    const apply = () => {
      setParams(
        (p) => {
          p.set('page', String(next));
          if (first) p.set('finding', first.reference_id);
          return p;
        },
        { replace: true, state: location.state },
      );
    };
    if (!first || first.reference_id === selected?.reference_id) {
      dirtyGuard.preserveDraftDuringDisplayChange(apply);
      return;
    }
    dirtyGuard.requestTransition(apply, {
      scope: 'finding',
      restoreFocus,
    });
  }
  function resetPage() {
    dirtyGuard.preserveDraftDuringDisplayChange(() =>
      setParams(
        (p) => {
          // Pin the currently open finding in the URL so changing a filter or search
          // never silently unmounts an open dirty ReviewPanel/CorrectionPanel (UX-01).
          if (!p.get('finding') && selected) {
            p.set('finding', selected.reference_id);
          }
          p.set('page', '0');
          return p;
        },
        { replace: true, state: location.state },
      ),
    );
  }
  return (
    <>
      <header className="page-heading page-heading-review">
        <div className="page-heading-title-group">
          <h1>{t('reviewHeading')}</h1>
          <p className="eyebrow">
            {historical
              ? t('reportEyebrowHistorical')
              : t('reportEyebrowCurrent')}
          </p>
        </div>
        <div className="cockpit-review-links">
          <Link
            className="cockpit-action-link"
            to={`/matters/${caseId}/briefs/${briefId}/legal?snapshot=${encodeURIComponent(snapshot)}`}
          >
            <IconScale size={13} />
            <span>{t('linkConditionsLegal')}</span>
          </Link>
          {!historical && (
            <button
              type="button"
              className="button button-secondary button-compact"
              aria-expanded={showOmissionShortcut}
              onClick={() => setShowOmissionShortcut((open) => !open)}
            >
              <IconFlag size={13} />
              <span>{t('omissionQuickBtn')}</span>
            </button>
          )}
          <details className="header-actions-menu">
            <summary
              className="header-actions-trigger"
              aria-label={t('moreActionsLabel')}
              title={t('moreActionsLabel')}
            >
              <IconMoreHorizontal size={15} />
            </summary>
            <div className="header-actions-popover">
              <Link
                to={`/matters/${caseId}/exports?brief=${briefId}&snapshot=${snapshot}`}
              >
                {t('linkExports')}
              </Link>
              {!historical && (
                <Link
                  to={`/matters/${caseId}/briefs/${briefId}/edit?snapshot=${snapshot}`}
                >
                  {t('linkEditDocx')}
                </Link>
              )}
              {!historical && (
                <Link to={`/matters/${caseId}/inventory`}>
                  {t('linkReconfirmInv')}
                </Link>
              )}
            </div>
          </details>
        </div>
        <p>{t('reviewSubtitle')}</p>
      </header>
      {(choice?.kind === 'unconfirmed' ||
        (!choice &&
          location.state?.additionalReviewCouldNotConfirm === true)) &&
        !historical && <Notice>{t('lunaConsentNotConfirmed')}</Notice>}
      {showOmissionShortcut && !historical && (
        <section className="draft-context" aria-label={t('omissionQuickTitle')}>
          <h2>{t('omissionQuickTitle')}</h2>
          <p className="small">{t('omissionQuickHint')}</p>
          <div className="catalog-actions">
            <Link
              className="button"
              to={`/matters/${caseId}/briefs/${briefId}/legal?snapshot=${encodeURIComponent(snapshot)}`}
            >
              {t('omissionQuickLink')}
            </Link>
          </div>
        </section>
      )}
      <Notice>
        {historical
          ? t('snapshotHistoricalNotice')
          : t('snapshotCurrentNotice')}
      </Notice>
      <ReportOverviewBar
        matterTitle={
          matterQuery.data?.matters.find((m) => m.case_id === caseId)?.title ??
          undefined
        }
        revisionId={report.brief_id}
        draftFilename={
          Array.isArray(report.sources)
            ? report.sources.find(
                (row) =>
                  row?.role === 'draft' && row.version_id === report.brief_id,
              )?.filename
            : undefined
        }
        legalCount={report.legal_check?.rows.length}
        unknownLegalCount={
          report.legal_check?.unassessed_article_inventory?.locations.length
        }
        snapshotHash={report.snapshot_hash}
        corpusHash={report.legal_check?.corpus_pack_sha256}
        triageCounts={triageCounts}
        showCounts={exhibitFindings.length > 0}
        activeFilter={filter}
        onToggleCategory={(category) => {
          const applyToggle = () => {
            setFilter((current) =>
              current === category ? 'attention' : category,
            );
            resetPage();
          };
          if (activeView !== 'review') {
            switchView('review', undefined, applyToggle);
          } else {
            applyToggle();
          }
        }}
      />
      <div
        className="workspace-tabs"
        role="tablist"
        aria-label={t('wbTabsLabel')}
        onKeyDown={(event) => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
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
                : (idx + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) %
                  tabs.length;
          const nextTab = tabs[nextIdx];
          if (!nextTab) return;
          nextTab.focus();
          nextTab.click();
        }}
      >
        <button
          id="wb-tab-review"
          type="button"
          role="tab"
          aria-controls="wb-panel-review"
          tabIndex={activeView === 'review' ? 0 : -1}
          className="workspace-tab"
          aria-selected={activeView === 'review'}
          onClick={(e) => switchView('review', e.currentTarget)}
        >
          {t('wbTabReview')} ({exhibitFindings.length})
        </button>
        <button
          id="wb-tab-coverage"
          type="button"
          role="tab"
          aria-controls="wb-panel-coverage"
          tabIndex={activeView === 'coverage' ? 0 : -1}
          className="workspace-tab"
          aria-selected={activeView === 'coverage'}
          onClick={(e) => switchView('coverage', e.currentTarget)}
        >
          {t('wbTabCoverage')}
        </button>
        <button
          id="wb-tab-legal"
          type="button"
          role="tab"
          aria-controls="wb-panel-legal"
          tabIndex={activeView === 'legal' ? 0 : -1}
          className="workspace-tab"
          aria-selected={activeView === 'legal'}
          onClick={(e) => switchView('legal', e.currentTarget)}
        >
          {t('wbTabLegal')}
          {report.legal_check ? ` (${report.legal_check.rows.length})` : ''}
        </button>
        {luna.showAiTab && (
          <button
            id="wb-tab-ai"
            type="button"
            role="tab"
            aria-controls="wb-panel-ai"
            tabIndex={activeView === 'ai' ? 0 : -1}
            className="workspace-tab"
            aria-selected={activeView === 'ai'}
            onClick={(e) => switchView('ai', e.currentTarget)}
          >
            {t('wbTabAi')}
            {luna.phase === 'running' ? ' …' : ''}
          </button>
        )}
      </div>
      {activeView === 'legal' && (
        <section
          id="wb-panel-legal"
          className="workspace-tabpanel"
          role="tabpanel"
          aria-labelledby="wb-tab-legal"
          aria-label={t('wbTabLegal')}
        >
          <h2>{t('engineVerifiedFindingsTitle')}</h2>
          {!historical && (
            <JudgmentEvidencePanel
              key={`be-judgment:${session.epoch}:${caseId}:${briefId}:${snapshot}`}
              api={api}
              caseId={caseId}
              briefId={briefId}
              snapshot={snapshot}
            />
          )}
          <DossierLegalCheck
            key={`be-statute:${session.epoch}:${caseId}:${briefId}:${snapshot}`}
            check={report.legal_check}
            api={api}
            scope={{ caseId, briefId, snapshot }}
            findings={report.findings.filter(
              (finding) => finding.finding_kind === 'legal',
            )}
            historical={historical}
            aiEnabled={luna.selectedAdviceEnabled}
            legacyAdviceEnabled={luna.legacyAdviceEnabled}
            renderReview={renderReview}
          />
          {!historical && (
            <ReviewedEuCheck
              key={`eu-statute:${session.epoch}:${caseId}:${briefId}:${snapshot}`}
              api={api}
              scope={{ caseId, briefId, snapshot }}
            />
          )}
          <RegionalClause
            key={`be-region:${session.epoch}:${caseId}:${briefId}:${snapshot}`}
            api={api}
            scope={{ caseId, briefId, snapshot }}
            binding={report.coverage.reviewed_vlaamse_codex}
            history={historical}
          />
        </section>
      )}
      {activeView === 'coverage' && (
        <section
          id="wb-panel-coverage"
          className="workspace-tabpanel"
          role="tabpanel"
          aria-labelledby="wb-tab-coverage"
          aria-label={t('wbTabCoverage')}
        >
          <CoverageSummary
            key={`${session.epoch}:${caseId}:${briefId}:${snapshot}:${historical}`}
            api={api}
            scope={{ caseId, briefId, snapshot, historical }}
            sources={report.sources}
            coverage={report.coverage}
            crossExhibitReconciliation={report.cross_exhibit_reconciliation}
            findings={exhibitFindings}
            onSelectReference={selectReference}
          />
        </section>
      )}
      {activeView === 'ai' && luna.showAiTab && (
        <section
          id="wb-panel-ai"
          className="workspace-tabpanel"
          role="tabpanel"
          aria-labelledby="wb-tab-ai"
          aria-label={t('wbTabAi')}
        >
          <LunaDeepReview state={luna} />
        </section>
      )}
      {activeView === 'review' && (
        <div
          className="mobile-pane-switcher"
          role="group"
          aria-label={t('wbMobilePaneLabel')}
        >
          <div className="mobile-pane-switcher-buttons">
            {(
              [
                ['queue', `${t('wbMobileQueue')} (${filtered.length})`],
                ['draft', t('wbMobileDraft')],
                ['source', t('wbMobileSource')],
              ] as const
            ).map(([pane, label]) => (
              <button
                key={pane}
                type="button"
                className="button button-secondary button-compact"
                aria-pressed={mobilePane === pane}
                onClick={() => setMobilePane(pane)}
              >
                {label}
              </button>
            ))}
          </div>
          {selected && (
            <p className="mobile-pane-selected small">
              <strong>{selected.literal}</strong> ·{' '}
              <span>{categoryLabel(triageCategoryOf(selected))}</span>
            </p>
          )}
        </div>
      )}
      {activeView === 'review' && failureBanners.length > 0 && (
        <div
          className="report-failure-banners"
          role="region"
          aria-label={t('scopeLimits')}
        >
          {failureBanners.map((banner) => {
            const textKey =
              banner.kind === 'inventory_unconfirmed'
                ? 'bannerInventoryUnconfirmed'
                : banner.kind === 'pagination_unmapped'
                  ? 'bannerPaginationUnmapped'
                  : banner.kind === 'ocr_unreliable'
                    ? 'bannerOcrUnreliable'
                    : banner.kind === 'failed_source_pages'
                      ? 'bannerFailedSourcePages'
                      : 'bannerPartialCoverage';
            const bannerFilterKind = banner.filterable
              ? (banner.kind as FilterableFailureBannerKind)
              : null;
            return (
              <div
                key={banner.kind}
                className="report-failure-banner"
                data-tone={banner.tone}
              >
                <span className="report-failure-text">
                  <strong className="report-failure-count">
                    <IconTone tone={banner.tone} size={14} /> ({banner.count})
                  </strong>{' '}
                  {t(textKey)}
                </span>
                <span className="report-failure-actions">
                  {bannerFilterKind && (
                    <button
                      type="button"
                      className="button button-ghost button-compact"
                      aria-pressed={filter === bannerFilterKind}
                      onClick={() => {
                        const applyBanner = () => {
                          setFilter((current) =>
                            current === bannerFilterKind
                              ? 'attention'
                              : bannerFilterKind,
                          );
                          resetPage();
                        };
                        if (activeView !== 'review') {
                          switchView('review', undefined, applyBanner);
                        } else {
                          applyBanner();
                        }
                      }}
                    >
                      {t('bannerFilterAction')}
                    </button>
                  )}
                  {banner.kind === 'inventory_unconfirmed' && !historical && (
                    <>
                      <button
                        type="button"
                        className="button button-secondary button-compact"
                        aria-expanded={showInlineInventory}
                        onClick={() => setShowInlineInventory((open) => !open)}
                      >
                        {t('bannerInventoryInlineBtn')}
                      </button>
                      <Link
                        className="button button-compact"
                        to={`/matters/${caseId}/inventory`}
                      >
                        {t('bannerInventoryAction')}
                      </Link>
                    </>
                  )}
                </span>
              </div>
            );
          })}
        </div>
      )}
      {activeView === 'review' && showInlineInventory && !historical && (
        <section
          className="draft-context"
          aria-label={t('bannerInventoryInlineTitle')}
        >
          <h2>{t('bannerInventoryInlineTitle')}</h2>
          <p className="small">{t('bannerInventoryInlineHint')}</p>
          <ul className="matter-list">
            {exhibitFindings
              .filter(
                (f) =>
                  f.identity === 'not_assessed' ||
                  f.reason === 'INVENTORY_UNCONFIRMED',
              )
              .slice(0, 12)
              .map((f) => (
                <li key={f.reference_id}>
                  <strong>{f.literal}</strong> ·{' '}
                  <span className="small">
                    {stateLabel(f.identity, 'identity')}
                    {f.reason === 'INVENTORY_UNCONFIRMED'
                      ? ` — ${t('bannerInventoryUnconfirmed')}`
                      : ''}
                  </span>
                </li>
              ))}
          </ul>
          <Link className="button" to={`/matters/${caseId}/inventory`}>
            {t('bannerInventoryAction')}
          </Link>
        </section>
      )}
      {activeView === 'review' && (
        <div
          id="wb-panel-review"
          className="workbench-shell"
          role="tabpanel"
          aria-labelledby="wb-tab-review"
          aria-label={t('wbTabReview')}
        >
          <div
            className="review-layout"
            ref={layoutRef}
            data-queue-width={queueWidth}
            data-mobile-pane={mobilePane}
          >
            <section
              className="queue"
              aria-label={t('ariaReferencesQueue')}
              ref={queueRef}
              onKeyDown={(event) => {
                if (
                  event.defaultPrevented ||
                  event.altKey ||
                  event.ctrlKey ||
                  event.metaKey ||
                  event.shiftKey ||
                  event.nativeEvent.isComposing ||
                  !(event.target instanceof HTMLButtonElement) ||
                  !event.target.classList.contains('finding') ||
                  (event.key !== 'j' && event.key !== 'k' && event.key !== ' ')
                )
                  return;
                if (event.key === ' ') {
                  event.preventDefault();
                  const referenceId = event.target.dataset.referenceId;
                  const trigger = event.target;
                  if (referenceId && referenceId !== selected?.reference_id) {
                    dirtyGuard.requestTransition(
                      () => {
                        setParams(
                          (current) => {
                            current.set('finding', referenceId);
                            return current;
                          },
                          { replace: true, state: location.state },
                        );
                        inspectionRef.current?.focus();
                      },
                      { scope: 'finding', restoreFocus: trigger },
                    );
                    return;
                  }
                  inspectionRef.current?.focus();
                  return;
                }
                const currentReference = event.target.dataset.referenceId;
                const index = filtered.findIndex(
                  (finding) => finding.reference_id === currentReference,
                );
                const nextIndex = index + (event.key === 'j' ? 1 : -1);
                const next = index < 0 ? undefined : filtered[nextIndex];
                if (next) {
                  event.preventDefault();
                  const trigger = event.target;
                  dirtyGuard.requestTransition(
                    () => {
                      focusReference.current = next.reference_id;
                      setParams(
                        (current) => {
                          current.set('finding', next.reference_id);
                          current.set(
                            'page',
                            String(Math.floor(nextIndex / pageSize)),
                          );
                          return current;
                        },
                        { replace: true, state: location.state },
                      );
                    },
                    { scope: 'finding', restoreFocus: trigger },
                  );
                }
              }}
            >
              <h2>
                {t('findingsHeading')} <span>{exhibitFindings.length}</span>
              </h2>
              <p role="status">
                {exhibitFindings.filter(needsAttention).length}{' '}
                {t('queueAttentionCount')} {exhibitFindings.length}{' '}
                {t('queueDetectedSuffix')}
              </p>
              <p role="status">
                {filtered.length} {t('queueFilteredSuffix')}
                {selected &&
                !filtered.some((f) => f.reference_id === selected.reference_id)
                  ? t('queueOutsideFilterNote')
                  : ''}
              </p>
              <div className="catalog-actions queue-filter-group">
                <button
                  className="button button-secondary button-compact"
                  aria-pressed={filter === 'attention'}
                  onClick={() => {
                    setFilter('attention');
                    resetPage();
                  }}
                >
                  {t('filterAttention')}
                </button>
                <button
                  className="button button-secondary button-compact"
                  aria-pressed={filter === 'all'}
                  onClick={() => {
                    setFilter('all');
                    resetPage();
                  }}
                >
                  {t('filterAll')}
                </button>
              </div>
              <label className="queue-search-field">
                {t('searchLabel')}
                <input
                  value={search}
                  onChange={(event) => {
                    setSearch(event.target.value);
                    resetPage();
                  }}
                  placeholder={t('searchPlaceholder')}
                  maxLength={200}
                />
              </label>
              {search && (
                <button
                  className="button button-secondary button-compact"
                  onClick={() => {
                    setSearch('');
                    resetPage();
                  }}
                >
                  {t('clearReferenceSearch')}
                </button>
              )}
              <p className="small">{t('queueShortcutHint')}</p>
              {exhibitFindings.length === 0 ? (
                <p>{t('noRefsDetected')}</p>
              ) : visible.length === 0 ? (
                <p>{t('noRefsInFilter')}</p>
              ) : (
                <ul>
                  {visible.map((f) => (
                    <li key={f.reference_id}>
                      <button
                        className={`finding ${needsAttention(f) ? 'finding-attention' : 'finding-unflagged'}`}
                        data-reference-id={f.reference_id}
                        aria-current={
                          f.reference_id === selected?.reference_id
                            ? 'true'
                            : undefined
                        }
                        onClick={(event) => {
                          if (f.reference_id === selected?.reference_id) {
                            if (window.innerWidth < 768) setMobilePane('draft');
                            return;
                          }
                          dirtyGuard.requestTransition(
                            () => {
                              if (window.innerWidth < 768)
                                setMobilePane('draft');
                              setParams(
                                (p) => {
                                  p.set('finding', f.reference_id);
                                  return p;
                                },
                                { replace: true, state: location.state },
                              );
                            },
                            {
                              scope: 'finding',
                              restoreFocus: event.currentTarget,
                            },
                          );
                        }}
                      >
                        {f.reference_id === selected?.reference_id && (
                          <motion.span
                            className="cockpit-selected-outline"
                            aria-hidden="true"
                            initial={reduceMotion ? false : { opacity: 0 }}
                            animate={{ opacity: 1 }}
                            transition={{ duration: reduceMotion ? 0 : 0.16 }}
                          />
                        )}
                        {f.literal}
                        <small>
                          <span
                            className="finding-category-pill"
                            data-tone={TRIAGE_TONE[triageCategoryOf(f)]}
                          >
                            <IconTone
                              tone={TRIAGE_TONE[triageCategoryOf(f)]}
                              size={12}
                            />{' '}
                            {categoryLabel(triageCategoryOf(f))}
                          </span>{' '}
                          ·{' '}
                          {secondaryDimensionCue(
                            f,
                            locale,
                            dimensionLabel,
                            stateLabel,
                          )}
                        </small>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {filtered.length > pageSize && (
                <nav aria-label={t('queueRefPagesLabel')}>
                  <p className="tabular-nums">
                    {page * pageSize + 1}–
                    {Math.min((page + 1) * pageSize, filtered.length)} /{' '}
                    {filtered.length}
                  </p>
                  <button
                    className="button"
                    disabled={page === 0}
                    onClick={(event) => movePage(page - 1, event.currentTarget)}
                  >
                    {t('queuePrevRefs')}
                  </button>
                  <button
                    className="button"
                    disabled={(page + 1) * pageSize >= filtered.length}
                    onClick={(event) => movePage(page + 1, event.currentTarget)}
                  >
                    {t('queueNextRefs')}
                  </button>
                </nav>
              )}
            </section>
            <SplitHandle
              containerRef={layoutRef}
              label="Resize findings queue"
              value={queueWidth}
              min={240}
              max={420}
              step={10}
              unit="px"
              reset={300}
              onChange={setQueueWidth}
              className="cockpit-queue-splitter"
            />
            <section
              className="inspection"
              id="inspection"
              aria-labelledby="finding-title"
              ref={inspectionRef}
              tabIndex={-1}
            >
              {selected ? (
                <>
                  <FindingInspection
                    key={`${session.epoch}:${caseId}:${briefId}:${snapshot}:${selected.reference_id}:${historical}`}
                    finding={selected}
                    findings={projection.orderedAll}
                    onSelectReference={selectReference}
                    historical={historical}
                    sourceWidth={sourceWidth}
                    onSourceWidthChange={setSourceWidth}
                    readingMode={readingMode}
                    onReadingModeChange={setReadingMode}
                    renderSource={renderSource}
                    renderDraft={renderDraft}
                    renderReview={renderReview}
                    onNext={
                      nextFinding
                        ? () => {
                            dirtyGuard.requestTransition(
                              () => {
                                focusReference.current =
                                  nextFinding.reference_id;
                                setParams(
                                  (p) => {
                                    p.set('finding', nextFinding.reference_id);
                                    p.set(
                                      'page',
                                      String(
                                        Math.floor(
                                          (selectedQueueIndex + 1) / pageSize,
                                        ),
                                      ),
                                    );
                                    return p;
                                  },
                                  { replace: true, state: location.state },
                                );
                              },
                              { scope: 'finding' },
                            );
                          }
                        : undefined
                    }
                  />
                </>
              ) : (
                <h2 id="finding-title">No reference selected</h2>
              )}
              <p className="small">
                Snapshot <code>{report.snapshot_hash}</code>
              </p>
            </section>
          </div>
        </div>
      )}
    </>
  );
}

/**
 * Only displays snapshot-frozen, derived-text warnings. The lexical window
 * is never a verified PDF crop, NLI result or legal support classification.
 */
function ParaphraseGuardPanel({ finding }: { finding: FindingView }) {
  const { t } = useLocale();
  const raw = finding.paraphrase_guard;
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return <Notice>{t('noGuardedTermNotice')}</Notice>;
  }
  const guard = raw as Record<string, unknown>;
  if (
    guard.schema !== 'caseproof-paraphrase-review-guard-v1' ||
    guard.semantic_support !== 'not_assessed'
  )
    return (
      <Notice error>
        Unsupported guarded-term assessment. Review the original.
      </Notice>
    );
  const warnings = Array.isArray(guard.warnings)
    ? guard.warnings
        .slice(0, 24)
        .filter(
          (x): x is Record<string, unknown> =>
            x !== null && typeof x === 'object' && !Array.isArray(x),
        )
    : [];
  const candidateTerms = Array.isArray(guard.candidate_terms)
    ? guard.candidate_terms
        .slice(0, 24)
        .filter(
          (x): x is Record<string, unknown> =>
            x !== null && typeof x === 'object' && !Array.isArray(x),
        )
    : [];
  const reasonCodes = Array.isArray(guard.reason_codes)
    ? guard.reason_codes
        .slice(0, 12)
        .filter((x): x is string => typeof x === 'string')
    : [];
  const excerpt =
    typeof guard.source_excerpt === 'string'
      ? guard.source_excerpt.slice(0, 760)
      : '';
  const sourceVersion =
    typeof guard.source_version_id === 'string'
      ? guard.source_version_id.slice(0, 100)
      : 'unresolved';
  const pdfPage =
    typeof guard.pdf_page === 'number' && Number.isInteger(guard.pdf_page)
      ? guard.pdf_page
      : null;
  return (
    <section
      className="paraphrase-review-guard"
      aria-label="Deterministic paraphrase review warnings"
    >
      <h4>Guarded-term review — human assessment required</h4>
      <p>
        No automated claim verification. These lexical signals are warnings,
        never contradictions, support findings, or authenticated PDF locations.
      </p>
      <p className="small">
        Source version {sourceVersion}
        {pdfPage !== null
          ? ` · physical PDF page ${pdfPage}`
          : ' · pinpoint unavailable'}
        {' · '}Human support: not assessed by this guard
      </p>
      {warnings.length > 0 ? (
        <ul aria-label="Guarded terms requiring attention">
          {warnings.map((w, index) =>
            typeof w.kind === 'string' && typeof w.term === 'string' ? (
              <li key={index}>
                <strong>{w.kind.replaceAll('_', ' ')}:</strong>{' '}
                {w.term.slice(0, 96)} — not found in the nearby derived passage;
                inspect original pixels and adjacent paragraphs
              </li>
            ) : null,
          )}
        </ul>
      ) : (
        <p>
          {reasonCodes.length > 0
            ? 'Guarded terms could not be compared reliably. Inspect the original page and adjoining evidence.'
            : 'No lexical discrepancy identified. This does not establish semantic support.'}
        </p>
      )}
      {reasonCodes.length > 0 && candidateTerms.length > 0 && (
        <details>
          <summary>Unassessed guarded terms from the draft</summary>
          <ul aria-label="Guarded terms requiring original source inspection">
            {candidateTerms.map((item, index) =>
              typeof item.kind === 'string' && typeof item.term === 'string' ? (
                <li key={index}>
                  {item.kind.replaceAll('_', ' ')}: {item.term.slice(0, 96)}
                </li>
              ) : null,
            )}
          </ul>
          <p className="small">
            These terms were extracted only from the draft, not confirmed absent
            from any original exhibit.
          </p>
        </details>
      )}
      {reasonCodes.length > 0 && (
        <p className="small">
          Review limitations:{' '}
          {reasonCodes.join(', ').replaceAll('_', ' ').toLowerCase()}.
        </p>
      )}
      {excerpt && (
        <details>
          <summary>Read adjacent derived source context</summary>
          <blockquote>{excerpt}</blockquote>
          <p className="small">
            Derived page text for navigation only. The original PDF remains
            authoritative for inspection.
          </p>
        </details>
      )}
    </section>
  );
}

function QuoteContext({ finding }: { finding: FindingView }) {
  const [showMatches, setShowMatches] = useState(false);
  const quote = finding.quoted_text;
  const source = finding.source_text_context;
  const validQuote =
    typeof quote === 'string' && quote.length > 0 && quote.length <= 1000;
  const validSource =
    typeof source === 'string' && source.length > 0 && source.length <= 4000;
  const { t } = useLocale();
  const comparison =
    validQuote && validSource ? quoteMatches(source, quote) : null;
  const lexicalCue = detectLexicalCue(
    validQuote ? quote : finding.literal,
    validSource ? source : null,
    finding.literal,
    finding.evidence_status,
  );
  const status = finding.evidence_status;
  const unresolved =
    status !== undefined &&
    (!status ||
      typeof status !== 'object' ||
      !('resolution' in status) ||
      status.resolution === 'not_assessed');
  const lexicalCueTitle =
    lexicalCue?.kind === 'status_mismatch'
      ? t('statusCueFlagTitle')
      : lexicalCue?.kind === 'invoice_issued_not_paid'
        ? t('lexicalCueInvoiceTitle')
        : lexicalCue?.kind === 'preliminary_expert_not_definitive'
          ? t('lexicalCueExpertTitle')
          : lexicalCue?.kind === 'contradictory_evidence'
            ? t('lexicalCueContradictoryTitle')
            : t('lexicalCueReservationTitle');
  return (
    <section
      className="draft-context quote-derived-section"
      aria-label={t('ariaQuotationDerived')}
    >
      <h3>{t('quoteCardTitle')}</h3>
      <ParaphraseGuardPanel finding={finding} />
      {unresolved && <p className="small">{t('evidenceStatusUnresolved')}</p>}
      {lexicalCue && (
        <div
          className="report-failure-banner"
          data-tone="warning"
          role="note"
          aria-label={lexicalCueTitle}
        >
          <div>
            <strong>
              <span aria-hidden="true">!</span> {lexicalCueTitle}
            </strong>
            <p className="small">
              {t('statusCueFlagClaimVsSource')}{' '}
              <code>{lexicalCue.draftCue}</code> ↔{' '}
              <code>{lexicalCue.sourceCue}</code>
            </p>
            <p className="small">{t('lexicalCueStatusDisclaimer')}</p>
          </div>
        </div>
      )}
      <p>{t('quoteCompareHint')}</p>
      <h4>{t('quoteInDraftHeading')}</h4>
      <p className="quote-text">{validQuote ? quote : t('quoteUnavailable')}</p>
      <h4>{t('extractedSourceHeading')}</h4>
      {validSource ? (
        <>
          {comparison && (
            <button
              type="button"
              className="button button-secondary button-compact"
              aria-pressed={showMatches}
              onClick={() => setShowMatches((value) => !value)}
            >
              {showMatches
                ? 'Hide exact text highlights'
                : 'Highlight exact text occurrences'}
            </button>
          )}
          {showMatches && comparison && (
            <p role="status">
              {comparison.occurrences} exact occurrences in the supplied derived
              text. Highlights are text navigation only, not verified source
              locations.
            </p>
          )}
          <pre>
            {showMatches && comparison
              ? comparison.segments.map((segment, index) =>
                  segment.matched ? (
                    <mark key={index}>{segment.text}</mark>
                  ) : (
                    segment.text
                  ),
                )
              : source}
          </pre>
          <p>
            Derived page text; it may contain OCR errors and does not identify a
            verified crop.
            {finding.source_text_context_partial === false
              ? ''
              : ' The supplied text may be incomplete.'}
          </p>
        </>
      ) : (
        <p>{t('extractedSourceUnavailable')}</p>
      )}
      {finding.translation_review_required === true && (
        <Notice>{t('translationNotice')}</Notice>
      )}
    </section>
  );
}

function FindingInspection({
  finding,
  findings,
  onSelectReference,
  historical,
  sourceWidth,
  onSourceWidthChange,
  readingMode,
  onReadingModeChange,
  renderSource,
  renderDraft,
  renderReview,
  onNext,
}: {
  finding: FindingView;
  findings: readonly FindingView[];
  onSelectReference: (
    referenceId: string,
    options?: {
      restoreFocus?: HTMLElement | null;
      focusExhibitKey?: string | null;
    },
  ) => void;
  historical: boolean;
  sourceWidth: number;
  onSourceWidthChange: (width: number) => void;
  readingMode: 'split' | 'draft' | 'source';
  onReadingModeChange: (mode: 'split' | 'draft' | 'source') => void;
  renderSource?:
    | ((
        finding: FindingView,
        historical: boolean,
        onInspected: () => void,
      ) => ReactNode)
    | undefined;
  renderDraft?:
    ((finding: FindingView, historical: boolean) => ReactNode) | undefined;
  renderReview?:
    | ((
        finding: FindingView,
        historical: boolean,
        inspected: boolean,
        onNext: (() => void) | undefined,
      ) => ReactNode)
    | undefined;
  onNext: (() => void) | undefined;
}) {
  const [inspected, setInspected] = useState(false);
  const readerRef = useRef<HTMLDivElement>(null);
  const widthControlId = useId();
  const reduceMotion = useReducedMotion();
  const { t, categoryLabel } = useLocale();
  const category = triageCategoryOf(finding);
  return (
    <div className="cockpit-reader">
      <div className="cockpit-toolbar">
        <div
          className="cockpit-view-switch"
          role="group"
          aria-label={t('ariaReadingLayout')}
        >
          <button
            type="button"
            className="button button-secondary button-compact"
            aria-pressed={readingMode === 'split'}
            onClick={() => onReadingModeChange('split')}
          >
            {t('splitView')}
          </button>
          <button
            type="button"
            className="button button-secondary button-compact"
            aria-pressed={readingMode === 'draft'}
            onClick={() => onReadingModeChange('draft')}
          >
            {t('draftFocus')}
          </button>
          <button
            type="button"
            className="button button-secondary button-compact"
            aria-pressed={readingMode === 'source'}
            onClick={() => onReadingModeChange('source')}
          >
            {t('sourceFocus')}
          </button>
        </div>
        <div
          className="cockpit-resize-controls"
          hidden={readingMode !== 'split'}
        >
          <label htmlFor={widthControlId}>
            {t('sourceWidthLabel')} {sourceWidth}px
          </label>
          <input
            id={widthControlId}
            type="range"
            min={320}
            max={560}
            step={10}
            value={sourceWidth}
            onChange={(event) =>
              onSourceWidthChange(Number(event.target.value))
            }
            aria-label="Source evidence panel width"
          />
          <button
            type="button"
            className="button button-ghost button-compact"
            onClick={() => onSourceWidthChange(400)}
          >
            {t('restoreSourceWidth')}
          </button>
        </div>
      </div>
      <motion.p
        key={readingMode}
        className="cockpit-reading-summary"
        initial={reduceMotion ? false : { opacity: 0, y: 3 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: reduceMotion ? 0 : 0.16, ease: 'easeOut' }}
        aria-live="polite"
      >
        {readingMode === 'split'
          ? t('readingSplitNote')
          : readingMode === 'draft'
            ? t('readingDraftNote')
            : t('readingSourceNote')}
      </motion.p>
      <div
        ref={readerRef}
        className={`cockpit-inspection cockpit-mode-${readingMode}`}
        data-source-width={sourceWidth}
      >
        <div className="cockpit-draft">
          <p className="eyebrow">{t('selectedReference')}</p>
          <h2 id="finding-title">{finding.literal}</h2>
          <span
            className="finding-category-pill"
            data-tone={TRIAGE_TONE[category]}
          >
            <IconTone tone={TRIAGE_TONE[category]} size={12} />{' '}
            {categoryLabel(category)}
          </span>
          <dl className="dimensions cockpit-reference-dimensions">
            <StateValue
              label="Identity"
              dimension="identity"
              value={finding.identity}
            />
            <StateValue
              label="Page mapping"
              dimension="page_mapping"
              value={finding.page_mapping}
            />
            <StateValue
              label="Fidelity"
              dimension="fidelity"
              value={finding.fidelity}
            />
            <StateValue
              label="Human support (frozen report)"
              dimension="support"
              value={finding.support}
            />
          </dl>
          {(triageCategoryOf(finding) === 'correspondance' ||
            finding.fidelity === 'exact_match') && (
            <p className="small finding-scope-note">
              {t('findingMatchScopeInline')}
            </p>
          )}
          <header className="cockpit-pane-heading cockpit-doc-tabbar">
            <h3 className="pane-tab-title">
              <IconFileDocx size={14} />
              <span>{t('draftHeading')}</span>
              <span className="doc-type-chip doc-type-docx">DOCX</span>
            </h3>
            <span>{t('draftPaneSubtitle')}</span>
          </header>
          {renderDraft?.(finding, historical)}
          <QuoteContext finding={finding} />
        </div>
        {readingMode === 'split' && (
          <SplitHandle
            containerRef={readerRef}
            label="Resize draft and source panels"
            value={sourceWidth}
            min={320}
            max={560}
            step={10}
            unit="px"
            reset={400}
            fromEnd
            onChange={onSourceWidthChange}
            className="cockpit-draft-splitter"
          />
        )}
        <div className="cockpit-evidence">
          <header className="cockpit-pane-heading cockpit-doc-tabbar">
            <h3 className="pane-tab-title">
              <IconFilePdf size={14} />
              <span>{t('sourceEvidenceHeading')}</span>
              <span className="doc-type-chip doc-type-pdf">PDF</span>
            </h3>
            <span>
              {finding.literal} · {t('originalPdfTag')}
            </span>
          </header>
          <ExhibitSelector
            findings={findings}
            selectedReferenceId={finding.reference_id}
            onSelectReference={onSelectReference}
          />
          {renderSource ? (
            renderSource(finding, historical, () => setInspected(true))
          ) : (
            <Notice error>
              Preserved source viewer unavailable. No human source inspection
              may be recorded.
            </Notice>
          )}
          {renderReview?.(finding, historical, inspected, onNext)}
        </div>
      </div>
    </div>
  );
}

function CoverageSummary({
  api,
  scope,
  sources,
  coverage,
  crossExhibitReconciliation,
  findings,
  onSelectReference,
}: {
  api: ApiClient;
  scope: {
    caseId: string;
    briefId: string;
    snapshot: string;
    historical: boolean;
  };
  sources: unknown;
  coverage: Record<string, unknown>;
  crossExhibitReconciliation?: unknown;
  findings: FindingView[];
  onSelectReference: (reference: string) => void;
}) {
  const [selectedPage, setSelectedPage] = useState<{
    versionId: string;
    sha256: string;
    length: number;
    page: number;
  } | null>(null);
  const ledger = coverageRegions(coverage);
  const pageLedger = coveragePages(coverage);
  const progress = processingProgress(coverage);
  const drafts = Array.isArray(sources)
    ? sources.filter((source: unknown) => {
        if (!source || typeof source !== 'object' || Array.isArray(source))
          return false;
        const row = source as Record<string, unknown>;
        return (
          row.role === 'draft' &&
          row.version_id === scope.briefId &&
          row.media_type ===
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document' &&
          typeof row.sha256 === 'string' &&
          /^[0-9a-f]{64}$/.test(row.sha256) &&
          typeof row.byte_length === 'number' &&
          Number.isSafeInteger(row.byte_length) &&
          row.byte_length > 0 &&
          row.byte_length <= capacity.max_source_bytes
        );
      })
    : [];
  const draft =
    drafts.length === 1
      ? (drafts[0] as { sha256: string; byte_length: number })
      : null;
  const referencesByPage = new Map<string, FindingView>();
  const referencesByRegion = new Map<string, FindingView>();
  for (const finding of findings) {
    if (
      finding.page_mapping === 'mapped' &&
      typeof finding.version_id === 'string' &&
      typeof finding.source_sha256 === 'string' &&
      typeof finding.pdf_page === 'number'
    ) {
      const key = JSON.stringify([
        finding.version_id,
        finding.source_sha256,
        finding.pdf_page,
      ]);
      if (!referencesByPage.has(key)) referencesByPage.set(key, finding);
    }
    if (
      typeof finding.region === 'string' &&
      !referencesByRegion.has(finding.region)
    )
      referencesByRegion.set(finding.region, finding);
  }
  const count = (key: string) =>
    typeof coverage[key] === 'number' &&
    Number.isInteger(coverage[key]) &&
    (coverage[key] as number) >= 0
      ? (coverage[key] as number)
      : null;
  const values = [
    ['Detected references', count('detected')],
    ['Checked identity and pinpoint', count('checked')],
    ['Unresolved', count('unresolved')],
    ['Unsupported notation', count('unsupported_references')],
    ['Unprocessed DOCX regions', count('unprocessed_regions')],
    ['Pending inventory exceptions', count('inventory_exceptions_pending')],
    ['Known source pages', count('source_pages_known_total')],
    [
      'Total source pages',
      pageLedger.unknown ? null : count('source_pages_total'),
    ],
    ['Pages processed by OCR worker', count('source_pages_ocr_processed')],
    ['Pages failed or not processed', count('source_pages_failed_or_skipped')],
    ['Visual pages completed', count('visual_pages_completed')],
    ['Visual findings not assessed', count('visual_findings_not_assessed')],
  ] as const;
  const { t } = useLocale();
  return (
    <section
      aria-label={t('ariaVerificationCoverage')}
      id="coverage"
      className="draft-context coverage-summary-section"
    >
      <h3>Coverage and exclusions</h3>
      <p>
        These denominators describe assessed scope, not legal support or full
        reference recall.
      </p>
      <dl className="dimensions">
        {values.map(([label, value]) => (
          <div className="dimension" key={label}>
            <dt>{label}</dt>
            <dd>{value === null ? 'Not supplied' : value}</dd>
          </div>
        ))}
      </dl>
      {progress && (
        <section
          aria-label={t('processingProgressHeading')}
          className="processing-progress"
        >
          <h4>{t('processingProgressHeading')}</h4>
          <progress
            max={Math.max(1, progress.citedPagesTotal)}
            value={Math.min(
              progress.citedPagesProcessed,
              Math.max(1, progress.citedPagesTotal),
            )}
            aria-label={t('processingCitedLabel')}
          />
          <dl className="dimensions">
            <div className="dimension">
              <dt>{t('processingCitedLabel')}</dt>
              <dd>
                {progress.citedPagesProcessed} / {progress.citedPagesTotal}
              </dd>
            </div>
            <div className="dimension">
              <dt>{t('processingRemainingCitedLabel')}</dt>
              <dd>{progress.citedPagesRemaining}</dd>
            </div>
            <div className="dimension">
              <dt>{t('processingFailedCitedLabel')}</dt>
              <dd>{progress.citedPagesFailed}</dd>
            </div>
            <div className="dimension">
              <dt>{t('processingUncitedLabel')}</dt>
              <dd>{progress.uncitedPagesNotProcessed}</dd>
            </div>
            <div className="dimension">
              <dt>{t('processingCacheHitsLabel')}</dt>
              <dd>{progress.ocrCacheHits}</dd>
            </div>
            <div className="dimension">
              <dt>{t('processingReliableOcrLabel')}</dt>
              <dd>{progress.reliableOcrPages}</dd>
            </div>
            <div className="dimension">
              <dt>{t('processingUnreliableOcrLabel')}</dt>
              <dd>{progress.unreliableOcrPages}</dd>
            </div>
          </dl>
          <p className="small">{t('processingHumanNote')}</p>
        </section>
      )}
      {coverage.reference_recall_measured !== true && (
        <Notice>
          Reference detection recall has not been measured; an absence of
          references cannot mean all claims were checked.
        </Notice>
      )}
      {coverage.text_coverage_complete !== true && (
        <Notice>
          DOCX text coverage is partial or unknown. Unsupported regions may
          contain additional assertions.
        </Notice>
      )}
      <WordParagraphScope value={coverage.word_paragraph_scan} />
      <ExhibitReconciliation
        value={coverage.exhibit_reconciliation}
        sources={sources}
      />
      <CrossExhibitReconciliation
        value={crossExhibitReconciliation}
        onSelectReference={onSelectReference}
      />
      {!scope.historical && draft && (
        <ClaimCoverage
          api={api}
          scope={{ ...scope, draftHash: draft.sha256 }}
        />
      )}
      {Array.isArray(coverage.limits) && (
        <ul>
          {coverage.limits
            .filter((x): x is string => typeof x === 'string')
            .map((limit) => (
              <li key={limit}>{limit}</li>
            ))}
        </ul>
      )}
      <details>
        <summary>DOCX region coverage</summary>
        {ledger.unknown && (
          <Notice>Region coverage is unavailable or unknown.</Notice>
        )}
        {ledger.invalid && (
          <Notice error>
            Some region entries could not be displayed safely.
          </Notice>
        )}
        {ledger.limited && (
          <Notice>Only the first 1,000 region entries are shown.</Notice>
        )}
        {ledger.regions.length === 0 ? (
          <p>
            No region entries are available. This does not prove complete
            coverage.
          </p>
        ) : (
          <ul aria-label="DOCX coverage regions">
            {ledger.regions.map((region, index) => {
              const reference = referencesByRegion.get(region.part);
              return (
                <li key={`${region.part}:${index}`}>
                  <p>
                    {region.part} · {region.kind}
                  </p>
                  <p>
                    Status: {region.status} · Reason: {region.reason}
                  </p>
                  {reference ? (
                    <button
                      type="button"
                      className="button"
                      onClick={() => onSelectReference(reference.reference_id)}
                    >
                      Open detected reference in this region
                    </button>
                  ) : (
                    <p>
                      No detected reference is available for navigation in this
                      region.
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <p>
          Text extraction, visual inspection and editability are separate; a
          listed region is not a verified finding.
        </p>
        {draft && (
          <OriginalDraftDownload
            api={api}
            {...scope}
            sha256={draft.sha256}
            length={draft.byte_length}
          />
        )}
        {!draft && (
          <p>Preserved original DOCX access is unavailable for this report.</p>
        )}
      </details>
      <details>
        <summary>Source-page processing</summary>
        {pageLedger.unknown && (
          <Notice>
            The total source-page count is unavailable, unknown or inconsistent.
          </Notice>
        )}
        {pageLedger.invalid && (
          <Notice error>
            Some page entries could not be displayed safely.
          </Notice>
        )}
        {pageLedger.limited && (
          <Notice>Only the first 1,000 page entries are shown.</Notice>
        )}
        {pageLedger.pages.length === 0 ? (
          <p>No source-page entries are available.</p>
        ) : (
          <ul aria-label="Source-page processing ledger">
            {pageLedger.pages.map((page, index) => {
              const key = JSON.stringify([
                page.versionId,
                page.sha256,
                page.page,
              ]);
              const reference = referencesByPage.get(key);
              const matching = Array.isArray(sources)
                ? sources.filter((source: unknown) => {
                    if (
                      !source ||
                      typeof source !== 'object' ||
                      Array.isArray(source)
                    )
                      return false;
                    const row = source as Record<string, unknown>;
                    return (
                      row.version_id === page.versionId &&
                      row.sha256 === page.sha256 &&
                      row.media_type === 'application/pdf' &&
                      typeof row.byte_length === 'number' &&
                      Number.isSafeInteger(row.byte_length) &&
                      row.byte_length > 0 &&
                      row.byte_length <= capacity.max_source_bytes
                    );
                  })
                : [];
              const length =
                matching.length === 1
                  ? (matching[0] as Record<string, unknown>).byte_length
                  : null;
              return (
                <li key={`${key}:${index}`}>
                  <p>
                    Source version {page.versionId} · PDF page {page.page}
                  </p>
                  <p>
                    Processing: {page.method} · Reason:{' '}
                    {page.reason ?? 'Not supplied'}
                  </p>
                  {reference ? (
                    <button
                      type="button"
                      className="button"
                      onClick={() => onSelectReference(reference.reference_id)}
                    >
                      Open reference on this source page
                    </button>
                  ) : (
                    <p>
                      No mapped reference is available for this source page.
                    </p>
                  )}
                  {typeof length === 'number' &&
                    page.page <= capacity.max_pdf_pages_per_source && (
                      <button
                        type="button"
                        className="button"
                        onClick={() =>
                          setSelectedPage({
                            versionId: page.versionId,
                            sha256: page.sha256,
                            length,
                            page: page.page,
                          })
                        }
                      >
                        Open preserved PDF page {page.page}
                      </button>
                    )}
                  {(typeof length !== 'number' ||
                    page.page > capacity.max_pdf_pages_per_source) && (
                    <p>
                      Preserved PDF page access is unavailable for this entry.
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <p>
          Page processing is not proof of source identity, fidelity or human
          support.
        </p>
      </details>
      {selectedPage && (
        <CoverageSource
          key={`${selectedPage.versionId}:${selectedPage.sha256}:${selectedPage.page}`}
          api={api}
          {...scope}
          {...selectedPage}
          onClose={() => setSelectedPage(null)}
        />
      )}
      <details>
        <summary>Machine-readable coverage record</summary>
        <pre>{JSON.stringify(coverage, null, 2)}</pre>
      </details>
    </section>
  );
}
