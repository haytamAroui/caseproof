import { useState, type ReactNode } from 'react';
import type { ApiClient, DossierView, FindingView } from '../../shared/api';
import { workbenchCopy } from './workbenchCopy';
import { useLocale } from '../../shared/i18n';
import { FrozenStatutorySource } from './FrozenStatutorySource';
import { OriginalPublicationSource } from './OriginalPublicationSource';
import { ReviewedEditionChoice } from './ReviewedEditionChoice';
import { LegalModelAdvisory } from './LegalModelAdvisory';
import { SelectedClaimAdvisory } from './SelectedClaimAdvisory';
import { LegalDiscoveryPanel } from './LegalDiscoveryPanel';
import type { ModelAdvisoryScope } from './modelAdvisoryContract';
import { Notice, UnverifiedBadge, useDirtyGuard } from '../../shared/ui';

export function DossierLegalCheck({
  check,
  api,
  scope,
  findings,
  historical,
  aiEnabled = true,
  legacyAdviceEnabled = aiEnabled,
  renderReview,
}: {
  check: DossierView['legal_check'];
  api: ApiClient;
  scope: Omit<ModelAdvisoryScope, 'corpusHash'>;
  findings: FindingView[];
  historical: boolean;
  aiEnabled?: boolean;
  legacyAdviceEnabled?: boolean;
  renderReview?:
    | ((
        finding: FindingView,
        historical: boolean,
        inspected: boolean,
        onNext: (() => void) | undefined,
      ) => ReactNode)
    | undefined;
}) {
  const { t, locale, legalStatusLabel } = useLocale();
  const copy = workbenchCopy[locale];
  const dirtyGuard = useDirtyGuard();
  const reasonLabel = (reason: string): string => {
    switch (reason) {
      case 'sub_article_locator_not_checked_in_corpus':
        return t('lawLocatorUnchecked');
      case 'draft_version_not_resolved':
        return t('dossierLegalVersionUnresolved');
      case 'several_declared_versions_none_chosen':
        return t('dossierLegalEditionChoiceRequired');
      case 'requested_version_absent_from_chosen_corpus':
        return t('dossierLegalArticleMissingInEdition');
      case 'quotation_found_verbatim_in_corpus_article':
      case 'exact_match_in_corpus_article':
        return t('legalReasonExactMatch');
      case 'quotation_mismatch_in_corpus_article':
        return t('legalReasonQuoteMismatch');
      case 'citation_located_no_quote_checked':
        return t('legalReasonUnchecked');
      default:
        return `${t('legalReasonUnknownPrefix')}: ${reason.replaceAll('_', ' ')}`;
    }
  };
  const [selected, setSelected] = useState<string | null>(null);
  const [inspected, setInspected] = useState(false);
  const [statusFilter, setStatusFilter] = useState<
    'ALL' | 'FAIL' | 'UNVERIFIED' | 'UNDETERMINED' | 'PASS'
  >('ALL');
  const review = findings.find((finding) => finding.reference_id === selected);
  if (!check) return null;
  const priority = { FAIL: 0, UNVERIFIED: 1, UNDETERMINED: 1, PASS: 2 };
  const rows = [...check.rows].sort(
    (a, b) =>
      priority[a.status] - priority[b.status] ||
      Number(Boolean(b.semantic_advisory)) -
        Number(Boolean(a.semantic_advisory)),
  );
  const counts = {
    ALL: rows.length,
    FAIL: rows.filter((r) => r.status === 'FAIL').length,
    UNVERIFIED: rows.filter((r) => r.status === 'UNVERIFIED').length,
    UNDETERMINED: rows.filter((r) => r.status === 'UNDETERMINED').length,
    PASS: rows.filter((r) => r.status === 'PASS').length,
  };
  const visibleRows =
    statusFilter === 'ALL'
      ? rows
      : rows.filter((r) => r.status === statusFilter);
  const routeCount = check.document_article_routes?.locations.length ?? 0;
  const unassessedCount =
    check.unassessed_article_inventory?.locations.length ?? 0;
  return (
    <section className="draft-context" aria-labelledby="dossier-legal-heading">
      <h2 id="dossier-legal-heading">{t('legalTitle')}</h2>
      <p>{t('dossierLegalScope')}</p>
      {check.dataset_scope === 'synthetic_fixture_not_authority' && (
        <Notice>{t('dossierLegalSyntheticFixture')}</Notice>
      )}
      {check.status === 'not_configured' ? (
        <Notice>{t('legalNoCorpus')}</Notice>
      ) : check.status === 'corpus_unavailable' ? (
        <Notice>{t('dossierLegalUnavailable')}</Notice>
      ) : (
        <>
          {check.status === 'partial_scope' && (
            <Notice>{t('dossierLegalPartial')}</Notice>
          )}
          {rows.length > 0 && (
            <div
              className="catalog-actions legal-status-filters"
              role="group"
              aria-label={t('legalTitle')}
            >
              {(
                [
                  ['ALL', t('legalFilterAll'), counts.ALL],
                  ['FAIL', legalStatusLabel('FAIL'), counts.FAIL],
                  [
                    'UNVERIFIED',
                    legalStatusLabel('UNVERIFIED'),
                    counts.UNVERIFIED,
                  ],
                  [
                    'UNDETERMINED',
                    legalStatusLabel('UNDETERMINED'),
                    counts.UNDETERMINED,
                  ],
                  ['PASS', legalStatusLabel('PASS'), counts.PASS],
                ] as const
              ).map(([key, label, count]) => (
                <button
                  key={key}
                  type="button"
                  className="button button-secondary button-compact"
                  aria-pressed={statusFilter === key}
                  onClick={(event) => {
                    if (statusFilter === key) return;
                    const hidesSelected =
                      selected !== null &&
                      key !== 'ALL' &&
                      !rows.some(
                        (row) =>
                          row.reference_id === selected && row.status === key,
                      );
                    const apply = () => {
                      setStatusFilter(key);
                      if (hidesSelected) {
                        setSelected(null);
                        setInspected(false);
                      }
                    };
                    // This is a local page-level legal review, not an exhibit
                    // finding. Filters retaining the editor preserve its draft.
                    if (hidesSelected)
                      dirtyGuard.requestTransition(apply, {
                        scope: 'page',
                        restoreFocus: event.currentTarget,
                      });
                    else apply();
                  }}
                >
                  {label} ({count})
                </button>
              ))}
            </div>
          )}
          {visibleRows.length === 0 && <p>{t('dossierLegalNoRows')}</p>}
          {visibleRows.map((row) => (
            <details key={row.region + ':' + row.reference_id}>
              <summary>
                {row.citation} ·{' '}
                {row.status === 'UNVERIFIED' ? (
                  <UnverifiedBadge>
                    {legalStatusLabel(row.status)}
                  </UnverifiedBadge>
                ) : row.status === 'PASS' &&
                  row.reason ===
                    'quotation_found_verbatim_in_corpus_article' ? (
                  t('legalPassReference')
                ) : (
                  legalStatusLabel(row.status)
                )}
                {check.claim_support === 'not_assessed'
                  ? ` · ${t('legalArgumentNotChecked')}`
                  : ''}
                {(row.status === 'UNVERIFIED' ||
                  row.status === 'UNDETERMINED') && (
                  <> · {reasonLabel(row.reason)}</>
                )}
                {row.semantic_advisory
                  ? ` · ${t('dossierPossibleOverstatement')}`
                  : ''}
              </summary>
              <p>{reasonLabel(row.reason)}</p>
              <div className="legal-compare">
                <section
                  className="legal-compare-pane"
                  aria-label={t('legalDraft')}
                >
                  <h3>{t('legalDraft')}</h3>
                  <blockquote>{row.draft_context}</blockquote>
                </section>
                <FrozenStatutorySource
                  row={row}
                  pack={check.corpus_pack_sha256}
                />
                {row.reviewed_provenance && (
                  <OriginalPublicationSource
                    key={scope.snapshot + row.reference_id}
                    api={api}
                    scope={scope}
                    reference={row.reference_id}
                    provenance={row.reviewed_provenance}
                    articleSha256={row.source_sha256}
                  />
                )}
              </div>
              {!historical &&
                row.edition_resolution?.reason === 'edition_choice_required' &&
                row.edition_resolution.candidate_ids.length === 1 &&
                row.edition_resolution.candidate_ids[0] && (
                  <ReviewedEditionChoice
                    api={api}
                    scope={scope}
                    referenceId={row.reference_id}
                    catalog={row.edition_resolution.catalog_sha256}
                    edition={row.edition_resolution.candidate_ids[0]}
                    requestedDate={row.edition_resolution.requested_date}
                    resetParentReview={() => {
                      setSelected(null);
                      setInspected(false);
                    }}
                  />
                )}
              {row.semantic_advisory && (
                <Notice>
                  <strong>{t('dossierPossibleOverstatement')}</strong>
                  <p>
                    {row.semantic_advisory.rule_id ===
                    'quoted_permission_as_obligation_v1'
                      ? t('dossierQuotedModalHelp')
                      : row.semantic_advisory.rule_id ===
                          'quoted_condition_omitted_v1'
                        ? t('dossierQuotedConditionHelp')
                        : t('dossierOverstatementHelp')}
                  </p>
                  <small>{t('legalDraft')}</small>
                  <blockquote>{row.semantic_advisory.draft_passage}</blockquote>
                  <small>{t('legalStored')}</small>
                  <blockquote>
                    {row.semantic_advisory.source_passage}
                  </blockquote>
                </Notice>
              )}
              {findings.some(
                (finding) => finding.reference_id === row.reference_id,
              ) &&
                !historical &&
                renderReview && (
                  <button
                    className="button"
                    type="button"
                    onClick={(event) => {
                      if (selected === row.reference_id) return;
                      const apply = () => {
                        setSelected(row.reference_id);
                        setInspected(false);
                      };
                      dirtyGuard.requestTransition(apply, {
                        scope: 'page',
                        restoreFocus: event.currentTarget,
                      });
                    }}
                  >
                    {t('dossierLegalReview')}
                  </button>
                )}
              {review?.reference_id === row.reference_id && renderReview && (
                <>
                  {!historical && (
                    <label>
                      <input
                        type="checkbox"
                        checked={inspected}
                        onChange={(event) => setInspected(event.target.checked)}
                      />
                      {t('dossierLegalInspected')}
                    </label>
                  )}
                  {!historical &&
                    check.corpus_pack_sha256 &&
                    row.article_excerpt &&
                    !row.article_excerpt_truncated && (
                      <div key={scope.snapshot + ':' + row.reference_id}>
                        {legacyAdviceEnabled && (
                          <LegalModelAdvisory
                            api={api}
                            scope={{
                              ...scope,
                              corpusHash: check.corpus_pack_sha256,
                            }}
                            row={row}
                          />
                        )}
                        {aiEnabled && (
                          <SelectedClaimAdvisory
                            api={api}
                            scope={{
                              ...scope,
                              corpusHash: check.corpus_pack_sha256,
                            }}
                            row={row}
                          />
                        )}
                      </div>
                    )}
                  {renderReview(review, historical, inspected, undefined)}
                </>
              )}
            </details>
          ))}
        </>
      )}
      {check.document_article_routes && routeCount > 0 && (
        <details className="legal-secondary-disclosure">
          <summary>
            {t('lawRoutesSummary')} ({routeCount})
          </summary>
          <section aria-label={t('lawNamedDocuments')}>
            <p>{t('lawNamedDocuments')}</p>
            <ul>
              {check.document_article_routes.locations.map((loc) => (
                <li key={loc.region + ':' + loc.start + ':' + loc.end}>
                  {t(
                    loc.instrument === 'contract'
                      ? 'lawDraftContract'
                      : 'lawDraftInternalRules',
                  )}{' '}
                  · Art. {loc.article}
                </li>
              ))}
            </ul>
            {check.document_article_routes.omitted_locations > 0 && (
              <Notice>{t('dossierLegalPartial')}</Notice>
            )}
          </section>
        </details>
      )}
      {((check.omitted_rows ?? 0) > 0 || check.skipped_regions.length > 0) && (
        <p className="small">
          {copy.omitted}: {check.omitted_rows} · {copy.skippedRegions}:{' '}
          {check.skipped_regions.length}
        </p>
      )}
      {check.unassessed_article_inventory &&
        (unassessedCount > 0 ||
          check.unassessed_article_inventory.omitted_locations > 0 ||
          check.unassessed_article_inventory.skipped_regions.length > 0) && (
          <details className="legal-secondary-disclosure">
            <summary>
              {t('lawUnassessedSummary')} ({unassessedCount})
            </summary>
            <section aria-label={t('lawDraftLocationsOnly')}>
              <p>{t('lawDraftLocationsOnly')}</p>
              <ul>
                {check.unassessed_article_inventory.locations.map((loc) => (
                  <li key={loc.region + ':' + loc.start + ':' + loc.end}>
                    Art. {loc.article} ({loc.language.toUpperCase()}) ·{' '}
                    {loc.region} [{loc.start}, {loc.end})
                  </li>
                ))}
              </ul>
              {(check.unassessed_article_inventory.omitted_locations > 0 ||
                check.unassessed_article_inventory.skipped_regions.length >
                  0) && <Notice>{t('dossierLegalPartial')}</Notice>}
            </section>
          </details>
        )}
      {!historical && (
        <LegalDiscoveryPanel
          key={scope.caseId + ':' + scope.briefId + ':' + scope.snapshot}
          api={api}
          scope={scope}
        />
      )}
    </section>
  );
}
