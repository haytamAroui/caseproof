import { useEffect, useId, useRef, useState } from 'react';
import { useRegisterDirty } from './DirtyGuard';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { useLocale } from '../i18n';
import { IconTone } from './Icons';

export * from './Icons';
export {
  DirtyGuardProvider,
  useDirtyGuard,
  useRegisterDirty,
} from './DirtyGuard';
export function Button(props: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type={props.type ?? 'button'}
      onClick={props.onClick}
      {...props}
      className={`button ${props.className ?? ''}`}
    />
  );
}
export function Notice({
  children,
  error = false,
}: {
  children: ReactNode;
  error?: boolean;
}) {
  return (
    <p
      className={error ? 'notice error' : 'notice'}
      role={error ? 'alert' : 'status'}
    >
      {children}
    </p>
  );
}
type StatusTone =
  | 'error'
  | 'warning'
  | 'impossible'
  | 'unverified'
  | 'recheck'
  | 'success'
  | 'derived'
  | 'neutral';

function classifyStatusTone(value: string): StatusTone {
  const key = value.toLowerCase();
  if (
    key === 'quote_not_found' ||
    key === 'contradicted' ||
    key === 'conflicting' ||
    key === 'representation_conflict' ||
    key === 'not_in_inventory' ||
    key === 'fail' ||
    key === 'mismatch_detected'
  )
    return 'error';
  if (key === 'unverified') return 'unverified';
  if (
    key === 'source_missing' ||
    key === 'unmapped' ||
    key === 'ocr_unreliable' ||
    key === 'not_assessed' ||
    key === 'cannot_verify'
  )
    return 'impossible';
  if (
    key === 'ambiguous' ||
    key === 'multiple_matches' ||
    key === 'translation_review_required' ||
    key === 'qualified' ||
    key === 'undetermined'
  )
    return 'warning';
  if (key === 'stale' || key === 'superseded' || key === 'pending_recheck')
    return 'recheck';
  if (
    key === 'resolved' ||
    key === 'mapped' ||
    key === 'exact_match' ||
    key === 'supported' ||
    key === 'pass' ||
    key === 'match_observed'
  )
    return 'success';
  return 'neutral';
}

export function StateValue({
  label,
  value,
  dimension,
}: {
  label: string;
  value: string;
  dimension?: string;
}) {
  const { dimensionLabel, stateLabel } = useLocale();
  const resolvedDimension =
    dimension ??
    (label.toLowerCase().includes('support')
      ? 'support'
      : label.toLowerCase().includes('identity')
        ? 'identity'
        : label.toLowerCase().includes('page')
          ? 'page_mapping'
          : label.toLowerCase().includes('fidelity')
            ? 'fidelity'
            : undefined);
  // Section 4.2 / 5.2: human support never shares green/red machine tones.
  const tone: StatusTone =
    resolvedDimension === 'support'
      ? 'derived'
      : resolvedDimension === 'identity' && value === 'ambiguous'
        ? 'impossible'
        : classifyStatusTone(value);
  return (
    <div className="dimension" data-tone={tone}>
      <dt>{dimensionLabel(label)}</dt>
      <dd>
        <span className="dimension-icon" aria-hidden="true">
          <IconTone tone={tone} size={13} />
        </span>{' '}
        {stateLabel(value, resolvedDimension)}
      </dd>
    </div>
  );
}

/** Engine verdict silhouette: rounded pill with icon + label (T5, §5.3). */
export function StatusPill({
  tone,
  children,
}: {
  tone: 'success' | 'error' | 'warning' | 'impossible' | 'neutral';
  children: ReactNode;
}) {
  return (
    <span className="status-pill" data-tone={tone}>
      <IconTone tone={tone} size={12} />
      <span>{children}</span>
    </span>
  );
}

/** Reserved/out-of-corpus silhouette: double hairline, never dashed or green (T2, T8, §5.3). */
export function UnverifiedBadge({ children }: { children: ReactNode }) {
  return (
    <span className="unverified-badge" data-tone="unverified">
      <span aria-hidden="true">◇</span>
      <span>{children}</span>
    </span>
  );
}

/** Human decision silhouette: 2px square corner + derived purple (never green, T7, §5.3). */
export function HumanDecisionBadge({ children }: { children: ReactNode }) {
  return (
    <span className="human-decision-badge" data-tone="derived">
      <span aria-hidden="true">■</span>
      <span>{children}</span>
    </span>
  );
}

/** Advisory AI silhouette: dotted outline, no fill, always marked non-binding (T1, §5.3). */
export function AiAdvisoryCard({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="ai-advisory-card" data-origin="ai">
      <span className="ai-advisory-label">{label}</span>
      {children}
    </div>
  );
}

/** Guard ephemeral form work; session loss still clears it immediately. */
export function UnsavedChanges({ dirty }: { dirty: boolean }) {
  const id = useId();
  const registered = useRegisterDirty(`route-form:${id}`, dirty, 'page');
  const { t } = useLocale();
  const [destination, setDestination] = useState<HTMLAnchorElement | null>(
    null,
  );
  const dialog = useRef<HTMLDialogElement>(null),
    bypass = useRef(false);
  useEffect(() => {
    if (!dirty || registered) return;
    function leave(event: MouseEvent) {
      if (
        bypass.current ||
        event.defaultPrevented ||
        event.ctrlKey ||
        event.metaKey ||
        event.shiftKey ||
        event.altKey ||
        event.button !== 0
      )
        return;
      const anchor =
        event.target instanceof Element
          ? event.target.closest('a[href]')
          : null;
      if (
        !(anchor instanceof HTMLAnchorElement) ||
        anchor.target ||
        anchor.download ||
        anchor.origin !== location.origin ||
        (anchor.pathname === location.pathname &&
          anchor.search === location.search)
      )
        return;
      event.preventDefault();
      event.stopPropagation();
      setDestination(anchor);
    }
    function unload(event: BeforeUnloadEvent) {
      event.preventDefault();
    }
    document.addEventListener('click', leave, true);
    window.addEventListener('beforeunload', unload);
    return () => {
      document.removeEventListener('click', leave, true);
      window.removeEventListener('beforeunload', unload);
    };
  }, [dirty, registered]);
  useEffect(() => {
    if (destination && dirty && !registered) dialog.current?.showModal();
    else dialog.current?.close();
  }, [destination, dirty, registered]);
  if (registered) return null;
  return (
    <dialog
      ref={dialog}
      aria-labelledby="leave-title"
      aria-describedby="leave-description"
      onCancel={(event) => {
        event.preventDefault();
        setDestination(null);
      }}
    >
      <h2 id="leave-title">{t('leaveUnsavedTitle')}</h2>
      <p id="leave-description">{t('leaveUnsavedBody')}</p>
      <div className="catalog-actions">
        <Button
          autoFocus
          onClick={() => {
            destination?.focus();
            setDestination(null);
          }}
        >
          {t('leaveUnsavedStay')}
        </Button>
        <Button
          onClick={() => {
            const anchor = destination;
            setDestination(null);
            dialog.current?.close();
            bypass.current = true;
            anchor?.click();
            bypass.current = false;
          }}
        >
          {t('leaveUnsavedDiscard')}
        </Button>
      </div>
    </dialog>
  );
}
