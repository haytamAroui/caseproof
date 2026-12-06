import { useState } from 'react';
import type { ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { Button, Notice } from '../../shared/ui';
import {
  passageRegionKey,
  type ClaimCoverageScope,
  type EvidenceLink,
} from './claimCoverageContract';
import { ClaimExhibitLeads } from './ClaimExhibitLeads';
import { CoverageSource } from './CoverageSource';

type ReferencedPassage = {
  id: string;
  text: string;
  region: string;
  evidence: EvidenceLink[];
  omittedLinks: number;
};

const PAGE_SIZE = 8;

export function PleadingEvidence({
  api,
  scope,
  passages,
}: {
  api: ApiClient;
  scope: ClaimCoverageScope;
  passages: ReferencedPassage[];
}) {
  const { t } = useLocale();
  const [expanded, setExpanded] = useState(false);
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  if (!passages.length) return null;
  const total = Math.ceil(passages.length / PAGE_SIZE);
  return (
    <details
      onToggle={(event) => {
        setExpanded(event.currentTarget.open);
        if (!event.currentTarget.open) {
          setOpen(null);
          setPage(0);
        }
      }}
    >
      <summary>
        {t('pleadingEvidenceTitle')} ({passages.length})
      </summary>
      {expanded && (
        <>
          <p>{t('pleadingEvidenceCaution')}</p>
          <ol start={page * PAGE_SIZE + 1}>
            {passages
              .slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)
              .map((passage) => (
                <li key={passage.id}>
                  <small>
                    {t(passageRegionKey(passage.region))} ·{' '}
                    {t('claimCoverageSupportUnknown')}
                  </small>
                  <blockquote>{passage.text}</blockquote>
                  {!passage.evidence.length && (
                    <p>{t('pleadingEvidenceNoLink')}</p>
                  )}
                  {!!passage.omittedLinks && (
                    <Notice>
                      {t('pleadingEvidenceOmitted')}: {passage.omittedLinks}
                    </Notice>
                  )}
                  <ul>
                    {passage.evidence.map((link) => {
                      if (!link.target) {
                        return (
                          <li key={link.id}>
                            {link.literal}: {t('pleadingEvidenceUnresolved')}
                          </li>
                        );
                      }
                      if (link.kind === 'legal') {
                        return (
                          <li key={link.id}>
                            {link.literal}: {link.target.article} (
                            {link.target.version})
                            {link.target.excerpt && (
                              <blockquote>{link.target.excerpt}</blockquote>
                            )}
                          </li>
                        );
                      }
                      const target = link.target;
                      return (
                        <li key={link.id}>
                          {link.literal}: {target.filename}
                          {target.page === null ? (
                            <p>{t('pleadingEvidenceNoPage')}</p>
                          ) : (
                            <p>
                              {t('exhibitLeadPage')} {target.page}
                            </p>
                          )}
                          {target.page !== null &&
                            target.length !== null &&
                            (open === link.id ? (
                              <CoverageSource
                                key={link.id}
                                api={api}
                                caseId={scope.caseId}
                                briefId={scope.briefId}
                                snapshot={scope.snapshot}
                                historical={false}
                                versionId={target.version}
                                sha256={target.sha256}
                                length={target.length}
                                page={target.page}
                                onClose={() => setOpen(null)}
                              />
                            ) : (
                              <Button onClick={() => setOpen(link.id)}>
                                {t('pleadingEvidenceOpenPage')}
                              </Button>
                            ))}
                        </li>
                      );
                    })}
                  </ul>
                  <ClaimExhibitLeads
                    api={api}
                    scope={scope}
                    claim={passage.id}
                    claimText={passage.text}
                  />
                </li>
              ))}
          </ol>
          {total > 1 && (
            <div>
              <Button
                disabled={page === 0}
                onClick={() => {
                  setOpen(null);
                  setPage((p) => p - 1);
                }}
              >
                {t('claimCoveragePrevious')}
              </Button>
              <Button
                disabled={page + 1 >= total}
                onClick={() => {
                  setOpen(null);
                  setPage((p) => p + 1);
                }}
              >
                {t('claimCoverageNext')}
              </Button>
              <p role="status">
                {page + 1} / {total}
              </p>
            </div>
          )}
        </>
      )}
    </details>
  );
}
