import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { useLocale } from '../i18n';
import { Button } from './index';

export type DirtyScope = 'finding' | 'page';

type PendingTransition =
  | {
      kind: 'action';
      scope: DirtyScope | 'all';
      run: () => void;
      restoreFocus?: HTMLElement | null;
    }
  | { kind: 'anchor'; anchor: HTMLAnchorElement };

interface DirtyGuardApi {
  setDirty: (sourceKey: string, dirty: boolean, scope?: DirtyScope) => void;
  hasDirty: (scope?: DirtyScope | 'all') => boolean;
  /** Runs `action` immediately if clean in `scope`, or opens confirmation dialog if dirty. */
  requestTransition: (
    action: () => void,
    options?: {
      scope?: DirtyScope | 'all' | undefined;
      restoreFocus?: HTMLElement | null | undefined;
    },
  ) => void;
}

const DirtyGuardContext = createContext<DirtyGuardApi | null>(null);

/**
 * Coordinates unsaved form state across child review/correction panels so
 * switching findings, keyboard j/k, pagination, exhibit selectors, or
 * navigation links never silently discards unsaved text or attestations (UX-01).
 *
 * Scopes separate finding-local forms (`'finding'`, unmounted on finding switch)
 * from page-level forms (`'page'`, e.g. legal review inside DossierLegalCheck)
 * so switching exhibit findings never falsely blocks or clears an unrelated
 * page-level draft.
 */
export function DirtyGuardProvider({ children }: { children: ReactNode }) {
  const { t } = useLocale();
  const dirtyMap = useRef(new Map<string, DirtyScope>());
  const [anyDirty, setAnyDirty] = useState(false);
  const [pending, setPending] = useState<PendingTransition | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const bypassAnchor = useRef(false);

  const syncDirtyFlag = useCallback(() => {
    setAnyDirty(dirtyMap.current.size > 0);
  }, []);

  const setDirty = useCallback(
    (sourceKey: string, dirty: boolean, scope: DirtyScope = 'finding') => {
      if (dirty) {
        if (dirtyMap.current.get(sourceKey) === scope) return;
        dirtyMap.current.set(sourceKey, scope);
      } else {
        if (!dirtyMap.current.has(sourceKey)) return;
        dirtyMap.current.delete(sourceKey);
      }
      syncDirtyFlag();
    },
    [syncDirtyFlag],
  );

  const hasDirty = useCallback((scope: DirtyScope | 'all' = 'all') => {
    if (scope === 'all') return dirtyMap.current.size > 0;
    for (const entryScope of dirtyMap.current.values()) {
      if (entryScope === scope) return true;
    }
    return false;
  }, []);

  const requestTransition = useCallback(
    (
      action: () => void,
      options?: {
        scope?: DirtyScope | 'all' | undefined;
        restoreFocus?: HTMLElement | null | undefined;
      },
    ) => {
      const scope = options?.scope ?? 'finding';
      if (!hasDirty(scope)) {
        action();
        return;
      }
      setPending({
        kind: 'action',
        scope,
        run: action,
        restoreFocus: options?.restoreFocus ?? null,
      });
    },
    [hasDirty],
  );

  useEffect(() => {
    if (!anyDirty) return;
    function onClick(event: MouseEvent) {
      if (
        bypassAnchor.current ||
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
      setPending({ kind: 'anchor', anchor });
    }
    function onBeforeUnload(event: BeforeUnloadEvent) {
      event.preventDefault();
    }
    document.addEventListener('click', onClick, true);
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => {
      document.removeEventListener('click', onClick, true);
      window.removeEventListener('beforeunload', onBeforeUnload);
    };
  }, [anyDirty]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (pending && anyDirty) {
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [pending, anyDirty]);

  const stay = useCallback(() => {
    const current = pending;
    setPending(null);
    if (current?.kind === 'anchor') {
      current.anchor.focus();
    } else if (current?.kind === 'action') {
      current.restoreFocus?.focus();
    }
  }, [pending]);

  const discardAndContinue = useCallback(() => {
    const current = pending;
    if (current?.kind === 'action' && current.scope !== 'all') {
      for (const [key, entryScope] of dirtyMap.current.entries()) {
        if (entryScope === current.scope) dirtyMap.current.delete(key);
      }
    } else {
      dirtyMap.current.clear();
    }
    syncDirtyFlag();
    setPending(null);
    dialogRef.current?.close();
    if (current?.kind === 'action') {
      current.run();
    } else if (current?.kind === 'anchor') {
      bypassAnchor.current = true;
      current.anchor.click();
      bypassAnchor.current = false;
    }
  }, [pending, syncDirtyFlag]);

  const api = useMemo<DirtyGuardApi>(
    () => ({ setDirty, hasDirty, requestTransition }),
    [setDirty, hasDirty, requestTransition],
  );

  return (
    <DirtyGuardContext.Provider value={api}>
      {children}
      <dialog
        ref={dialogRef}
        aria-labelledby="dirty-guard-title"
        aria-describedby="dirty-guard-description"
        onCancel={(event) => {
          event.preventDefault();
          stay();
        }}
      >
        <h2 id="dirty-guard-title">{t('leaveUnsavedTitle')}</h2>
        <p id="dirty-guard-description">{t('leaveUnsavedBody')}</p>
        <div className="catalog-actions">
          <Button autoFocus onClick={stay}>
            {t('leaveUnsavedStay')}
          </Button>
          <Button onClick={discardAndContinue}>
            {t('leaveUnsavedDiscard')}
          </Button>
        </div>
      </dialog>
    </DirtyGuardContext.Provider>
  );
}

export function useDirtyGuard(): DirtyGuardApi {
  const ctx = useContext(DirtyGuardContext);
  if (ctx) return ctx;
  return {
    setDirty: () => {},
    hasDirty: () => false,
    requestTransition: (action) => action(),
  };
}

/**
 * Registers a panel's dirty state with an enclosing `DirtyGuardProvider`.
 * Returns `true` when registered inside a provider (so callers avoid mounting
 * duplicate `<dialog>` nodes), or `false` when standalone.
 */
export function useRegisterDirty(
  sourceKey: string,
  dirty: boolean,
  scope: DirtyScope = 'finding',
): boolean {
  const ctx = useContext(DirtyGuardContext);
  useEffect(() => {
    if (!ctx) return;
    ctx.setDirty(sourceKey, dirty, scope);
    return () => {
      ctx.setDirty(sourceKey, false, scope);
    };
  }, [ctx, sourceKey, dirty, scope]);
  return ctx !== null;
}
