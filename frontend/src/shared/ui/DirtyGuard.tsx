import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { useBlocker } from 'react-router';
import { useLocale } from '../i18n';
import { Button } from './index';

export type DirtyScope = 'finding' | 'page';

type PendingTransition = {
  scope: DirtyScope | 'all';
  run: () => void;
  restoreFocus?: HTMLElement | null;
};

interface DirtyGuardApi {
  setDirty: (sourceKey: string, dirty: boolean, scope?: DirtyScope) => void;
  hasDirty: (scope?: DirtyScope | 'all') => boolean;
  requestTransition: (
    action: () => void,
    options?: {
      scope?: DirtyScope | 'all' | undefined;
      restoreFocus?: HTMLElement | null | undefined;
    },
  ) => void;
  /** A change of display parameters that leaves the mounted draft intact. */
  preserveDraftDuringDisplayChange: (action: () => void) => void;
}
const DirtyGuardContext = createContext<DirtyGuardApi | null>(null);

/**
 * Exactly one guard within the data router. Feature providers inherit it.
 * Router-blocked PUSH, REPLACE and POP are checked against both scopes.
 * Local finding/part changes are scoped to the forms they actually unmount;
 * explicit approval never removes another still-mounted form's dirty flag.
 */
export function DirtyGuardProvider({
  children,
  canBlock,
  sessionActive = true,
  subscribeSessionClear,
}: {
  children: ReactNode;
  canBlock?: (() => boolean) | undefined;
  sessionActive?: boolean;
  subscribeSessionClear?: ((clear: () => void) => () => void) | undefined;
}) {
  const parent = useContext(DirtyGuardContext);
  if (parent) return <>{children}</>;
  return (
    <RootDirtyGuardProvider
      canBlock={canBlock}
      sessionActive={sessionActive}
      subscribeSessionClear={subscribeSessionClear}
    >
      {children}
    </RootDirtyGuardProvider>
  );
}

function RootDirtyGuardProvider({
  children,
  canBlock,
  sessionActive,
  subscribeSessionClear,
}: {
  children: ReactNode;
  canBlock?: (() => boolean) | undefined;
  sessionActive: boolean;
  subscribeSessionClear?: ((clear: () => void) => () => void) | undefined;
}) {
  const { t } = useLocale();
  const dirtyMap = useRef(new Map<string, DirtyScope>());
  const [anyDirty, setAnyDirty] = useState(false);
  const [pending, setPending] = useState<PendingTransition | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const routeTrigger = useRef<HTMLElement | null>(null);
  const approvedScope = useRef<DirtyScope | 'all' | 'display' | null>(null);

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

  const blocker = useBlocker(({ currentLocation, nextLocation }) => {
    // Forced session expiry/revocation is never delayed by an unsaved draft.
    if (!(canBlock?.() ?? sessionActive) || !hasDirty()) return false;
    if (
      currentLocation.pathname === nextLocation.pathname &&
      currentLocation.search === nextLocation.search
    )
      return false; // hash/focus only
    if (approvedScope.current === 'all') return false;
    const sameRevision =
      currentLocation.pathname === nextLocation.pathname &&
      new URLSearchParams(currentLocation.search).get('snapshot') ===
        new URLSearchParams(nextLocation.search).get('snapshot');
    // A finding-local approval cannot authorize leaving a route or revision.
    if (sameRevision && approvedScope.current !== null) return false;
    return true;
  });

  const runApproved = useCallback(
    (action: () => void, scope: DirtyScope | 'all' | 'display') => {
      const previous = approvedScope.current;
      approvedScope.current = scope;
      try {
        action();
      } finally {
        approvedScope.current = previous;
      }
    },
    [],
  );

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
        runApproved(action, scope);
        return;
      }
      setPending({
        scope,
        run: action,
        restoreFocus:
          options?.restoreFocus ??
          (document.activeElement instanceof HTMLElement
            ? document.activeElement
            : null),
      });
    },
    [hasDirty, runApproved],
  );

  const preserveDraftDuringDisplayChange = useCallback(
    (action: () => void) => runApproved(action, 'display'),
    [runApproved],
  );

  useEffect(() => {
    if (!anyDirty) return;
    function onBeforeUnload(event: BeforeUnloadEvent) {
      if (!(canBlock?.() ?? sessionActive)) return;
      event.preventDefault();
      event.returnValue = '';
    }
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [anyDirty, canBlock, sessionActive]);

  const routeBlocked = blocker.state === 'blocked';
  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if ((pending || routeBlocked) && sessionActive) {
      if (!dialog.open) {
        routeTrigger.current =
          document.activeElement instanceof HTMLElement
            ? document.activeElement
            : null;
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [pending, routeBlocked, sessionActive]);

  useEffect(
    () =>
      subscribeSessionClear?.(() => {
        // External session expiry/revocation clears ephemeral data immediately.
        dirtyMap.current.clear();
        syncDirtyFlag();
        setPending(null);
        if (blocker.state === 'blocked') blocker.reset();
      }),
    [subscribeSessionClear, blocker, syncDirtyFlag],
  );

  const stay = useCallback(() => {
    const focus = pending?.restoreFocus ?? routeTrigger.current;
    setPending(null);
    if (blocker.state === 'blocked') blocker.reset();
    dialogRef.current?.close();
    focus?.focus();
  }, [pending, blocker]);

  const discardAndContinue = useCallback(() => {
    const current = pending;
    setPending(null);
    dialogRef.current?.close();
    // Router proceeds with precisely the blocked destination, including POP.
    // Flags disappear only as the actual owned forms reset or unmount.
    if (blocker.state === 'blocked') {
      blocker.proceed();
    } else if (current) {
      runApproved(current.run, current.scope);
    }
  }, [pending, blocker, runApproved]);

  const api = useMemo<DirtyGuardApi>(
    () => ({
      setDirty,
      hasDirty,
      requestTransition,
      preserveDraftDuringDisplayChange,
    }),
    [setDirty, hasDirty, requestTransition, preserveDraftDuringDisplayChange],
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
    preserveDraftDuringDisplayChange: (action) => action(),
  };
}

export function useRegisterDirty(
  sourceKey: string,
  dirty: boolean,
  scope: DirtyScope = 'finding',
): boolean {
  const ctx = useContext(DirtyGuardContext);
  // Register before the next browser event (no passive-effect race).
  useLayoutEffect(() => {
    if (!ctx) return;
    ctx.setDirty(sourceKey, dirty, scope);
    return () => ctx.setDirty(sourceKey, false, scope);
  }, [ctx, sourceKey, dirty, scope]);
  return ctx !== null;
}
