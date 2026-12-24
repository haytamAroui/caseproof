import { useState } from 'react';
import type { FindingView } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { IconFilePdf } from '../../shared/ui';
import { sortFindingsCanonical } from './queueProjection';

export type ExhibitGroup = {
  key: string;
  label: string;
  count: number;
  firstReferenceId: string;
  referenceIds: string[];
};

const EXHIBIT_PREFIX_RE =
  /^\s*((?:pi[eè]ces?|stuk(?:ken)?|bijlage(?:n)?|annexe(?:s)?|exhibit(?:s)?)\s*(?:n[°o.]?\s*)?[0-9]+(?:[a-z]|[.-][0-9]+)?)/i;

function extractExhibitIdentity(finding: FindingView): {
  key: string;
  label: string;
} {
  const explicitLabel =
    typeof finding.exhibit_label === 'string' && finding.exhibit_label.trim()
      ? finding.exhibit_label.trim()
      : null;
  const match = finding.literal.match(EXHIBIT_PREFIX_RE);
  const parsedLabel = match?.[1]?.trim() ?? null;
  const displayLabel = explicitLabel ?? parsedLabel ?? finding.literal.trim();

  if (
    finding.identity === 'resolved' &&
    typeof finding.version_id === 'string' &&
    finding.version_id.trim()
  ) {
    return {
      key: `src:${finding.version_id.trim()}`,
      label: displayLabel,
    };
  }
  if (explicitLabel) {
    return {
      key: `lbl:${explicitLabel.toLocaleLowerCase()}`,
      label: explicitLabel,
    };
  }
  if (parsedLabel) {
    return {
      key: `lbl:${parsedLabel.replace(/\s+/g, ' ').toLocaleLowerCase()}`,
      label: parsedLabel,
    };
  }
  return {
    key: `ref:${finding.reference_id}`,
    label: displayLabel,
  };
}

/**
 * Projects exhibit findings (never legal findings) into unique exhibits keyed
 * by preserved source identity or normalized exhibit label (UX-03).
 * Uses canonical triage priority so each exhibit's `firstReferenceId` is its
 * highest-priority finding rather than an arbitrary clean quote.
 */
export function buildExhibitGroups(
  findings: readonly FindingView[],
): ExhibitGroup[] {
  const ordered = sortFindingsCanonical(
    findings.filter((finding) => finding.finding_kind !== 'legal'),
  );
  const byKey = new Map<string, ExhibitGroup>();
  for (const finding of ordered) {
    const { key, label } = extractExhibitIdentity(finding);
    const existing = byKey.get(key);
    if (existing) {
      existing.count += 1;
      existing.referenceIds.push(finding.reference_id);
    } else {
      byKey.set(key, {
        key,
        label,
        count: 1,
        firstReferenceId: finding.reference_id,
        referenceIds: [finding.reference_id],
      });
    }
  }
  return Array.from(byKey.values());
}

/**
 * Replaces the old findings.slice(0, 8) bar:
 * - <= 6 unique exhibits: accessible `tablist` with ArrowLeft/ArrowRight/Home/End
 * - > 6 unique exhibits: searchable native `<select>` pinning the active exhibit
 */
export function ExhibitSelector({
  findings,
  selectedReferenceId,
  onSelectReference,
}: {
  findings: readonly FindingView[];
  selectedReferenceId: string;
  onSelectReference: (
    referenceId: string,
    options?: {
      restoreFocus?: HTMLElement | null;
      focusExhibitKey?: string | null;
    },
  ) => void;
}) {
  const { t } = useLocale();
  const [filterText, setFilterText] = useState('');
  const groups = buildExhibitGroups(findings);

  const activeGroup = groups.find((group) =>
    group.referenceIds.includes(selectedReferenceId),
  );
  const activeKey = activeGroup?.key ?? '';

  if (groups.length <= 1) return null;

  if (groups.length <= 6) {
    return (
      <div
        className="exhibit-tab-bar"
        role="tablist"
        aria-label={t('exhibitTabsLabel')}
      >
        {groups.map((group, index) => {
          const isSelected = group.key === activeKey;
          return (
            <button
              key={group.key}
              type="button"
              role="tab"
              className="exhibit-tab"
              aria-selected={isSelected}
              tabIndex={
                isSelected || (activeKey === '' && index === 0) ? 0 : -1
              }
              data-exhibit-key={group.key}
              onClick={(event) => {
                if (isSelected) return;
                onSelectReference(group.firstReferenceId, {
                  restoreFocus: event.currentTarget,
                });
              }}
              onKeyDown={(event) => {
                let targetIndex: number | null = null;
                if (event.key === 'ArrowRight') {
                  targetIndex = (index + 1) % groups.length;
                } else if (event.key === 'ArrowLeft') {
                  targetIndex = (index - 1 + groups.length) % groups.length;
                } else if (event.key === 'Home') {
                  targetIndex = 0;
                } else if (event.key === 'End') {
                  targetIndex = groups.length - 1;
                }
                if (targetIndex === null) return;
                event.preventDefault();
                const target = groups[targetIndex];
                if (!target || target.key === activeKey) return;
                onSelectReference(target.firstReferenceId, {
                  restoreFocus: event.currentTarget,
                  focusExhibitKey: target.key,
                });
              }}
            >
              <IconFilePdf size={12} />
              <span>
                {group.label}
                {group.count > 1 ? ` (${group.count})` : ''}
                {!group.key.startsWith('src:') &&
                  ` · ${t('exhibitIdentityUnresolved')}`}
              </span>
            </button>
          );
        })}
      </div>
    );
  }

  const needle = filterText.trim().toLocaleLowerCase();
  const visibleGroups = needle
    ? groups.filter(
        (group) =>
          group.key === activeKey ||
          group.label.toLocaleLowerCase().includes(needle),
      )
    : groups;

  return (
    <div
      className="exhibit-tab-bar exhibit-selector-compact"
      role="region"
      aria-label={t('exhibitTabsLabel')}
    >
      {groups.length > 8 && (
        <label className="exhibit-selector-filter">
          <span className="sr-only">{t('exhibitFilterLabel')}</span>
          <input
            type="search"
            value={filterText}
            placeholder={t('exhibitFilterPlaceholder')}
            onChange={(event) => setFilterText(event.target.value)}
            maxLength={120}
          />
        </label>
      )}
      <label className="exhibit-selector-field">
        <span>{t('exhibitSelectLabel')}</span>
        <select
          aria-label={t('exhibitSelectLabel')}
          value={activeKey}
          onChange={(event) => {
            const target = groups.find((g) => g.key === event.target.value);
            if (target && target.key !== activeKey) {
              onSelectReference(target.firstReferenceId, {
                restoreFocus: event.currentTarget,
              });
            }
          }}
        >
          {visibleGroups.map((group) => (
            <option key={group.key} value={group.key}>
              {group.label}
              {group.count > 1 ? ` (${group.count})` : ''}
              {!group.key.startsWith('src:') &&
                ` · ${t('exhibitIdentityUnresolved')}`}
            </option>
          ))}
        </select>
      </label>
      <span className="small tabular-nums">
        {groups.length}{' '}
        {t(
          groups.every((group) => group.key.startsWith('src:'))
            ? 'exhibitCountSuffix'
            : 'exhibitReferenceGroupsSuffix',
        )}
      </span>
    </div>
  );
}
